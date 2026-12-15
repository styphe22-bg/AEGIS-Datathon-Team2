"""Controls added by the control function after the 15 December 2026 extract.

Three controls that the detection module does not cover:

- DQ-06, current quarter present: every series must carry the latest expected quarter, filled.
  DQ-01 already alerts on any hole in the window; DQ-06 is the publication gate on the one
  quarter a reader will look at first.
- DT-03, cross-series identity: in the BIS credit-gap dataset the gap is the ratio minus its
  trend. That is an exact identity, so any residual above a rounding tolerance means one of the
  three numbers is wrong. It replaces the implied-GDP rule, which was written for a credit amount
  divided by a ratio and never fires on the new identifiers.
- DT-05, deviation from a moving average: compares a value with the mean of the previous
  quarters. Relative for a level series, absolute for a series that can cross zero, such as a
  gap, where a percentage change is meaningless.

The three take the cleaned values the detection module already produced, so they add no reading
of the file and no assumption about its layout. Parameters come from config/profile_bis.yaml.

    python extra_controls.py <run_dir> --config ../config/profile_bis.yaml --controls controls.yaml
Exit codes: 0 all pass, 1 at least one alert, 2 input or configuration error.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

MODULE_VERSION = "1.0"
# Series families that can legitimately be negative: a relative rule does not apply to them.
SIGNED_MEASURES = ("gap",)
# The identity checked by DT-03: left - middle - right = 0, per country.
IDENTITY = {"left": "CG_RATIO_", "middle": "CG_TREND_", "right": "CG_GAP_"}


def q_index(period: str) -> int:
    y, q = period.split("-Q")
    return int(y) * 4 + int(q) - 1


def q_name(i: int) -> str:
    return f"{i // 4}-Q{i % 4 + 1}"


def r4(x):
    return round(float(x), 4)


def _check(cid, name, failed, severity, n, detail):
    return {"control_id": cid, "name": name, "status": "fail" if failed else "pass",
            "severity": severity, "affected_count": n, "detail": detail}


def _alert(code, control, sid, meta, periods, severity, score, threshold, method, factors, observations, key=None):
    period = key or periods[0]
    m = meta[sid]
    return {"alert_id": f"{code}-{sid}-{period.replace('-', '')}", "series_id": sid,
            "country": m["country"], "country_name": m["country_name"], "measure": m["measure"],
            "period": period, "periods": periods, "value": m["values"].get(period),
            "method": method, "control": control, "score": r4(score), "threshold": threshold,
            "severity": severity, "reason_code": code, "factors": factors,
            "observations": [list(o) for o in observations], "status": "New"}


# ---------------------------------------------------------------- DQ-06
def dq06(clean: dict, meta: dict, profile: dict) -> tuple[dict, list]:
    """The latest expected quarter must be present and filled, in every series."""
    last = profile["expected_last_period"]
    missing = sorted(sid for sid in clean if last not in clean[sid])
    alerts = [_alert("AN01", "DQ-06", sid, meta, [last], "High", 1, 0, "M1_RULES",
                     {"kind": "latest expected quarter absent"},
                     [(q_name(q_index(last) - 1), clean[sid].get(q_name(q_index(last) - 1), "not available")),
                      (last, "absent")])
              for sid in missing]
    detail = (f"{len(missing)} series without a usable value at {last}: " + ", ".join(missing[:5])
              + (" and others" if len(missing) > 5 else "")) if missing else f"every series carries {last}"
    res = _check("DQ-06", "Current quarter present", bool(missing), "High", len(missing), detail)
    res["publishable"] = not missing
    res["series_missing"] = missing
    return res, alerts


# ---------------------------------------------------------------- DT-03
def dt03_identity(clean: dict, meta: dict, profile: dict) -> tuple[dict, list]:
    """ratio - trend - gap must be zero, within the rounding tolerance of the published values."""
    tol = float(profile["thresholds"].get("identity", {}).get("tolerance", 0.0002))
    alerts, countries = [], set()
    for sid in clean:
        if not sid.startswith(IDENTITY["left"]):
            continue
        country = sid[len(IDENTITY["left"]):]
        mid, right = IDENTITY["middle"] + country, IDENTITY["right"] + country
        if mid not in clean or right not in clean:
            continue
        countries.add(country)
        for p in sorted(set(clean[sid]) & set(clean[mid]) & set(clean[right]), key=q_index):
            residual = clean[sid][p] - clean[mid][p] - clean[right][p]
            if abs(residual) > tol:
                alerts.append(_alert("AN07", "DT-03", sid, meta, [p], "High", abs(residual), tol, "M2_CROSS_SERIES",
                                     {"related_series": f"{mid}, {right}", "identity": "ratio - trend - gap",
                                      "identity_residual": r4(residual)},
                                     [(p, clean[sid][p]), (f"{mid} {p}", clean[mid][p]),
                                      (f"{right} {p}", clean[right][p])]))
    detail = (f"{len(alerts)} quarter(s) where ratio - trend - gap exceeds {tol}"
              if alerts else f"identity holds on {len(countries)} country set(s)")
    return _check("DT-03", "Cross-series consistency", bool(alerts), "High", len(alerts), detail), alerts


# ---------------------------------------------------------------- DT-05
def dt05_moving_average(clean: dict, meta: dict, profile: dict) -> tuple[dict, list]:
    """Distance between a value and the mean of the previous quarters.

    Relative (%) for a level series, absolute (points) for a series that can cross zero.
    """
    ma = (profile.get("detection") or {}).get("rolling_average") or profile["thresholds"].get("moving_average", {})
    window = int(ma.get("window", 8))
    min_history = int(ma.get("min_history", 6))
    tol_pct = float(ma.get("threshold_pct", ma.get("tolerance_pct", 15)))
    tol_abs = float(ma.get("tolerance_abs", 15))
    alerts = []
    for sid, series in clean.items():
        signed = meta[sid]["measure"] in SIGNED_MEASURES
        quarters = sorted(series, key=q_index)
        for i, p in enumerate(quarters):
            history = [series[q] for q in quarters[max(0, i - window):i]]
            if len(history) < min_history:
                continue
            avg = mean(history)
            deviation = series[p] - avg
            if signed:
                score, threshold, unit = abs(deviation), tol_abs, "points"
            else:
                if avg == 0:
                    continue
                score, threshold, unit = abs(deviation / avg * 100), tol_pct, "%"
            if score > threshold:
                alerts.append(_alert("MA_DEVIATION", "DT-05", sid, meta, [p],
                                     "High" if score > 2 * threshold else "Medium", score, threshold, "M3_MOVING_AVERAGE",
                                     {"moving_average": r4(avg), "window": len(history),
                                      "deviation": r4(deviation), "deviation_unit": unit},
                                     [(quarters[i - 1], series[quarters[i - 1]]), (p, series[p])]))
    detail = (f"{len(alerts)} value(s) far from the mean of the previous {window} quarters"
              if alerts else f"no value far from the mean of the previous {window} quarters")
    return _check("DT-05", "Deviation from a moving average", bool(alerts), "Medium", len(alerts), detail), alerts


# ---------------------------------------------------------------- all three
def run_all(clean: dict, meta: dict, profile: dict) -> tuple[list, list]:
    checks, alerts = [], []
    for fn in (dq06, dt03_identity, dt05_moving_average):
        c, a = fn(clean, meta, profile)
        checks.append(c)
        alerts += a
    return checks, alerts


def from_csv(path: Path | str, profile: dict) -> tuple[dict, dict]:
    """Cleaned values and metadata read straight from a dataset, for a standalone run."""
    rows = list(csv.DictReader(open(path, newline="", encoding="utf-8")))
    limits = profile["thresholds"]["value_limits"]
    clean: dict[str, dict] = {}
    meta: dict[str, dict] = {}
    for r in rows:
        sid = r["series_id"]
        m = meta.setdefault(sid, {"country": r["country"], "country_name": r["country_name"],
                                  "measure": r["measure"], "values": {}})
        if r["value"] == "" or r["period"] in clean.get(sid, {}):
            continue
        v = float(r["value"])
        m["values"][r["period"]] = v
        lo, hi = limits.get(r["measure"], (None, None))
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            continue
        clean.setdefault(sid, {})[r["period"]] = v
    for sid in meta:
        clean.setdefault(sid, {})
    return clean, meta


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="DQ-06, DT-03 and DT-05 on a dataset")
    ap.add_argument("input", help="CSV dataset")
    ap.add_argument("--config", default=str(HERE.parent / "config" / "profile_bis.yaml"))
    ap.add_argument("-o", "--out", default=None)
    a = ap.parse_args(argv)
    try:
        import yaml
        profile = yaml.safe_load(Path(a.config).read_text(encoding="utf-8"))
        clean, meta = from_csv(a.input, profile)
    except (OSError, ValueError, KeyError) as exc:
        print(f"input or configuration error: {exc}", file=sys.stderr)
        return 2
    checks, alerts = run_all(clean, meta, profile)
    for c in checks:
        print(f"{c['control_id']} {c['status'].upper()}: {c['detail']}")
    if a.out:
        Path(a.out).write_text(json.dumps({"module_version": MODULE_VERSION, "checks": checks,
                                           "alerts": alerts}, indent=2, ensure_ascii=False), encoding="utf-8")
    return 1 if alerts else 0


if __name__ == "__main__":
    sys.exit(main())
