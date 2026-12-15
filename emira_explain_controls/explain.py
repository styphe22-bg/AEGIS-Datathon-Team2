"""AEGIS stage 4 - Explain alerts (control EX-01).

Deterministic templates, no language model: every number in an explanation comes from the alert
itself (method result), never from the error register. One bad alert never stops the others.

Usage:
    python explain.py alerts.json --controls controls.yaml --run-id RUN-2026-001 \
        -o alerts_explained.json --check-out ex01_result.json

Exit codes: 0 = EX-01 PASS, 1 = EX-01 FAIL (some explanation incomplete), 2 = input or configuration error.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from validators import (CODE_TO_REASON, ConfigError, is_number, load_catalogue, normalise_code,
                        validate_alert, validate_batch)

TEMPLATE_VERSION = "2.0"
DEFAULT_PROFILE = Path(__file__).resolve().parent.parent / "config" / "profile_bis.yaml"
DISCLAIMER = "This is a potential issue for review, not a confirmed error."


# ---------------------------------------------------------------- formatting helpers
def fmt_precise(x) -> str:
    """Keeps a small tolerance readable: 0.0002 must not be shown as 0."""
    if not is_number(x):
        return str(x)
    return f"{x:g}" if abs(x) < 0.01 else fmt(x)


def fmt(x) -> str:
    """At most 2 decimals, no trailing zeros; text left as is."""
    if is_number(x):
        return f"{x:.2f}".rstrip("0").rstrip(".")
    return str(x)


def series_label(a: dict) -> str:
    name = a.get("country_name") or a.get("country") or "Unknown country"
    sid = str(a.get("series_id") or "").upper()
    measure = a.get("measure") or ("ratio" if sid.startswith("RATIO") else "credit" if sid.startswith("CREDIT") else None)
    what = {"ratio": "credit-to-GDP ratio", "credit": "credit to the private non-financial sector"}.get(measure, str(a.get("series_id") or "series"))
    return f"{name} {what}"


def periods_of(a: dict) -> list:
    p = a.get("periods") if isinstance(a.get("periods"), list) else None
    return p or ([a["period"]] if isinstance(a.get("period"), str) else [])


def stated(flag, yes: str, no: str, unknown: str = "") -> str:
    """Only state an action or outcome when the alert records it."""
    return yes if flag is True else no if flag is False else unknown


# ---------------------------------------------------------------- full templates (one per reason code)
def full_text(code: str, a: dict) -> str:
    f, who, per = a.get("factors") or {}, series_label(a), periods_of(a)
    score, thr, period = fmt(a.get("score")), fmt(a.get("threshold")), a.get("period")
    if code == "AN01":
        return (f"{who}: {period} is flagged ({f['kind']}). The configuration expects every quarter "
                f"from the first to the latest expected period. Nothing can be checked for this quarter. {DISCLAIMER}")
    if code == "AN02":
        return (f"{who}: {period} appears {fmt(f['duplicates'])} times with the same series and period. "
                + stated(f.get("first_row_kept"), "Only the first row was used. ", "All rows were kept. ",
                         "Which row was used is not recorded. ")
                + "A duplicate can be counted twice in a report; check whether the file was loaded twice.")
    if code == "VAL":
        lo, hi = f["limits"]
        lim = f"{fmt(lo) if lo is not None else '-inf'} to {fmt(hi) if hi is not None else 'no upper limit'}"
        return (f"{who}: the value {fmt(a.get('value'))} for {period} is outside the documented limits ({lim}). "
                + stated(f.get("excluded"), "It was excluded from detection. ", "It was kept for detection. ")
                + "Check the source value and its unit.")
    if code == "AN03":
        return (f"{who}: the change in {period} is {fmt(f['observed_change_pct'])} % against a typical "
                f"{fmt(f['typical_change_pct'])} % over the previous {fmt(f['window'])} quarters (robust spread "
                f"{fmt(f['robust_sd_pct'])} %). Its score of {score} exceeds the alert limit of {thr}"
                + (f", and the value reverses in {f['reversal_in']}" if f.get("reversal_in") else "")
                + ". The score is not a percentage or proof of an error.")
    if code == "AN04":
        lc = f["level_change_pct"]
        recovery = stated(f.get("returned_to_normal"), "A return to the expected level was observed.",
                          "The shift is still ongoing.", "A return to the expected level has not been confirmed.")
        return (f"{who}: from {f['shift_start']} the level is about {fmt(abs(lc))} % {'below' if lc < 0 else 'above'} "
                f"its expected path for {fmt(f['quarters_shifted'])} quarters. {recovery} The entry change scores "
                f"{score} against a limit of {thr}. A lasting shift can be a reclassification, a break or a loading "
                f"error; compare with the preceding values.")
    if code == "AN05":
        return (f"{who}: the value {fmt(f['repeated_value'])} is repeated unchanged in {fmt(f['repeated_quarters'])} "
                f"consecutive quarters ({per[0]} to {per[-1]}). The rule flags {thr} or more repeats. "
                f"The source may not have been refreshed.")
    if code == "AN06":
        return (f"{who}: in {period} the change is {fmt(f['observed_change_pct'])} % while the other countries' median "
                f"is {fmt(f['peer_median_change_pct'])} % (spread {fmt(f['peer_spread_pct'])} %). Its score of {score} "
                f"exceeds the limit of {thr}. A country can diverge for real reasons; compare with the peer values shown.")
    if code == "AN07" and "identity_residual" in f:
        return (f"{who}: in {period} the identity {f['identity']} does not hold: the three published values leave "
                f"{fmt_precise(f['identity_residual'])} instead of zero, beyond the rounding tolerance of "
                f"{fmt_precise(a.get('threshold'))}. "
                f"One of the three related values is wrong; the related series are shown.")
    if code == "AN07":
        return (f"{who}: between {per[0]} and {per[-1]}, credit and its ratio imply a GDP change of "
                f"{fmt(f['implied_gdp_change_pct'])} %, beyond the documented tolerance of ±{thr} %. "
                f"One related value may have changed without the other.")
    if code == "AN09":
        way = {"up": "upwards", "down": "downwards"}.get(f.get("direction"), "")
        size = (f"{fmt(f['level_change_pct'])} %" if is_number(f.get("level_change_pct"))
                else f"{fmt(f.get('shift_abs'))} in the unit of the series")
        back = " The series then returned to its usual level." if f.get("ended_reason") == "returned" else (
            " The shift is still running at the end of the data." if f.get("ongoing") else "")
        return (f"{who}: a lasting shift {way} of {size} starts in {f['shift_start']} and holds for "
                f"{fmt(f['duration_quarters'])} quarters ({per[0]} to {per[-1]}). The change-point method scores {score} "
                f"against a limit of {thr}.{back} A real change in policy or in the economy can do this.")
    if code == "AN10":
        return (f"{who}: from {per[0]} to {per[-1]} the value sits {fmt(f['deviation_pct'])} % away from the average of the "
                f"previous {fmt(f['window'])} quarters ({fmt(f['rolling_mean'])}), beyond the tolerance of {thr} %. "
                f"A lasting economic movement can do this; compare with the preceding quarters.")
    if code == "ML01":
        unit = f.get("change_unit", "%")
        return (f"{who}: in {period} the {f['model']} model marks this quarter as unlike the ones it was trained on, "
                f"scoring {score} against a limit of {thr}. The observed change is {fmt(f['observed_change_pct'])} {unit}. "
                f"The model gives no reason; use the figures shown and the other methods to judge.")
    if code == "MA_DEVIATION":
        unit = f.get("deviation_unit", "%")
        return (f"{who}: in {period} the value is {fmt(f['deviation'])} {unit} away from the average of the previous "
                f"{fmt(f.get('window', ''))} quarters ({fmt(f['moving_average'])}), beyond the tolerance of {thr}. "
                f"A lasting economic movement can do this; compare with the preceding quarters.")
    if code == "AN08":
        items = f["missing_items"]
        shown = ", ".join(items[:4]) + (f" and {len(items) - 4} more" if len(items) > 4 else "")
        return (f"Run evidence: {len(items)} required item(s) missing ({shown}). Completion is "
                f"{fmt(f['completion_pct'])} % against a minimum of {thr} %. The evidence pack is marked "
                f"incomplete until these items are added.")
    raise KeyError(code)


# ---------------------------------------------------------------- short and fallback texts
READABLE = {"MISSING_PERIOD": "missing quarter or value", "DUPLICATE": "duplicate row", "POINT_SPIKE": "unusual one-off change",
            "PERSISTENT_SHIFT": "lasting change in level", "STALE_SERIES": "value repeated unchanged",
            "PEER_DIVERGENCE": "change unlike other countries", "CROSS_SERIES_INCONSISTENCY": "related series disagree",
            "EVIDENCE_GAP": "evidence missing", "VALUE_OUT_OF_LIMITS": "value outside limits",
            "CUSUM_SHIFT": "lasting change in level (CUSUM)",
            "ROLLING_AVERAGE_GAP": "far from the rolling average",
            "MA_DEVIATION": "value far from its recent average",
            "PERSISTENT_SHIFT_CUSUM": "lasting change in level found by a change-point method",
            "ROLLING_AVERAGE_DEVIATION": "value far from its rolling average",
            "ML_OUTLIER": "quarter unlike those the model was trained on"}


def short_text(code: str | None, a: dict) -> str:
    """Used when the full text is too long or the alert is invalid: states only fields present on the alert."""
    what = READABLE.get(CODE_TO_REASON.get(code), "issue of unknown type")
    parts = [f"{series_label(a)}, {a.get('period') or 'period not given'}: {what}."]
    if is_number(a.get("score")) and a.get("threshold") is not None:
        parts.append(f"Score {fmt(a['score'])}, limit {fmt(a['threshold'])}.")
    parts.append(DISCLAIMER)
    return " ".join(parts)


# ---------------------------------------------------------------- one alert
def explain_alert(a, ctx: dict | None = None) -> dict:
    """Return a new dict with explanation fields. Never raises."""
    ctx = ctx or {}
    max_words = int(ctx.get("max_words", 80))
    src = a if isinstance(a, dict) else {"alert_id": None, "raw_input": repr(a)[:200]}
    out = dict(src)
    errors, warnings = validate_alert(a)
    errors += ctx.get("batch_errors", [])
    code = normalise_code(src.get("reason_code"))

    variant, text = "fallback", ""
    if not errors:
        try:
            text, variant = full_text(code, src), "full"
        except Exception as e:  # last line of defence; validation should have caught it
            errors.append(f"template error: {type(e).__name__}: {e}")
    if variant == "full" and len(text.split()) > max_words:
        warnings.append(f"full text over {max_words} words ({len(text.split())}); short version used")
        variant = "short"
    if variant != "full":
        text = short_text(code, src)
    words = len(text.split())
    if words > max_words:
        errors.append(f"short text still over {max_words} words ({words})")

    complete = not errors and variant in ("full", "short")
    out.update({
        "anomaly_id": code,
        "reason_code": CODE_TO_REASON.get(code, src.get("reason_code")),
        "control_id": ctx.get("anomaly_controls", {}).get(code),
        "explanation": text,
        "explanation_words": words,
        "explanation_variant": variant,
        "explanation_status": "complete" if complete else "explanation incomplete",
        "validation_errors": errors,
        "validation_warnings": warnings,
        "catalogue_version": ctx.get("catalogue_version"),
        "template_version": TEMPLATE_VERSION,
        "human_review_required": True,
    })
    if out.get("status") in (None, ""):
        out["status"] = "New"
    return out


# ---------------------------------------------------------------- run level
def explain_all(alerts: list, catalogue: dict) -> list:
    ex = next(c for c in catalogue["controls"] if c["control_id"] == "EX-01")
    ctx = {"max_words": ex["parameters"]["max_words"], "catalogue_version": catalogue["catalogue_version"],
           "anomaly_controls": {an["anomaly_id"]: an["control_id"] for an in catalogue.get("anomalies", [])}}
    batch = validate_batch(alerts)
    return [explain_alert(a, dict(ctx, batch_errors=batch.get(i, []))) for i, a in enumerate(alerts)]


def settings_drift(catalogue: dict | None, profile_path=None) -> list[str]:
    """Differences between the catalogue and the settings file the detection code actually reads.

    Recorded in every EX-01 result, so a run carries the proof that the rules in force are the
    rules that were documented. Never raises: a missing settings file is reported, not fatal.
    """
    import profile_sync
    path = Path(profile_path) if profile_path else DEFAULT_PROFILE
    try:
        import yaml
        out = profile_sync.mismatches(catalogue or {}, yaml.safe_load(path.read_text(encoding="utf-8")))
        detection = path.parent / "profile_v2.yaml"
        if detection.exists():
            out += profile_sync.mismatches(catalogue or {}, yaml.safe_load(detection.read_text(encoding="utf-8")),
                                           profile_sync.SYNCED_DETECTION)
        return out
    except FileNotFoundError:
        return [f"settings file not found: {path}"]
    except Exception as exc:                       # a broken settings file must not stop the explanations
        return [f"settings file unreadable: {exc}"]


def ex01(explained: list, *, run_id=None, input_sha256=None, catalogue=None, catalogue_sha256=None,
         profile_path=None) -> dict:
    fails = [{"alert_id": x.get("alert_id"), "reasons": x["validation_errors"]} for x in explained
             if x["explanation_status"] != "complete"]
    n = len(explained)
    drift = settings_drift(catalogue, profile_path)
    return {
        "control_id": "EX-01", "run_id": run_id,
        "result": "PASS" if not fails else "FAIL",
        "alerts": n, "complete": n - len(fails), "incomplete": len(fails),
        "compliance_pct": round(100 * (n - len(fails)) / n, 2) if n else 100.0,
        "short_versions_used": sum(1 for x in explained if x["explanation_variant"] == "short"),
        "failures": fails,
        "input_sha256": input_sha256,
        "catalogue_version": (catalogue or {}).get("catalogue_version"),
        "catalogue_sha256": catalogue_sha256,
        "template_version": TEMPLATE_VERSION,
        "max_words": next((c["parameters"]["max_words"] for c in (catalogue or {}).get("controls", []) if c["control_id"] == "EX-01"), None),
        "settings_in_sync": not drift,
        "settings_drift": drift,
        "error_register_used": False,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="AEGIS stage 4: explain alerts (EX-01)")
    ap.add_argument("alerts", help="alerts.json from detect.py (a list, or an object with an 'alerts' list)")
    ap.add_argument("--controls", default="controls.yaml")
    ap.add_argument("--run-id", default=None)
    ap.add_argument("-o", "--out", default="alerts_explained.json")
    ap.add_argument("--check-out", default="ex01_result.json")
    ap.add_argument("--profile", default=None, help="settings file the detection code reads (default: ../config/profile_bis.yaml)")
    ap.add_argument("--allow-settings-drift", action="store_true",
                    help="carry on when the catalogue and the settings file disagree")
    args = ap.parse_args(argv)

    try:
        catalogue, cat_raw = load_catalogue(args.controls)
    except ConfigError as e:
        print(f"CONFIGURATION ERROR: {e}", file=sys.stderr)
        return 2
    try:
        raw = Path(args.alerts).read_bytes()
        data = json.loads(raw)
    except OSError as e:
        print(f"INPUT ERROR: cannot read {args.alerts} ({e.strerror})", file=sys.stderr)
        return 2
    except json.JSONDecodeError as e:
        print(f"INPUT ERROR: {args.alerts} is not valid JSON (line {e.lineno}, column {e.colno}: {e.msg})", file=sys.stderr)
        return 2
    alerts = data.get("alerts") if isinstance(data, dict) else data
    if not isinstance(alerts, list):
        print("INPUT ERROR: expected a list of alerts or an object with an 'alerts' list", file=sys.stderr)
        return 2

    explained = explain_all(alerts, catalogue)
    run_id = args.run_id or (data.get("run_id") if isinstance(data, dict) else None)
    res = ex01(explained, run_id=run_id, input_sha256=hashlib.sha256(raw).hexdigest(), catalogue=catalogue,
               catalogue_sha256=hashlib.sha256(cat_raw).hexdigest(), profile_path=args.profile)
    out_obj = dict(data, alerts=explained) if isinstance(data, dict) else explained
    Path(args.out).write_text(json.dumps(out_obj, indent=2, ensure_ascii=False), encoding="utf-8")
    Path(args.check_out).write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"EX-01 {res['result']}: {res['complete']}/{res['alerts']} explanations complete ({res['compliance_pct']} %) -> {args.out}")
    if res["settings_drift"]:
        for line in res["settings_drift"]:
            print(f"SETTINGS DRIFT: {line}", file=sys.stderr)
        if not args.allow_settings_drift:
            print("The catalogue and the settings the detection code reads disagree. "
                  "Fix one of the two, or pass --allow-settings-drift.", file=sys.stderr)
            return 2
    return 0 if res["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
