"""AEGIS stage 3 - every detection method together.

One entry point, `detect_all`, runs all the methods and returns one ranked list of alerts, so that
nothing the methods can find is dropped:

    M1_RULES            missing, duplicate, stale (repeated) and out-of-limit values   (src/aegis/detect.py)
    M2_CROSS_SERIES     credit versus ratio consistency                                (src/aegis/detect.py)
    M3_MEDIAN_MAD       robust (median / MAD) score of quarterly changes                (src/aegis/detect.py + detection/)
    M4_PEER             change unlike the other countries                               (src/aegis/detect.py)
    M5_CUSUM            lasting level shift, Page CUSUM                                 (detection/detect_cusum.py)
    M6_ISOLATION_FOREST Isolation Forest on normalised changes, walk-forward           (detection/detect_ml.py)
    M7_ROLLING_AVERAGE  value far from the average of the previous quarters (generic)   (this file)

Rules of this module
* Every method is ON by default (settings: `detection:` block of config/profile.yaml).
* Two implementations of the same finding (same code, same series, same quarter) give ONE alert that
  lists both methods in `confirmed_by`. A finding is never dropped.
* A method that cannot run (for example scikit-learn missing) never stops the run: the reason is written in
  the returned report and in the step warnings, so nobody believes the method ran when it did not.
* Same input + same settings = same alerts and same alert ids (no random id, fixed random seed).
* Every alert carries `method`, `confirmed_by`, `n_methods` (how many different methods flag the same
  place), `impact` (size of the movement in % or points, for sorting by materiality) and `config_version`.
"""
from __future__ import annotations

import copy
import math
import sys
from pathlib import Path

from . import detect as det

VERSION = "1.0.0"
DETECTION_DIR = Path(__file__).resolve().parents[2] / "detection"

METHOD_LABELS = {
    "M1_RULES": ("Règles prédéfinies", "Predefined rules"),
    "M2_CROSS_SERIES": ("Cohérence crédit / ratio", "Credit / ratio consistency"),
    "M3_MEDIAN_MAD": ("Médiane / MAD (statistique robuste)", "Median / MAD (robust statistics)"),
    "M4_PEER": ("Comparaison entre pays", "Peer-country comparison"),
    "M5_CUSUM": ("CUSUM (changement durable)", "CUSUM (lasting shift)"),
    "M6_ISOLATION_FOREST": ("Isolation Forest (apprentissage automatique)", "Isolation Forest (machine learning)"),
    "M7_ROLLING_AVERAGE": ("Écart à la moyenne glissante", "Gap to rolling average"),
    "M8_POINT_CHANGE": ("Variation en points (séries à valeurs négatives)", "Change in points (series with negative values)"),
}
CODE_METHOD = {"AN01": "M1_RULES", "AN02": "M1_RULES", "AN03": "M3_MEDIAN_MAD", "AN09": "M5_CUSUM",
               "ML01": "M6_ISOLATION_FOREST", "AN10": "M7_ROLLING_AVERAGE"}
CONTROL_OF = {"AN09": "DT-06", "ML01": "DT-07", "AN10": "DT-05"}
NOT_A_MOVEMENT = {"AN01", "AN02", "AN05", "AN08", "VAL"}   # codes that do not describe a movement of the value
SEVERITY_ORDER = {"High": 0, "Medium": 1, "Low": 2}

DEFAULTS = {
    "version": "1.0.0",
    "cusum": {"enabled": True},
    "ml": {"enabled": True},
    "leo_rules": {"enabled": True},
    "rolling_average": {"enabled": True, "window": 8, "min_history": 6, "threshold_pct": 15.0,
                        "high_from_pct": 30.0, "min_abs_mean": 10.0},
    "point_change": {"enabled": True},
}


def settings(profile: dict) -> dict:
    """Defaults + the `detection:` block of the profile."""
    cfg = copy.deepcopy(DEFAULTS)
    for key, val in (profile.get("detection") or {}).items():
        if isinstance(val, dict) and isinstance(cfg.get(key), dict):
            cfg[key].update(val)
        else:
            cfg[key] = val
    return cfg


def config_version(profile: dict) -> str:
    return f"{profile.get('profile_id', 'profile')}@{profile.get('profile_version', '?')}+detect{settings(profile)['version']}"


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _quarters(first: str, last: str) -> list[str]:
    return [det.q_name(i) for i in range(det.q_index(first), det.q_index(last) + 1)]


def _observations(values: dict, first: str, last: str) -> list:
    """Quarters from 4 before the first flagged one to 1 after the last, only those that have a value."""
    lo, hi = det.q_index(first) - 4, det.q_index(last) + 1
    obs = [[det.q_name(i), values[det.q_name(i)]] for i in range(lo, hi + 1) if det.q_name(i) in values]
    return obs or [[first, None]]   # a missing quarter has no neighbour value: keep the quarter itself so the alert is never empty


# ---------------------------------------------------------------------------------------------
# Leo's engine (detection/): AN01-AN03 rules + MAD, AN04 CUSUM, ML01 Isolation Forest
# ---------------------------------------------------------------------------------------------
def _leo_modules():
    if str(DETECTION_DIR) not in sys.path:
        sys.path.append(str(DETECTION_DIR))
    import detect as leo_detect          # noqa: PLC0415  (detection/detect.py)
    import detect_cusum as leo_cusum     # noqa: PLC0415
    return leo_detect, leo_cusum


def _frame(meta: dict):
    import pandas as pd
    rows = [{"series_id": sid, "country": m["country"], "measure": m["measure"], "period": p, "value": v}
            for sid, m in sorted(meta.items()) for p, v in sorted(m["values"].items())]
    return pd.DataFrame(rows, columns=["series_id", "country", "measure", "period", "value"])


def _leo_config(profile: dict, cfg: dict, ml_on: bool) -> dict:
    u = profile["thresholds"]["unusual_change"]
    return {
        "missing_periods": {"expected_start": profile["expected_first_period"], "expected_end": profile["expected_last_period"],
                            "series_start": dict(profile.get("series_first_period") or {}),
                            "series_end": dict(profile.get("series_last_period") or {})},
        "point_spikes": {"window": u["window"], "min_history": u["min_history"], "threshold": u["threshold"], "high_from": u["high_from"]},
        "cusum": {k: v for k, v in cfg["cusum"].items()},
        "ml": {**{k: v for k, v in cfg["ml"].items()}, "enabled": ml_on},
    }


def _convert_leo(a: dict, meta: dict) -> dict | None:
    """Leo's alert -> pipeline alert. AN04 (CUSUM) becomes AN09 so it cannot be mixed up with the AN04 of detect.py."""
    sid, m = a["series_id"], meta.get(a["series_id"])
    if m is None:
        return None
    code = {"AN04": "AN09"}.get(a["anomaly_type"], a["anomaly_type"])
    period, f = a["period"], dict(a.get("factors") or {})
    periods = [period]
    if code == "AN09":
        periods = _quarters(f["shift_start"], f["last_shifted_period"])
        if f.get("shift_pct") is not None:
            f["level_change_pct"] = f["shift_pct"]
        f["duration_quarters"] = int(f["duration_quarters"])
    if code == "ML01":
        ch = f.get("observed_change")
        if _num(ch):
            f["observed_change_pct"] = round((math.exp(ch) - 1) * 100 if f.get("transform") == "log" else ch, 4)
            f["change_unit"] = "%" if f.get("transform") == "log" else "points"
    if code == "AN03":   # same factor names as the catalogue (Emira) expects
        ch, log = f.get("observed_change"), f.get("transform") == "log"
        conv = (lambda x: round((math.exp(x) - 1) * 100, 4) if log else round(x, 4)) if _num(ch) else None
        if conv:
            f.update(observed_change_pct=conv(ch), typical_change_pct=conv(f["historical_median"]),
                     robust_sd_pct=abs(conv(f["robust_spread"])), window=int(f["historical_window"]))
            rev = f.get("reversal_next_period")
            if rev:
                f["reversal_in"] = rev["period"]
    if code == "AN01" and not f.get("kind"):
        return None
    if code == "AN02" and not _num(f.get("duplicates")):
        return None
    method = CODE_METHOD.get(code, "M3_MEDIAN_MAD")
    return {
        "alert_id": f"{code}-{sid}-{period.replace('-', '')}", "series_id": sid, "country": m["country"],
        "country_name": m["country_name"], "measure": m["measure"], "period": period, "periods": periods,
        "value": m["values"].get(period), "method": method, "control": CONTROL_OF.get(code, a.get("control_id")),
        "score": round(a["score"], 4), "threshold": a["threshold"], "severity": a["severity"], "reason_code": code,
        "factors": f, "observations": _observations(m["values"], periods[0], periods[-1]), "status": "New",
    }


# ---------------------------------------------------------------------------------------------
# M7: generic plausibility check (the jury's "rolling average" control)
# ---------------------------------------------------------------------------------------------
def rolling_average(meta: dict, cfg: dict) -> list[dict]:
    """Flag a quarter whose value differs from the mean of the previous `window` quarters by more than
    `threshold_pct`. Consecutive flagged quarters are grouped in one alert. Series whose recent mean is
    close to zero (|mean| < min_abs_mean, e.g. credit gaps) are skipped: a % of nothing is meaningless."""
    w, need, thr = cfg["window"], cfg["min_history"], float(cfg["threshold_pct"])
    out = []
    for sid in sorted(meta):
        m, vals = meta[sid], meta[sid]["values"]
        runs, current = [], None
        for p in sorted(vals, key=det.q_index):
            i = det.q_index(p)
            prev = [vals[det.q_name(j)] for j in range(i - w, i) if det.q_name(j) in vals]
            if len(prev) < need:
                current = None
                continue
            mean = sum(prev) / len(prev)
            if abs(mean) < cfg["min_abs_mean"]:
                current = None
                continue
            dev = (vals[p] - mean) / abs(mean) * 100
            if abs(dev) > thr:
                if current and det.q_index(current["periods"][-1]) == i - 1:
                    current["periods"].append(p)
                    if abs(dev) > abs(current["dev"]):
                        current.update(dev=dev, mean=mean, at=p)
                else:
                    current = {"periods": [p], "dev": dev, "mean": mean, "at": p}
                    runs.append(current)
            else:
                current = None
        for r in runs:
            first, last = r["periods"][0], r["periods"][-1]
            sev = "High" if abs(r["dev"]) >= float(cfg["high_from_pct"]) else "Medium"
            out.append({
                "alert_id": f"AN10-{sid}-{first.replace('-', '')}", "series_id": sid, "country": m["country"],
                "country_name": m["country_name"], "measure": m["measure"], "period": first, "periods": r["periods"],
                "value": vals[first], "method": "M7_ROLLING_AVERAGE", "control": CONTROL_OF["AN10"], "score": round(abs(r["dev"]), 4),
                "threshold": thr, "severity": sev, "reason_code": "AN10",
                "factors": {"deviation_pct": round(r["dev"], 4), "rolling_mean": round(r["mean"], 4), "window": w,
                            "largest_gap_period": r["at"], "quarters_flagged": len(r["periods"])},
                "observations": _observations(vals, first, last), "status": "New",
            })
    return out


def point_change(clean: dict, meta: dict, profile: dict, cfg: dict) -> list[dict]:
    """M8. The Median/MAD check (M3) works on log changes, so it cannot read a series that is zero or
    negative at some quarter (the BIS credit-to-GDP gaps). For those series only, apply the same robust
    z-score to the change in points. A jump followed at once by an opposite jump is one spike (AN03)."""
    u = profile["thresholds"]["unusual_change"]
    w, need = int(cfg.get("window", u["window"])), int(cfg.get("min_history", u["min_history"]))
    thr, high = float(cfg.get("threshold", u["threshold"])), float(cfg.get("high_from", u["high_from"]))
    out = []
    for sid in sorted(clean):
        vals = clean[sid]
        if all(v > 0 for v in vals.values()):
            continue                      # positive series are already read by M3
        qs = sorted(vals, key=det.q_index)
        ch = {cur: vals[cur] - vals[prev] for prev, cur in zip(qs, qs[1:]) if det.q_index(cur) - det.q_index(prev) == 1}
        keys = sorted(ch, key=det.q_index)
        jumps = []
        for i, q in enumerate(keys):
            hist = [ch[k] for k in keys[max(0, i - w):i]]
            if len(hist) < need:
                continue
            med, sd = det.robust(hist)
            if sd and abs((ch[q] - med) / sd) > thr:
                jumps.append({"q": q, "z": (ch[q] - med) / sd, "med": med, "sd": sd, "chg": ch[q]})
        skip = set()
        for a, j in enumerate(jumps):
            if a in skip:
                continue
            nxt = jumps[a + 1] if a + 1 < len(jumps) else None
            back = bool(nxt and det.q_index(nxt["q"]) - det.q_index(j["q"]) == 1 and (nxt["z"] > 0) != (j["z"] > 0)
                        and j["chg"] and 0.5 <= abs(nxt["chg"] / j["chg"]) <= 2)
            if back:
                skip.add(a + 1)
            f = {"observed_change_pct": det.r4(j["chg"]), "typical_change_pct": det.r4(j["med"]),
                 "robust_sd_pct": det.r4(j["sd"]), "window": w, "change_unit": "points"}
            if back:
                f["reversal_in"] = nxt["q"]
            obs = [(q, vals[q]) for q in qs if det.q_index(j["q"]) - 4 <= det.q_index(q) <= det.q_index(j["q"]) + 1]
            m = meta[sid]
            out.append({
                "alert_id": f"AN03-{sid}-{j['q'].replace('-', '')}", "series_id": sid, "country": m["country"],
                "country_name": m["country_name"], "measure": m["measure"], "period": j["q"], "periods": [j["q"]],
                "value": vals[j["q"]], "method": "M8_POINT_CHANGE", "control": "DT-01", "score": det.r4(abs(j["z"])),
                "threshold": thr, "severity": "High" if (abs(j["z"]) >= high or back) else "Medium", "reason_code": "AN03",
                "factors": f, "observations": [list(o) for o in obs], "status": "New",
            })
    return out


# ---------------------------------------------------------------------------------------------
# merge, link, impact, rank
# ---------------------------------------------------------------------------------------------
def _impact(a: dict) -> float:
    f = a.get("factors") or {}
    for k in ("observed_change_pct", "level_change_pct", "shift_pct", "implied_gdp_change_pct", "deviation_pct"):
        if _num(f.get(k)):
            return round(abs(f[k]), 4)
    return 0.0


def _merge(base: list[dict], extra: list[dict]) -> list[dict]:
    """Add `extra` alerts. Same alert_id as an existing alert = same finding by another implementation:
    keep one, list both methods in confirmed_by."""
    by_id = {a["alert_id"]: a for a in base}
    for a in extra:
        old = by_id.get(a["alert_id"])
        if old is None:
            base.append(a)
            by_id[a["alert_id"]] = a
        else:
            for meth in (a["method"],):
                if meth not in old["confirmed_by"]:
                    old["confirmed_by"].append(meth)
    return base


def _link_and_rank(alerts: list[dict], version: str) -> list[dict]:
    by_series: dict[str, list] = {}
    for a in alerts:
        a.setdefault("confirmed_by", [a["method"]])
        a["confirmed_by"] = sorted(set(a["confirmed_by"]))
        a["impact"] = _impact(a)
        a["impact_unit"] = "% or points of the level" if a["impact"] else "not measurable (data-quality or run alert)"
        a["config_version"] = version
        by_series.setdefault(a["series_id"], []).append(a)
    for group in by_series.values():
        spans = {a["alert_id"]: {det.q_index(p) + d for p in (a.get("periods") or [a["period"]]) for d in (-1, 0, 1)} for a in group}
        for a in group:
            near = [b for b in group if b is not a and a["reason_code"] not in NOT_A_MOVEMENT
                    and b["reason_code"] not in NOT_A_MOVEMENT and spans[a["alert_id"]] & spans[b["alert_id"]]]
            methods = {a["method"], *a["confirmed_by"]} | {m for b in near for m in [b["method"], *b["confirmed_by"]]}
            a["n_methods"] = len(methods) if a["reason_code"] not in NOT_A_MOVEMENT else len(set(a["confirmed_by"]))
            a["related_alert_ids"] = sorted(b["alert_id"] for b in near)

    def ratio(a):
        t = a["threshold"]
        return a["score"] / (t or 1) if _num(t) and _num(a["score"]) else 0

    # data-quality alerts (missing, duplicate, stale, out of limits) have no measurable impact: rank them first, since they are fixed at the source
    ordered = sorted(alerts, key=lambda a: (a["reason_code"] not in NOT_A_MOVEMENT, SEVERITY_ORDER[a["severity"]], -a["n_methods"],
                                            -a["impact"], -ratio(a), a["alert_id"]))
    for i, a in enumerate(ordered, 1):
        a["rank"] = i
    return ordered


# ---------------------------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------------------------
def detect_all(dq_alerts, clean, meta, profile, run_id="RUN") -> tuple[list[dict], dict]:
    """Return (ranked alerts, report). `dq_alerts` are the stage-2 alerts (missing, duplicates, limits)."""
    cfg = settings(profile)
    report = {"detect_all_version": VERSION, "config_version": config_version(profile), "settings": cfg,
              "methods": {}, "warnings": []}

    def run(name, fn, enabled=True):
        if not enabled:
            report["methods"][name] = {"status": "disabled", "alerts": 0}
            return []
        try:
            alerts = fn()
            report["methods"][name] = {"status": "ok", "alerts": len(alerts)}
            return alerts
        except Exception as exc:  # a method that fails must be visible, never silent and never fatal
            msg = f"{name} did not run: {type(exc).__name__}: {exc}"
            report["methods"][name] = {"status": "failed", "alerts": 0, "error": msg}
            report["warnings"].append(msg)
            return []

    alerts = [a for a in det.detect(clean, meta, profile)]
    report["methods"]["detect.py (M1-M4)"] = {"status": "ok", "alerts": len(alerts)}
    alerts = list(dq_alerts) + alerts
    for a in alerts:
        a["confirmed_by"] = [a["method"]]

    def leo(ml_on):
        L, LC = _leo_modules()
        res = LC.run_detection_all_report(_frame(meta), run_id, _leo_config(profile, cfg, ml_on))
        return [c for c in (_convert_leo(a, meta) for a in res["alerts"]) if c]

    leo_alerts = []
    if cfg["leo_rules"]["enabled"] or cfg["cusum"]["enabled"] or cfg["ml"]["enabled"]:
        ml_on = bool(cfg["ml"]["enabled"])
        try:
            leo_alerts = leo(ml_on)
            report["methods"]["detection/ (AN01-AN03, CUSUM, ML)"] = {"status": "ok", "alerts": len(leo_alerts)}
        except Exception as exc:
            if ml_on:   # most likely scikit-learn: keep every other method
                report["warnings"].append(f"Isolation Forest did not run: {type(exc).__name__}: {exc}")
                report["methods"]["M6_ISOLATION_FOREST"] = {"status": "failed", "alerts": 0, "error": str(exc)}
                leo_alerts = run("detection/ (AN01-AN03, CUSUM)", lambda: leo(False))
            else:
                report["warnings"].append(f"detection/ did not run: {type(exc).__name__}: {exc}")
                report["methods"]["detection/"] = {"status": "failed", "alerts": 0, "error": str(exc)}
    for a in leo_alerts:
        a["confirmed_by"] = [a["method"]]
    alerts = _merge(alerts, leo_alerts)
    alerts = _merge(alerts, run("M7_ROLLING_AVERAGE", lambda: rolling_average(meta, cfg["rolling_average"]),
                                cfg["rolling_average"]["enabled"]))
    alerts = _merge(alerts, run("M8_POINT_CHANGE", lambda: point_change(clean, meta, profile, cfg["point_change"]),
                                cfg["point_change"]["enabled"]))
    ranked = _link_and_rank(alerts, report["config_version"])
    by_method = {}
    for a in ranked:
        for m in a["confirmed_by"]:
            by_method[m] = by_method.get(m, 0) + 1
    report["alerts_total"] = len(ranked)
    report["alerts_by_method"] = dict(sorted(by_method.items()))
    return ranked, report
