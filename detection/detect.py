"""AEGIS detection engine (stage 3 of the AEGIS run: Detect).

Detectors
---------
AN01 / DQ-01 / MISSING_PERIOD  : expected quarterly periods absent (or present with an empty value)
AN02 / DQ-02 / DUPLICATE       : several rows sharing the same business key
AN03 / DT-01 / POINT_SPIKE     : robust (median / MAD) score of quarter-on-quarter changes

Principles
----------
* The source DataFrame is never modified; detectors work on copies.
* Every alert is a potential issue for human review, never a confirmed error.
* Only past observations are used to score a period (no look-ahead).
* Same inputs + same config  ->  same alerts, same IDs, same ranks.
* The error register of injected errors is never read by this module.

Usage
-----
    python detect.py --input data/synthetic_test.csv --output alerts.json \
        --run-id RUN-DEMO-001 [--config config/detection_config.json] [--report detection_report.json]
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import re
import sys
from typing import Any

import numpy as np
import pandas as pd

ENGINE_VERSION = "1.0.0"
MAD_SCALE = 1.4826  # makes MAD a consistent estimator of the std. dev. for normal data
SEVERITY_ORDER = {"High": 0, "Medium": 1, "Low": 2}

# --------------------------------------------------------------------------------------
# Configuration (every value can be overridden by a JSON file or a dict passed to run_detection)
# --------------------------------------------------------------------------------------
DEFAULT_CONFIG: dict[str, Any] = {
    # canonical name -> column name in the input file
    "column_mapping": {"series_id": "series_id", "country": "country", "period": "period", "value": "value"},
    # optional BIS dimensions: if present, they become part of the series key so that
    # different measures / units / datasets are never merged
    "optional_key_columns": ["dataset", "measure", "unit", "frequency"],
    "missing_periods": {
        "expected_start": None,          # e.g. "2014-Q1"; None = first observed period of each series
        "expected_end": None,            # e.g. "2024-Q4"; None = last observed period (end gaps then undetectable)
        "series_start": {},              # {"SERIES_ID": "2016-Q1"}: legitimate later start for one series
        "series_end": {},                # {"SERIES_ID": "2023-Q4"}
        "alert_on_missing_value": True,  # row present but value empty -> AN01 with kind "missing_value"
        "severity_default": "Medium",
        "severity_last_required": "High",
    },
    "duplicates": {"severity": "High"},
    "point_spikes": {
        "window": 20,              # number of previous valid changes used as history
        "min_history": 8,          # minimum valid changes in the history
        "threshold": 3.5,          # alert when |robust_score| > threshold
        "high_from": 6.0,          # High when |robust_score| >= high_from, else Medium
        "transform_by_measure": {"ratio": "diff"},  # measure -> "log" | "diff"
        "default_transform": "log",
        "dispersion_floor": {"log": 0.0, "diff": 0.0},  # 0 = no floor: MAD = 0 -> not evaluable
        "merge_reversals": True,   # spike followed next quarter by an opposite move -> one alert
        "reversal_ratio_range": [0.5, 2.0],
    },
    "ranking": {"type_order": ["AN01", "AN02", "AN03"]},
}

METHODS = {
    "AN01": ("DQ-01", "MISSING_PERIOD", "Rule: expected quarterly periods present and filled", "1.0.0"),
    "AN02": ("DQ-02", "DUPLICATE", "Rule: one row per business key (series, country, dimensions, period)", "1.0.0"),
    "AN03": ("DT-01", "POINT_SPIKE", "Rolling robust MAD score on quarter-on-quarter changes", "1.0.0"),
}

PERIOD_RE = re.compile(r"^\s*(\d{4})\s*[-_ ]?\s*[Qq]\s*([1-4])\s*$")


def merge_config(config: dict | None) -> dict:
    """Return DEFAULT_CONFIG deep-merged with the user config (user values win)."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)

    def _merge(base: dict, upd: dict) -> None:
        for k, v in upd.items():
            if isinstance(v, dict) and isinstance(base.get(k), dict):
                _merge(base[k], v)
            else:
                base[k] = copy.deepcopy(v)

    if config:
        _merge(cfg, config)
    return cfg


# --------------------------------------------------------------------------------------
# Periods
# --------------------------------------------------------------------------------------
def parse_period(value: Any) -> str | None:
    """Normalise '2024-Q1', '2024Q1', '2024 Q1', '2024-q1' to '2024-Q1'. Invalid -> None."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    m = PERIOD_RE.match(str(value))
    return f"{m.group(1)}-Q{m.group(2)}" if m else None


def period_index(period: str) -> int:
    """'2024-Q1' -> 2024*4 + 0 (consecutive quarters differ by 1)."""
    y, q = period.split("-Q")
    return int(y) * 4 + int(q) - 1


def index_to_period(idx: int) -> str:
    return f"{idx // 4}-Q{idx % 4 + 1}"


def compact_period(period: str) -> str:
    return period.replace("-", "")


def normalize_periods(df: pd.DataFrame, column: str = "period") -> pd.DataFrame:
    """Return a copy with `period` normalised, `period_idx` (int) and `period_valid` (bool)."""
    out = df.copy()
    norm = out[column].map(parse_period)
    out["period_valid"] = norm.notna()
    out[column] = norm.where(norm.notna(), out[column].astype("string"))
    out["period_idx"] = [period_index(p) if ok else -1 for p, ok in zip(norm, out["period_valid"])]
    return out


# --------------------------------------------------------------------------------------
# Input validation
# --------------------------------------------------------------------------------------
def validate_input(df: pd.DataFrame, config: dict | None = None) -> tuple[pd.DataFrame, dict]:
    """Map columns, check the schema and return (working copy, issues).

    The working copy has canonical columns, `row_ref` (0-based position in the source),
    `value` as float (NaN when empty or non numeric), normalised periods and `series_key`.
    Raises ValueError when a required column is missing.
    """
    cfg = merge_config(config)
    if not isinstance(df, pd.DataFrame):
        raise TypeError("df must be a pandas DataFrame")
    mapping = cfg["column_mapping"]
    missing = [canon for canon, src in mapping.items() if src not in df.columns]
    if missing:
        raise ValueError(f"Missing required column(s): {missing} (mapping: {mapping})")

    work = df.copy()
    work = work.rename(columns={src: canon for canon, src in mapping.items() if src != canon})
    work["row_ref"] = np.arange(len(work), dtype=int)
    key_cols = ["series_id", "country"] + [c for c in cfg["optional_key_columns"] if c in work.columns]
    for c in key_cols:
        work[c] = work[c].astype("string").fillna("").str.strip()

    raw_value = work["value"]
    numeric = pd.to_numeric(raw_value, errors="coerce").astype(float)
    non_numeric = raw_value.notna() & (raw_value.astype("string").str.strip() != "") & numeric.isna()
    work["value"] = numeric
    work = normalize_periods(work, "period")
    work["series_key"] = work[key_cols].astype(str).agg("|".join, axis=1)

    issues = {
        "key_columns": key_cols,
        "rows_in": int(len(work)),
        "invalid_periods": [
            {"row_ref": int(r.row_ref), "series_id": r.series_id, "country": r.country, "raw_period": str(r.period)}
            for r in work.loc[~work["period_valid"]].itertuples()
        ],
        "non_numeric_values": [
            {"row_ref": int(r), "raw_value": str(v)} for r, v in zip(work.loc[non_numeric, "row_ref"], raw_value[non_numeric])
        ],
        "non_finite_values": [int(r) for r in work.loc[np.isinf(work["value"]), "row_ref"]],
        "empty_series_id": [int(r) for r in work.loc[work["series_id"] == "", "row_ref"]],
    }
    return work, issues


# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------
def _num(x: Any, nd: int = 8) -> float | None:
    """JSON-safe rounded float (None for NaN / inf)."""
    if x is None:
        return None
    try:
        xf = float(x)
    except (TypeError, ValueError):
        return None
    return round(xf, nd) if math.isfinite(xf) else None


def _key_dims(group: pd.DataFrame, key_cols: list[str]) -> dict:
    first = group.iloc[0]
    return {c: str(first[c]) for c in key_cols}


def _base_alert(anomaly: str, run_id: str, dims: dict, period: str, series_key: str) -> dict:
    control, reason, method, version = METHODS[anomaly]
    return {
        "alert_id": None,  # assigned in _assign_ids
        "run_id": run_id,
        "anomaly_type": anomaly,
        "control_id": control,
        "reason_code": reason,
        "series_id": dims["series_id"],
        "country": dims["country"],
        "period": period,
        "observed_value": None,
        "method": method,
        "method_version": version,
        "score": None,
        "threshold": None,
        "severity": None,
        "rank": None,
        "expected_range": None,
        "factors": {},
        "evidence_links": [],
        "review_status": "New",
        "series_dimensions": dims,
        "_series_key": series_key,
    }


def _valid_rows(work: pd.DataFrame) -> pd.DataFrame:
    return work.loc[work["period_valid"] & (work["series_id"] != "")]


# --------------------------------------------------------------------------------------
# AN01 - missing periods
# --------------------------------------------------------------------------------------
def detect_missing_periods(work: pd.DataFrame, run_id: str, config: dict | None = None,
                           key_cols: list[str] | None = None) -> list[dict]:
    """One alert per expected quarter absent from a series (and, optionally, per quarter
    present with an empty value). `work` must come from validate_input()."""
    cfg = merge_config(config)["missing_periods"]
    key_cols = key_cols or ["series_id", "country"]
    alerts: list[dict] = []
    for skey, g in _valid_rows(work).groupby("series_key", sort=True):
        dims = _key_dims(g, key_cols)
        sid = dims["series_id"]
        observed = sorted(set(g["period_idx"]))
        start_p = cfg["series_start"].get(sid) or cfg["expected_start"]
        end_p = cfg["series_end"].get(sid) or cfg["expected_end"]
        start = period_index(parse_period(start_p)) if start_p else observed[0]
        end = period_index(parse_period(end_p)) if end_p else observed[-1]
        bounds_source = {"start": "configured" if start_p else "observed",
                         "end": "configured" if end_p else "observed"}
        expected = list(range(start, end + 1))
        absent = [i for i in expected if i not in set(observed)]
        filled = set(g.loc[g["value"].notna() & np.isfinite(g["value"]), "period_idx"])
        empty = sorted(i for i in set(observed) if i not in filled and start <= i <= end)
        common = {
            "expected_start": index_to_period(start), "expected_end": index_to_period(end),
            "bounds_source": bounds_source, "expected_count": len(expected),
            "observed_count": len([i for i in observed if start <= i <= end]),
            "observed_periods": [index_to_period(i) for i in observed],
            "missing_periods_in_series": [index_to_period(i) for i in absent],
        }
        targets = [(i, "absent_period") for i in absent]
        if cfg["alert_on_missing_value"]:
            targets += [(i, "missing_value") for i in empty]
        for idx, kind in sorted(targets):
            a = _base_alert("AN01", run_id, dims, index_to_period(idx), skey)
            position = "start" if idx == start else "end" if idx == end else "middle"
            is_last = idx == end
            a.update({
                "observed_value": None, "score": 1.0, "threshold": 0.0,
                "severity": cfg["severity_last_required"] if (is_last and bounds_source["end"] == "configured")
                else cfg["severity_default"],
            })
            prev_rows = g.loc[g["period_idx"] == idx - 1, "value"]
            a["factors"] = {
                "kind": kind, "position": position, "is_last_required_period": bool(is_last),
                "score_meaning": "number of missing periods represented by this alert",
                "previous_period": index_to_period(idx - 1),
                "previous_value": _num(prev_rows.iloc[0]) if len(prev_rows) else None,
                **common,
            }
            if kind == "missing_value":
                a["factors"]["row_refs"] = [int(r) for r in g.loc[g["period_idx"] == idx, "row_ref"]]
            alerts.append(a)
    return alerts


# --------------------------------------------------------------------------------------
# AN02 - duplicates
# --------------------------------------------------------------------------------------
def detect_duplicates(work: pd.DataFrame, run_id: str, config: dict | None = None,
                      key_cols: list[str] | None = None) -> tuple[list[dict], pd.DataFrame, list[dict]]:
    """One alert per group of rows sharing the business key.

    Returns (alerts, deduplicated working copy, exclusions). Policy for later statistics:
    identical duplicates -> first row kept; contradictory duplicates -> every row of the key
    excluded until a validated business rule selects a value. Sources are never modified."""
    cfg = merge_config(config)["duplicates"]
    key_cols = key_cols or ["series_id", "country"]
    valid = _valid_rows(work)
    other_cols = [c for c in work.columns if c not in key_cols + ["row_ref", "series_key", "period_idx",
                                                                    "period_valid", "period"]]
    alerts, exclusions, drop_refs = [], [], []
    for (skey, pidx), g in valid.groupby(["series_key", "period_idx"], sort=True):
        if len(g) < 2:
            continue
        dims = _key_dims(g, key_cols)
        vals = g["value"].tolist()
        same_value = all((pd.isna(v) and pd.isna(vals[0])) or v == vals[0] for v in vals)
        same_other = all(g[c].astype(str).nunique(dropna=False) == 1 for c in other_cols)
        kind = "identical" if same_value and same_other else (
            "same_value_other_fields_differ" if same_value else "contradictory")
        refs = [int(r) for r in g["row_ref"]]
        if kind == "contradictory":
            policy = "all rows excluded from statistics (no validated selection rule)"
            excluded = refs
        else:
            policy = f"first row (row_ref {refs[0]}) kept once in the working copy"
            excluded = refs[1:]
        drop_refs += excluded
        period = index_to_period(int(pidx))
        exclusions.append({"series_key": skey, "period": period, "kind": kind,
                           "excluded_row_refs": excluded, "policy": policy})
        a = _base_alert("AN02", run_id, dims, period, skey)
        a.update({"observed_value": _num(vals[0]) if same_value else None,
                  "score": float(len(g)), "threshold": 1.0, "severity": cfg["severity"]})
        a["factors"] = {
            "kind": kind, "occurrences": len(g), "business_key": {**dims, "period": period},
            "values": [_num(v) for v in vals], "distinct_values": len({str(_num(v)) for v in vals}),
            "row_refs": refs, "statistics_policy": policy, "excluded_row_refs": excluded,
            "score_meaning": "number of rows sharing the business key",
        }
        alerts.append(a)
    dedup = work.loc[~work["row_ref"].isin(drop_refs)].copy()
    return alerts, dedup, exclusions


# --------------------------------------------------------------------------------------
# AN03 - point spikes and drops
# --------------------------------------------------------------------------------------
def _transform_for(measure: str | None, cfg: dict) -> str:
    return cfg["transform_by_measure"].get(measure or "", cfg["default_transform"])


def detect_point_spikes(work: pd.DataFrame, run_id: str, config: dict | None = None,
                        key_cols: list[str] | None = None,
                        excluded_periods: dict[str, set] | None = None) -> tuple[list[dict], list[dict]]:
    """Rolling robust score of quarter-on-quarter changes, series by series.

    change_t = ln(v_t / v_{t-1})  (transform "log", strictly positive values only)
             = v_t - v_{t-1}      (transform "diff", e.g. ratios in percentage points)
    score_t  = (change_t - median(H)) / max(1.4826 * MAD(H), floor)
    with H = the last `window` valid changes strictly before t (current change excluded).
    `work` should already be deduplicated (see detect_duplicates). Returns (alerts, not_evaluable)."""
    cfg = merge_config(config)["point_spikes"]
    key_cols = key_cols or ["series_id", "country"]
    excluded_periods = excluded_periods or {}
    alerts, not_eval = [], []

    def _ne(skey, dims, period, reason, **extra):
        not_eval.append({"series_key": skey, "series_id": dims["series_id"], "country": dims["country"],
                         "period": period, "reason": reason, **extra})

    for skey, g in _valid_rows(work).groupby("series_key", sort=True):
        dims = _key_dims(g, key_cols)
        measure = dims.get("measure") or (str(g["measure"].iloc[0]) if "measure" in g.columns else "")
        transform = _transform_for(measure, cfg)
        floor = float(cfg["dispersion_floor"].get(transform, 0.0))
        g = g.sort_values(["period_idx", "row_ref"])
        vals: dict[int, float] = {}
        for pidx, v in zip(g["period_idx"], g["value"]):
            if pd.isna(v) or not np.isfinite(v):
                _ne(skey, dims, index_to_period(int(pidx)), "missing_or_non_finite_value")
                continue
            vals[int(pidx)] = float(v)
        excl = excluded_periods.get(skey, set())
        changes: list[tuple[int, float]] = []
        for pidx in sorted(vals):
            period = index_to_period(pidx)
            prev = pidx - 1
            if prev not in vals:
                reason = "previous_period_excluded_contradictory_duplicate" if prev in excl else \
                    "previous_period_unavailable_non_consecutive"
                _ne(skey, dims, period, reason)
                continue
            v0, v1 = vals[prev], vals[pidx]
            if transform == "log":
                if v0 <= 0 or v1 <= 0:
                    _ne(skey, dims, period, "non_positive_value_for_log", values=[_num(v0), _num(v1)])
                    continue
                c = math.log(v1 / v0)
            else:
                c = v1 - v0
            changes.append((pidx, c))
        for i in sorted(excl):
            _ne(skey, dims, index_to_period(i), "excluded_contradictory_duplicate")

        candidates = []
        for k, (pidx, c) in enumerate(changes):
            hist = [h for _, h in changes[max(0, k - cfg["window"]):k]]
            period = index_to_period(pidx)
            if len(hist) < cfg["min_history"]:
                _ne(skey, dims, period, "insufficient_history", history_count=len(hist),
                    min_history=cfg["min_history"])
                continue
            h = np.asarray(hist, dtype=float)
            med = float(np.median(h))
            mad = float(np.median(np.abs(h - med)))
            raw_spread = MAD_SCALE * mad
            spread = max(raw_spread, floor)
            if spread <= 0:
                _ne(skey, dims, period, "zero_dispersion_mad_0", history_count=len(hist),
                    historical_median=_num(med))
                continue
            score = (c - med) / spread
            if abs(score) > cfg["threshold"]:
                candidates.append({"pidx": pidx, "change": c, "score": score, "med": med, "mad": mad,
                                   "spread": spread, "floor_applied": spread > raw_spread,
                                   "n": len(hist), "hist_from": index_to_period(changes[max(0, k - cfg['window'])][0]),
                                   "hist_to": index_to_period(changes[k - 1][0])})

        used: set[int] = set()
        lo_r, hi_r = cfg["reversal_ratio_range"]
        for j, cand in enumerate(candidates):
            if j in used:
                continue
            reversal = None
            if cfg["merge_reversals"] and j + 1 < len(candidates):
                nxt = candidates[j + 1]
                ratio = abs(nxt["change"]) / abs(cand["change"]) if cand["change"] else float("inf")
                if nxt["pidx"] == cand["pidx"] + 1 and np.sign(nxt["score"]) != np.sign(cand["score"]) \
                        and lo_r <= ratio <= hi_r:
                    used.add(j + 1)
                    reversal = {"period": index_to_period(nxt["pidx"]), "signed_score": _num(nxt["score"], 4),
                                "observed_change": _num(nxt["change"])}
            pidx = cand["pidx"]
            period = index_to_period(pidx)
            prev_v, cur_v = vals[pidx - 1], vals[pidx]
            lo_c = cand["med"] - cfg["threshold"] * cand["spread"]
            hi_c = cand["med"] + cfg["threshold"] * cand["spread"]
            exp_range = [prev_v * math.exp(lo_c), prev_v * math.exp(hi_c)] if transform == "log" \
                else [prev_v + lo_c, prev_v + hi_c]
            a = _base_alert("AN03", run_id, dims, period, skey)
            a.update({"observed_value": _num(cur_v), "score": _num(abs(cand["score"]), 4),
                      "threshold": float(cfg["threshold"]),
                      "severity": "High" if abs(cand["score"]) >= cfg["high_from"] else "Medium",
                      "expected_range": [_num(exp_range[0], 6), _num(exp_range[1], 6)]})
            a["factors"] = {
                "direction": "spike" if cand["score"] > 0 else "drop",
                "signed_score": _num(cand["score"], 4), "transform": transform,
                "change_formula": "ln(v_t / v_t-1)" if transform == "log" else "v_t - v_t-1",
                "previous_period": index_to_period(pidx - 1), "previous_value": _num(prev_v),
                "observed_change": _num(cand["change"]),
                "historical_window": cfg["window"], "history_count": cand["n"],
                "history_from": cand["hist_from"], "history_to": cand["hist_to"],
                "historical_median": _num(cand["med"]), "mad": _num(cand["mad"]),
                "robust_spread": _num(cand["spread"]), "dispersion_floor": floor,
                "floor_applied": cand["floor_applied"], "high_from": cfg["high_from"],
                "expected_range_meaning": "level range for which |score| <= threshold, given the previous value",
                "reversal_next_period": reversal,
                "score_meaning": "absolute robust score (number of robust spreads from the historical median); "
                                 "not a probability, not proof of an error",
            }
            alerts.append(a)
    return alerts, not_eval


# --------------------------------------------------------------------------------------
# Ranking and IDs
# --------------------------------------------------------------------------------------
def _assign_ids(alerts: list[dict]) -> None:
    """Deterministic IDs: RUN-ANxx-SERIES-COUNTRY-YYYYQn (+ key hash if two series share them)."""
    seen: dict[str, int] = {}
    base_ids = []
    for a in alerts:
        country = a["country"]
        sid = a["series_id"]
        mid = sid if country and country in sid.split("_") else f"{sid}-{country}" if country else sid
        base = f"{a['run_id']}-{a['anomaly_type']}-{mid}-{compact_period(a['period'])}"
        base_ids.append(base)
        seen[base] = seen.get(base, 0) + 1
    for a, base in zip(alerts, base_ids):
        if seen[base] > 1:
            base += "-K" + hashlib.sha256(a["_series_key"].encode()).hexdigest()[:8].upper()
        a["alert_id"] = base


def rank_alerts(alerts: list[dict], config: dict | None = None) -> list[dict]:
    """Order: severity (High first) > anomaly type order > score desc within the type
    (scores of different types are never compared) > series_id > country > period > alert_id."""
    order = {t: i for i, t in enumerate(merge_config(config)["ranking"]["type_order"])}
    ranked = sorted(alerts, key=lambda a: (
        SEVERITY_ORDER.get(a["severity"], 9), order.get(a["anomaly_type"], 99), -(a["score"] or 0.0),
        a["series_id"], a["country"], period_index(a["period"]), a["alert_id"]))
    for i, a in enumerate(ranked, 1):
        a["rank"] = i
    return ranked


# --------------------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------------------
def run_detection_report(df: pd.DataFrame, run_id: str, config: dict | None = None) -> dict:
    """Run the three detectors and return alerts plus audit details (not evaluable
    observations, duplicate exclusions, invalid rows, effective config)."""
    if not run_id or not str(run_id).strip():
        raise ValueError("run_id is required")
    cfg = merge_config(config)
    work, issues = validate_input(df, cfg)
    key_cols = issues["key_columns"]
    a01 = detect_missing_periods(work, run_id, cfg, key_cols)
    a02, dedup, exclusions = detect_duplicates(work, run_id, cfg, key_cols)
    excl_periods: dict[str, set] = {}
    for e in exclusions:
        if e["kind"] == "contradictory":
            excl_periods.setdefault(e["series_key"], set()).add(period_index(e["period"]))
    a03, not_eval = detect_point_spikes(dedup, run_id, cfg, key_cols, excl_periods)
    alerts = a01 + a02 + a03
    _assign_ids(alerts)
    alerts = rank_alerts(alerts, cfg)
    for a in alerts:
        a.pop("_series_key", None)
    counts = {t: sum(a["anomaly_type"] == t for a in alerts) for t in ("AN01", "AN02", "AN03")}
    return {
        "run_id": run_id, "engine": "aegis.detect", "engine_version": ENGINE_VERSION,
        "library_versions": {"python": sys.version.split()[0], "pandas": pd.__version__, "numpy": np.__version__},
        "config": cfg, "input_issues": issues, "alert_counts": counts, "alerts": alerts,
        "duplicate_exclusions": exclusions, "not_evaluable": not_eval,
    }


def run_detection(df: pd.DataFrame, run_id: str, config: dict | None = None) -> list[dict]:
    """Public entry point for run.py: returns the ranked, JSON-serialisable alert list."""
    return run_detection_report(df, run_id, config)["alerts"]


def save_alerts(alerts: list[dict], path: str) -> str:
    """Write alerts as UTF-8 JSON (strict: NaN/inf forbidden). Returns the SHA-256 of the file."""
    text = json.dumps(alerts, ensure_ascii=False, indent=2, allow_nan=False)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    return hashlib.sha256((text + "\n").encode("utf-8")).hexdigest()


def load_config(path: str | None) -> dict | None:
    if not path:
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="AEGIS detection engine (AN01, AN02, AN03)")
    p.add_argument("--input", required=True, help="CSV file (schema: series_id, country, period, value, ...)")
    p.add_argument("--output", default="alerts.json")
    p.add_argument("--run-id", required=True)
    p.add_argument("--config", default=None, help="JSON configuration overriding DEFAULT_CONFIG")
    p.add_argument("--report", default=None, help="optional JSON audit report (not evaluable, exclusions, config)")
    args = p.parse_args(argv)
    df = pd.read_csv(args.input, dtype=str, keep_default_na=False, na_values=[""])
    report = run_detection_report(df, args.run_id, load_config(args.config))
    digest = save_alerts(report["alerts"], args.output)
    if args.report:
        with open(args.input, "rb") as fh:
            report["input_file"] = {"path": args.input, "sha256": hashlib.sha256(fh.read()).hexdigest()}
        report["output_file"] = {"path": args.output, "sha256": digest}
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2, allow_nan=False)
    print(f"{len(report['alerts'])} alerts -> {args.output} {report['alert_counts']} "
          f"| not evaluable: {len(report['not_evaluable'])} | sha256 {digest[:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
