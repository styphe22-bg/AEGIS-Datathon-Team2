"""Stages 2 and 3: data quality and detection (port of the prototype v1.8 engine).

Output follows emira_explain_controls/alert_schema.json. Settings come from the profile.
Owner: Leo (to review).
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from statistics import median

PERIOD_RE = re.compile(r"^\d{4}-Q[1-4]$")
SEVERITY_ORDER = {"High": 0, "Medium": 1, "Low": 2}


def q_index(period: str) -> int:
    return int(period[:4]) * 4 + int(period[-1]) - 1


def q_name(i: int) -> str:
    return f"{i // 4}-Q{i % 4 + 1}"


def robust(values):
    med = median(values)
    return med, 1.4826 * median(abs(v - med) for v in values)


def r4(x):
    return round(x, 4)


def pct(log_change):
    return r4((math.exp(log_change) - 1) * 100)


class _Alerts(list):
    def __init__(self, meta):
        super().__init__()
        self.meta = meta

    def add(self, code, control, sid, periods, severity, score, threshold, method, factors, observations, key=None):
        period = key or periods[0]
        m = self.meta[sid]
        self.append({
            "alert_id": f"{code}-{sid}-{period.replace('-', '')}", "series_id": sid,
            "country": m["country"], "country_name": m["country_name"], "measure": m["measure"],
            "period": period, "periods": periods, "value": m["values"].get(period),
            "method": method, "control": control, "score": r4(score), "threshold": threshold,
            "severity": severity, "reason_code": code, "factors": factors,
            "observations": [list(o) for o in observations], "status": "New",
        })


def quality(rows, profile):
    """Return (checks, alerts, clean_values, meta, bridge)."""
    limits = profile["thresholds"]["value_limits"]
    first, last = q_index(profile["expected_first_period"]), q_index(profile["expected_last_period"])
    by_series = defaultdict(list)
    for r in rows:
        by_series[r["series_id"]].append(r)
    meta = {sid: {"country": rs[0]["country"], "country_name": rs[0]["country_name"],
                  "measure": rs[0]["measure"], "values": {}} for sid, rs in by_series.items()}
    alerts = _Alerts(meta)
    clean = {sid: {} for sid in by_series}
    absent = empty = dup = out = late = 0
    for sid, rs in by_series.items():
        seen = {}
        for r in rs:
            p = r["period"]
            sev_missing = "High" if p == profile["expected_last_period"] else "Medium"
            if p in seen:
                dup += 1
                alerts.add("AN02", "DQ-02", sid, [p], "High", 2, 1, "M1_RULES",
                           {"duplicates": 2, "first_row_kept": True}, [(p, seen[p]), (p, r["value"])])
                continue
            seen[p] = r["value"]
            if r["value"] == "":
                empty += 1
                alerts.add("AN01", "DQ-01", sid, [p], sev_missing, 1, 0, "M1_RULES",
                           {"kind": "missing value in an existing row"}, [(p, "empty")])
                continue
            v = float(r["value"])
            meta[sid]["values"][p] = v
            measure = meta[sid]["measure"]
            if measure not in limits:
                raise ValueError(f"measure '{measure}' (series {sid}) has no limits in the profile; declared measures: {sorted(limits)}")
            lo, hi = limits[measure]
            if (lo is not None and v < lo) or (hi is not None and v > hi):
                out += 1
                alerts.add("VAL", "DQ-03", sid, [p], "High", v, f"{lo} to {hi if hi is not None else 'no limit'}",
                           "M1_RULES", {"limits": [lo, hi], "excluded": True}, [(p, v)])
                continue
            clean[sid][p] = v
        series_first = profile.get("series_first_period", {}).get(sid)
        start = q_index(series_first) if series_first else first
        for i in range(start, last + 1):
            q = q_name(i)
            if q not in seen:
                absent += 1
                is_last = q == profile["expected_last_period"]
                alerts.add("AN01", "DQ-01", sid, [q], "High" if is_last else "Medium", 1, 0, "M1_RULES",
                           {"kind": "latest expected quarter absent" if is_last else "quarter absent from the file"},
                           [(q_name(i - 1), clean[sid].get(q_name(i - 1), "not available")), (q, "absent")])
        if max(seen, key=q_index) != profile["expected_last_period"]:
            late += 1
    passed = sum(len(v) for v in clean.values())
    bridge = {"rows_received": len(rows), "duplicates_excluded": dup, "empty_values_excluded": empty,
              "out_of_limits_excluded": out, "rows_passed": passed,
              "balanced": len(rows) == dup + empty + out + passed}

    def check(cid, name, failed, severity, n, detail):
        return {"control_id": cid, "name": name, "status": "fail" if failed else "pass",
                "severity": severity, "affected_count": n, "detail": detail}

    checks = [
        check("DQ-01", "Completeness", absent + empty, "High", absent + empty, f"{absent} absent quarter(s), {empty} empty value(s)"),
        check("DQ-02", "Uniqueness", dup, "High", dup, f"{dup} duplicate row(s)"),
        check("DQ-03", "Validity", out, "High", out, f"{out} value(s) outside limits"),
        check("DQ-04", "Timeliness", late, "Medium", late, f"{late} series not reaching {profile['expected_last_period']}"),
        check("DQ-05", "Reconciliation", not bridge["balanced"], "High", 0,
              f"{len(rows)} in = {dup} duplicates + {empty} empty + {out} out of limits + {passed} passed"),
    ]
    return checks, alerts, clean, meta, bridge


def _level_shift(series, periods):
    """Median gap (%) between the shifted quarters and a straight line joining the quarters around them."""
    a, b = q_index(periods[0]) - 1, q_index(periods[-1]) + 1
    va, vb = series.get(q_name(a)), series.get(q_name(b))
    if va is None or vb is None:
        return 0.0
    gaps = [(series[p] / (va + (vb - va) * (q_index(p) - a) / (b - a)) - 1) * 100 for p in periods if p in series]
    return r4(median(gaps)) if gaps else 0.0


def detect(clean, meta, profile):
    th = profile["thresholds"]
    u, peer, cross, stale = th["unusual_change"], th["peer"], th["cross_series"], th["stale"]
    alerts = _Alerts(meta)

    def quarters(sid):
        return sorted(clean[sid], key=q_index)

    def changes(sid):
        q, out = quarters(sid), {}
        for prev, cur in zip(q, q[1:]):
            if q_index(cur) - q_index(prev) == 1 and clean[sid][cur] > 0 and clean[sid][prev] > 0:
                out[cur] = math.log(clean[sid][cur] / clean[sid][prev])
        return out

    # DT-02: value repeated unchanged
    for sid in clean:
        q, run = quarters(sid), []
        for prev, cur in zip(q, q[1:] + [None]):
            if cur and q_index(cur) - q_index(prev) == 1 and clean[sid][cur] == clean[sid][prev]:
                run.append(cur)
                continue
            if len(run) >= stale["min_repeats"]:
                obs = [q_name(q_index(run[0]) - 1)] + run
                alerts.add("AN05", "DT-02", sid, run, "Medium", len(run), stale["min_repeats"], "M1_RULES",
                           {"repeated_value": clean[sid][run[0]], "repeated_quarters": len(run)},
                           [(p, clean[sid][p]) for p in obs])
            run = []

    # DT-03: credit and ratio of the same country must imply a smooth GDP
    for sid in [s for s in clean if s.startswith("CREDIT_")]:
        rid = sid.replace("CREDIT_", "RATIO_")
        c, r = clean[sid], clean.get(rid, {})
        for q in quarters(sid):
            p = q_name(q_index(q) - 1)
            if p not in c or p not in r or q not in r or not (r[q] and r[p] and c[p]):
                continue
            chg = ((c[q] / r[q]) / (c[p] / r[p]) - 1) * 100
            if abs(chg) > cross["tolerance_pct"]:
                alerts.add("AN07", "DT-03", sid, [p, q], "High", abs(chg), cross["tolerance_pct"], "M2_CROSS_SERIES",
                           {"related_series": rid, "implied_gdp_change_pct": r4(chg)},
                           [(p, c[p]), (q, c[q]), (f"{rid} {p}", r[p]), (f"{rid} {q}", r[q])], key=q)

    # DT-01: robust z-score of the quarterly change against the series' own past
    for sid in clean:
        ch = changes(sid)
        keys = sorted(ch, key=q_index)
        jumps = []
        for i, q in enumerate(keys):
            hist = [ch[k] for k in keys[max(0, i - u["window"]):i]]
            if len(hist) < u["min_history"]:
                continue
            med, sd = robust(hist)
            if sd and abs((ch[q] - med) / sd) > u["threshold"]:
                jumps.append({"q": q, "z": (ch[q] - med) / sd, "med": med, "sd": sd, "chg": ch[q]})
        used = set()
        for a, j in enumerate(jumps):
            if a in used:
                continue
            pair = None
            for b in range(a + 1, len(jumps)):
                o = jumps[b]
                if q_index(o["q"]) - q_index(j["q"]) > u["shift_max"]:
                    break
                if b not in used and (j["z"] > 0) != (o["z"] > 0) and j["chg"] and 0.5 <= abs(o["chg"] / j["chg"]) <= 2:
                    pair = b
                    break
            s = clean[sid]
            f = {"observed_change_pct": pct(j["chg"]), "typical_change_pct": pct(j["med"]),
                 "robust_sd_pct": r4(j["sd"] * 100), "window": u["window"]}
            sev = "High" if abs(j["z"]) >= u["high_from"] else "Medium"
            win = [(q, s[q]) for q in quarters(sid) if q_index(j["q"]) - 4 <= q_index(q) <= q_index(j["q"]) + 1]
            if pair is None:
                alerts.add("AN03", "DT-01", sid, [j["q"]], sev, abs(j["z"]), u["threshold"], "M3_MEDIAN_MAD", f, win)
                continue
            used.add(pair)
            end = jumps[pair]["q"]
            gap = q_index(end) - q_index(j["q"])
            periods = [q_name(i) for i in range(q_index(j["q"]), q_index(end))]
            if gap == 1:
                alerts.add("AN03", "DT-01", sid, periods, sev, abs(j["z"]), u["threshold"], "M3_MEDIAN_MAD",
                           dict(f, reversal_in=end), win)
            elif gap >= u["shift_min"]:
                periods = [p for p in periods if p in s]
                alerts.add("AN04", "DT-01", sid, periods, "High", abs(j["z"]), u["threshold"], "M3_MEDIAN_MAD",
                           dict(f, shift_start=j["q"], quarters_shifted=len(periods), returned_to_normal=True,
                                level_change_pct=_level_shift(s, periods)),
                           [(q, s[q]) for q in quarters(sid) if q_index(j["q"]) - 2 <= q_index(q) <= q_index(end)])

    # DT-04: same measure, same quarter, compared with the other countries
    by_measure = defaultdict(list)
    for sid in clean:
        by_measure[meta[sid]["measure"]].append(sid)
    for sids in by_measure.values():
        ch = {s: changes(s) for s in sids}
        for q in sorted({k for s in sids for k in ch[s]}, key=q_index):
            avail = [s for s in sids if q in ch[s]]
            if len(avail) < peer["min_group"]:
                continue
            dev = {}
            for s in avail:
                hist = [ch[s][k] for k in sorted(ch[s], key=q_index) if q_index(k) < q_index(q)][-u["window"]:]
                if len(hist) >= u["min_history"]:
                    dev[s] = ch[s][q] - median(hist)
            if len(dev) < peer["min_group"]:
                continue
            for sid in dev:
                med, sd = robust([dev[s] for s in dev if s != sid])
                spread = max(sd, peer["min_spread"])
                z = (dev[sid] - med) / spread
                if abs(z) > peer["threshold"]:
                    alerts.add("AN06", "DT-04", sid, [q], "Medium", abs(z), peer["threshold"], "M4_PEER",
                               {"observed_change_pct": pct(ch[sid][q]), "peer_median_change_pct": pct(med),
                                "peer_spread_pct": r4(spread * 100), "peers": [meta[s]["country"] for s in dev if s != sid]},
                               [(meta[s]["country"], pct(ch[s][q])) for s in dev])
    return alerts


def rank(alerts):
    def ratio(a):
        t = a["threshold"]
        return a["score"] / (t or 1) if isinstance(t, (int, float)) else 0

    ordered = sorted(alerts, key=lambda a: (SEVERITY_ORDER[a["severity"]], -ratio(a), a["alert_id"]))
    for i, a in enumerate(ordered, 1):
        a["rank"] = i
    return ordered
