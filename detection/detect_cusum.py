"""AEGIS persistent-shift detector (V1.2): CUSUM on standardised quarterly changes, AN04.

Complementary to detect.py (AN01-AN03) and detect_ml.py (ML01): neither file is modified.
Alert type AN04 / control DT-01 / reason code PERSISTENT_SHIFT (codes of the prototype catalogue; to
be confirmed in Emira's controls.yaml before the explanation module relies on them).

What AN04 looks for
-------------------
A level that moves away from its usual path and STAYS there for several quarters (brief, Appendix
A.1: "Persistent shift - detect lasting changes in values - High beyond the set duration"). A one
quarter spike that comes back at once is AN03's job, not AN04's.

Method (deterministic, no randomness, no ML)
--------------------------------------------
1. Quarter-on-quarter change c_t (log for credit levels, difference for ratios), consecutive quarters
   only. A missing quarter cuts the series into runs; every run is analysed on its own.
2. Reference = median and robust spread (1.4826 x MAD) of the `window` changes before the point
   under test. z_t = (c_t - median) / spread, as in AN03.
3. Two-sided Page CUSUM on z:  S+_t = max(0, S+_(t-1) + z_t - k),  S-_t = max(0, S-_(t-1) - z_t - k).
   An excursion starts when a statistic leaves 0 and the reference is FROZEN while it lasts, so the
   shift cannot contaminate its own reference. It is confirmed when a statistic exceeds h.
4. Persistence: D_t = sum of (c_i - median) since the excursion started is the level deviation from
   the reference path. The shifted period is the run of quarters where |D| stays at least `end_frac`
   x its maximum (default 50 %). It ends when the level comes back (a reverse jump), after
   `max_duration` quarters, or at the end of the data.
5. Alert if the shifted period lasts at least `min_duration` quarters. Severity High from
   `high_from_duration` quarters, else Medium. Alert period = first shifted quarter.

An alert uses data up to the end of the shifted period (or of the data) and never later data. Defaults
k=2, h=8, min_history=12 were chosen on SIMULATED clean series to keep false positives low (see
docs/CUSUM_DETECTOR.md); they target large shifts and are initial assumptions, not SG thresholds.
An AN04 alert is a suggestion for human review, never a confirmed error.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

import detect

CUSUM_VERSION = "1.0.0"
detect.METHODS["AN04"] = ("DT-01", "PERSISTENT_SHIFT",
                          "Page CUSUM on robust-standardised quarterly changes + level persistence", CUSUM_VERSION)

CUSUM_DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "window": 20,               # past changes used for the reference (median, robust spread)
    "min_history": 12,          # minimum past changes (inside one run of consecutive quarters)
    "k": 2.0,                   # CUSUM allowance, in robust spreads
    "h": 8.0,                   # CUSUM decision interval, in robust spreads
    "min_duration": 2,          # quarters the level must stay shifted (below: AN03 territory)
    "high_from_duration": 4,    # High severity from this duration (quarters), else Medium
    "max_duration": 12,         # an excursion is closed after this many quarters (reference refreshed)
    "end_frac": 0.5,            # shifted while |level deviation| >= end_frac x its maximum
    "transform_by_measure": {"ratio": "diff"},
    "default_transform": "log",
}
ORDER_V12 = ["AN01", "AN02", "AN03", "AN04", "ML01"]


def _cfg(config: dict | None) -> dict:
    cfg = dict(CUSUM_DEFAULTS)
    if config and isinstance(config.get("cusum"), dict):
        cfg.update(config["cusum"])
    _validate(cfg)
    return cfg


def _validate(cfg: dict) -> None:
    problems = []
    if not cfg["k"] >= 0:
        problems.append("k must be >= 0")
    if not cfg["h"] > 0:
        problems.append("h must be > 0")
    if int(cfg["min_history"]) < 3:
        problems.append("min_history must be >= 3")
    if int(cfg["window"]) < int(cfg["min_history"]):
        problems.append("window must be >= min_history")
    if int(cfg["min_duration"]) < 1:
        problems.append("min_duration must be >= 1")
    if int(cfg["max_duration"]) < int(cfg["min_duration"]):
        problems.append("max_duration must be >= min_duration")
    if not 0 < cfg["end_frac"] < 1:
        problems.append("end_frac must be in (0, 1)")
    if problems:
        raise ValueError("invalid cusum configuration: " + "; ".join(problems))


def scan_changes(changes: list[float], cfg: dict) -> tuple[list[dict], int]:
    """Scan one run of consecutive changes. Returns (events, zero_dispersion_count).

    Each event: start (index of the first shifted change), duration, direction, peak (largest CUSUM
    value), level_deviation (median of D over the shifted quarters, in change units), ended_reason
    ('returned' | 'max_duration' | 'end_of_run'), and the frozen reference (median, spread, window)."""
    n = len(changes)
    k, h, W = float(cfg["k"]), float(cfg["h"]), int(cfg["window"])
    min_hist, max_dur = int(cfg["min_history"]), int(cfg["max_duration"])
    min_dur, frac = int(cfg["min_duration"]), float(cfg["end_frac"])
    events: list[dict] = []
    zero_disp = 0
    t = min_hist
    while t < n:
        lo = max(0, t - W)
        hist = np.asarray(changes[lo:t], dtype=float)
        med = float(np.median(hist))
        spread = detect.MAD_SCALE * float(np.median(np.abs(hist - med)))
        if not spread > 0:
            zero_disp += 1
            t += 1
            continue
        z = (changes[t] - med) / spread
        s_up, s_dn = max(0.0, z - k), max(0.0, -z - k)
        if s_up == 0 and s_dn == 0:
            t += 1
            continue
        start = t
        dev = [changes[t] - med]
        peak = max(s_up, s_dn)
        confirmed = peak > h
        reason, end, u = "end_of_run", n, t + 1
        while u < n:
            z = (changes[u] - med) / spread
            s_up, s_dn = max(0.0, s_up + z - k), max(0.0, s_dn - z - k)
            peak = max(peak, s_up, s_dn)
            confirmed = confirmed or peak > h
            dev.append(dev[-1] + changes[u] - med)
            if confirmed and abs(dev[-1]) < frac * max(abs(d) for d in dev):
                end, reason = u, "returned"
                break
            if not confirmed and s_up == 0 and s_dn == 0:
                end, reason = u, "drained"
                break
            if u - start + 1 >= max_dur:
                end, reason = u + 1, "max_duration"
                break
            u += 1
        if confirmed:
            path = np.asarray(dev[:-1] if reason == "returned" else dev, dtype=float)
            sign = float(np.sign(path[int(np.argmax(np.abs(path)))]))
            shifted = path * sign >= frac * float(np.max(np.abs(path)))
            first = int(np.argmax(shifted))
            last = first
            while last < len(shifted) and shifted[last]:
                last += 1
            if last - first >= min_dur:
                events.append({
                    "start": start + first, "duration": last - first, "direction": "up" if sign > 0 else "down",
                    "peak": peak, "level_deviation": float(np.median(path[first:last])),
                    "ended_reason": reason if last == len(shifted) else "returned",
                    "median": med, "spread": spread, "ref_from": lo, "ref_to": t - 1,
                    "excursion_start": start,
                })
        t = end + 1 if reason == "returned" else max(end, start + 1)
    return events, zero_disp


def _runs(changes: list[tuple[int, float]]) -> list[list[tuple[int, float]]]:
    """Split (period_idx, change) pairs into runs of consecutive quarters."""
    runs: list[list[tuple[int, float]]] = []
    for item in changes:
        if runs and item[0] == runs[-1][-1][0] + 1:
            runs[-1].append(item)
        else:
            runs.append([item])
    return runs


def detect_persistent_shifts(work: pd.DataFrame, run_id: str, config: dict | None = None,
                             key_cols: list[str] | None = None) -> tuple[list[dict], list[dict]]:
    """Return (AN04 alerts, coverage). `work` = deduplicated working copy (see detect.detect_duplicates)."""
    cfg = _cfg(config)
    key_cols = key_cols or ["series_id", "country"]
    alerts: list[dict] = []
    coverage: list[dict] = []
    for skey, g in detect._valid_rows(work).groupby("series_key", sort=True):
        dims = detect._key_dims(g, key_cols)
        transform = cfg["transform_by_measure"].get(dims.get("measure", ""), cfg["default_transform"])
        g = g.sort_values(["period_idx", "row_ref"])
        vals = {int(p): float(v) for p, v in zip(g["period_idx"], g["value"]) if pd.notna(v) and np.isfinite(v)}
        last_idx = max(vals) if vals else -1
        changes: list[tuple[int, float]] = []
        for p in sorted(vals):
            if p - 1 not in vals:
                continue
            a, b = vals[p - 1], vals[p]
            if transform == "log":
                if a <= 0 or b <= 0:
                    continue
                changes.append((p, math.log(b / a)))
            else:
                changes.append((p, b - a))
        for run in _runs(changes):
            idxs = [p for p, _ in run]
            vec = [c for _, c in run]
            events, zero_disp = scan_changes(vec, cfg)
            coverage.append({"series_id": dims["series_id"], "country": dims["country"],
                             "from": detect.index_to_period(idxs[0]), "to": detect.index_to_period(idxs[-1]),
                             "changes": len(vec), "evaluable": len(vec) > cfg["min_history"],
                             "zero_dispersion_quarters": zero_disp, "events": len(events)})
            for ev in events:
                i0 = ev["start"]
                p0 = idxs[i0]
                last_p = p0 + ev["duration"] - 1
                reason = ev["ended_reason"]
                if reason == "end_of_run":
                    reason = "end_of_data" if idxs[-1] == last_idx else "gap_after_shift"
                ongoing = reason in ("end_of_data", "max_duration")
                dev = ev["level_deviation"]
                after = [{"period": detect.index_to_period(p), "value": detect._num(vals[p])}
                         for p in range(p0, last_p + 1) if p in vals]
                prev_v, first_v = vals[p0 - 1], vals[p0]
                lo_c, hi_c = ev["median"] - cfg["k"] * ev["spread"], ev["median"] + cfg["k"] * ev["spread"]
                exp_range = [prev_v * math.exp(lo_c), prev_v * math.exp(hi_c)] if transform == "log" \
                    else [prev_v + lo_c, prev_v + hi_c]
                a = detect._base_alert("AN04", run_id, dims, detect.index_to_period(p0), skey)
                a.update({"observed_value": detect._num(first_v), "score": detect._num(ev["peak"], 4),
                          "threshold": float(cfg["h"]),
                          "severity": "High" if ev["duration"] >= cfg["high_from_duration"] else "Medium",
                          "expected_range": [detect._num(exp_range[0], 6), detect._num(exp_range[1], 6)]})
                a["factors"] = {
                    "direction": ev["direction"], "transform": transform,
                    "shift_start": detect.index_to_period(p0),
                    "shift_end": None if ongoing else detect.index_to_period(last_p),
                    "last_shifted_period": detect.index_to_period(last_p),
                    "duration_quarters": ev["duration"], "ongoing": ongoing, "ended_reason": reason,
                    "shift_pct": detect._num((math.exp(dev) - 1) * 100, 2) if transform == "log" else None,
                    "shift_abs": detect._num(dev, 6) if transform != "log" else None,
                    "level_deviation": detect._num(dev, 6),
                    "before_period": detect.index_to_period(p0 - 1), "before_value": detect._num(prev_v),
                    "after_values": after,
                    "cusum_peak": detect._num(ev["peak"], 4), "k": cfg["k"], "h": cfg["h"],
                    "reference_median_change": detect._num(ev["median"]),
                    "reference_robust_spread": detect._num(ev["spread"]),
                    "reference_from": detect.index_to_period(idxs[ev["ref_from"]]),
                    "reference_to": detect.index_to_period(idxs[ev["ref_to"]]),
                    "reference_count": ev["ref_to"] - ev["ref_from"] + 1,
                    "min_duration": cfg["min_duration"], "high_from_duration": cfg["high_from_duration"],
                    "max_duration": cfg["max_duration"],
                    "expected_range_meaning": "level range for the first shifted quarter: previous value moved by "
                                              "the reference median change +/- k robust spreads",
                    "score_meaning": "largest CUSUM statistic reached (robust-spread units, threshold h); "
                                     "not a probability, not proof of an error",
                }
                alerts.append(a)
    return alerts, coverage


def _link_an03(an04: list[dict], an03: list[dict]) -> None:
    """Record which AN03 alerts fall inside each shifted period (start jump, return jump)."""
    for a in an04:
        start = detect.period_index(a["factors"]["shift_start"])
        stop = detect.period_index(a["factors"]["last_shifted_period"]) + 1  # return jump quarter included
        ids = sorted(b["alert_id"] for b in an03
                     if b["series_id"] == a["series_id"] and b["country"] == a["country"]
                     and start <= detect.period_index(b["period"]) <= stop)
        a["factors"]["also_flagged_by_an03"] = bool(ids)
        a["factors"]["linked_an03_alert_ids"] = ids


def run_detection_all_report(df: pd.DataFrame, run_id: str, config: dict | None = None) -> dict:
    """AN01-AN03 (detect.py, unchanged) + AN04 (CUSUM) + ML01 only if config {"ml": {"enabled": true}}.

    Returns the same report structure as detect.run_detection_report, plus a "cusum" block."""
    cfg = _cfg(config)  # validates the cusum section early
    ml_on = bool((config or {}).get("ml", {}).get("enabled", False))
    if ml_on:
        import detect_ml  # requires scikit-learn
        base = detect_ml.run_detection_ml_report(df, run_id, config)
    else:
        base = detect.run_detection_report(df, run_id, config)
    mcfg = detect.merge_config(config)
    if not (config and isinstance(config.get("ranking"), dict) and "type_order" in config["ranking"]):
        mcfg["ranking"]["type_order"] = list(ORDER_V12)
    counts = dict(base["alert_counts"])
    if cfg["enabled"]:
        work, issues = detect.validate_input(df, mcfg)
        _, dedup, _ = detect.detect_duplicates(work, run_id, mcfg, issues["key_columns"])
        an04, coverage = detect_persistent_shifts(dedup, run_id, config, issues["key_columns"])
        detect._assign_ids(an04)
        _link_an03(an04, [a for a in base["alerts"] if a["anomaly_type"] == "AN03"])
        for a in an04:
            a.pop("_series_key", None)
        base["alerts"] = detect.rank_alerts(base["alerts"] + an04, mcfg)
        counts["AN04"] = len(an04)
        base["cusum"] = {"config": cfg, "cusum_version": CUSUM_VERSION, "coverage": coverage,
                         "status": "initial thresholds on simulated data; codes AN04 / DT-01 / PERSISTENT_SHIFT "
                                   "to be confirmed in controls.yaml"}
    else:
        base["alerts"] = detect.rank_alerts(base["alerts"], mcfg)
    base["alert_counts"] = counts
    base["config"] = mcfg
    return base


def run_detection(df: pd.DataFrame, run_id: str, config: dict | None = None) -> list[dict]:
    """Public entry point for run.py (V1.2): ranked, JSON-serialisable alert list (AN01-AN04, ML01 if enabled)."""
    return run_detection_all_report(df, run_id, config)["alerts"]


def main(argv: list[str] | None = None) -> int:
    """CLI: python detect_cusum.py --input ... --output alerts.json --run-id ... [--config ...] [--report ...] [--with-ml]"""
    import argparse, hashlib, json
    p = argparse.ArgumentParser(description="AEGIS detection engine V1.2: AN01-AN04 (+ ML01 with --with-ml)")
    p.add_argument("--input", required=True)
    p.add_argument("--output", default="alerts.json")
    p.add_argument("--run-id", required=True)
    p.add_argument("--config", default=None)
    p.add_argument("--report", default=None)
    p.add_argument("--with-ml", action="store_true", help="also run the experimental ML01 (needs scikit-learn)")
    a = p.parse_args(argv)
    config = detect.load_config(a.config) or {}
    if a.with_ml:
        config.setdefault("ml", {})["enabled"] = True
    df = pd.read_csv(a.input, dtype=str, keep_default_na=False, na_values=[""])
    report = run_detection_all_report(df, a.run_id, config)
    digest = detect.save_alerts(report["alerts"], a.output)
    if a.report:
        with open(a.input, "rb") as fh:
            report["input_file"] = {"path": a.input, "sha256": hashlib.sha256(fh.read()).hexdigest()}
        report["output_file"] = {"path": a.output, "sha256": digest}
        with open(a.report, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2, allow_nan=False)
    print(f"{len(report['alerts'])} alerts -> {a.output} {report['alert_counts']} | sha256 {digest[:12]}")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
