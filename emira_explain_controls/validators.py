"""Input validation for AEGIS stage 4 (explain).

validate_alert() checks one alert against the contract in alert_schema.json and never raises.
It returns (errors, warnings):
    errors   -> the alert cannot be explained reliably: explanation marked incomplete
    warnings -> the alert is explained, but something should be looked at
validate_batch() adds checks across alerts (duplicate alert_id).
load_catalogue() reads and checks controls.yaml; it raises ConfigError with a clear message.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

import yaml

PERIOD_RE = re.compile(r"^\d{4}-Q[1-4]$")
SEVERITIES = {"High", "Medium", "Low"}
STATUSES = {"New", "Confirmed anomaly", "Expected movement", "False positive", "Deferred"}

CODE_TO_REASON = {
    "AN01": "MISSING_PERIOD", "AN02": "DUPLICATE", "AN03": "POINT_SPIKE", "AN04": "PERSISTENT_SHIFT",
    "AN05": "STALE_SERIES", "AN06": "PEER_DIVERGENCE", "AN07": "CROSS_SERIES_INCONSISTENCY",
    "AN08": "EVIDENCE_GAP", "VAL": "VALUE_OUT_OF_LIMITS", "MA_DEVIATION": "MA_DEVIATION",
    # methods added by the combined detection module (src/aegis/detect_all.py)
    "AN09": "PERSISTENT_SHIFT_CUSUM", "AN10": "ROLLING_AVERAGE_DEVIATION", "ML01": "ML_OUTLIER",
}
REASON_TO_CODE = {
    **{reason: code for code, reason in CODE_TO_REASON.items()},
    "CUSUM_SHIFT": "AN09",
    "ROLLING_AVERAGE_GAP": "AN10",
}

# Numeric factors each template needs (None = any type, checked by the template)
REQUIRED_FACTORS = {
    "AN01": {"kind": str},
    "AN02": {"duplicates": int},
    "VAL": {"limits": list},
    "AN03": {"observed_change_pct": float, "typical_change_pct": float, "robust_sd_pct": float, "window": int},
    "AN04": {"shift_start": str, "level_change_pct": float, "quarters_shifted": int},
    "AN05": {"repeated_value": float, "repeated_quarters": int},
    "AN06": {"observed_change_pct": float, "peer_median_change_pct": float, "peer_spread_pct": float},
    "AN07": {"implied_gdp_change_pct": float},        # replaced by IDENTITY_FACTORS when the alert carries an identity
    "MA_DEVIATION": {"moving_average": float, "deviation": float, "deviation_unit": str},
    "AN09": {"shift_start": str, "level_change_pct": float, "duration_quarters": int},   # or ABSOLUTE_SHIFT_FACTORS
    "AN10": {"deviation_pct": float, "rolling_mean": float, "window": int},
    "ML01": {"model": str, "observed_change_pct": float, "change_unit": str},
    "AN08": {"missing_items": list, "completion_pct": float},
}
# Codes whose score must be above the threshold for the alert to exist
SCORE_ABOVE_THRESHOLD = {"AN03", "AN04", "AN06", "AN07", "MA_DEVIATION", "AN09", "AN10", "ML01"}
# AN07 has two shapes: the identity of a published triplet, or a relationship implied by two series
IDENTITY_FACTORS = {"identity": str, "identity_residual": float}


# AN09 states its shift as a percentage, or in the unit of the series when a percentage has no meaning
ABSOLUTE_SHIFT_FACTORS = {"shift_start": str, "shift_abs": float, "duration_quarters": int}


def is_absolute_shift(a: dict) -> bool:
    """True when a CUSUM alert states its shift in the unit of the series rather than in percent."""
    f = a.get("factors")
    return isinstance(f, dict) and f.get("level_change_pct") is None and is_number(f.get("shift_abs"))


def is_identity_alert(a: dict) -> bool:
    """True when an AN07 alert states an exact identity rather than an implied relationship."""
    return isinstance(a.get("factors"), dict) and "identity_residual" in a["factors"]
RUN_LEVEL_CODES = {"AN08"}  # not tied to a series or a quarter


class ConfigError(Exception):
    """Invalid or unreadable configuration (catalogue)."""


def is_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def normalise_code(raw) -> str | None:
    s = str(raw or "").strip().upper()
    if s in CODE_TO_REASON:
        return s
    return REASON_TO_CODE.get(s)


def _check_type(name, value, kind, errors):
    if kind in (float, int):
        if not is_number(value):
            errors.append(f"{name}: number expected, got {value!r}")
        elif kind is int and float(value) != int(value):
            errors.append(f"{name}: whole number expected, got {value!r}")
    elif kind is str:
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{name}: non-empty text expected, got {value!r}")
    elif kind is list:
        if not isinstance(value, list) or not value:
            errors.append(f"{name}: non-empty list expected, got {value!r}")


def validate_alert(a) -> tuple[list, list]:
    errors, warnings = [], []
    if not isinstance(a, dict):
        return [f"alert: object expected, got {type(a).__name__}"], []

    if not isinstance(a.get("alert_id"), str) or not a["alert_id"].strip():
        errors.append("alert_id: missing or empty")

    code = normalise_code(a.get("reason_code"))
    if not code:
        errors.append(f"reason_code: unknown or empty ({a.get('reason_code')!r})")

    run_level = code in RUN_LEVEL_CODES
    if not run_level:
        if not isinstance(a.get("series_id"), str) or not a["series_id"].strip():
            errors.append("series_id: missing or empty")
        p = a.get("period")
        if not isinstance(p, str) or not PERIOD_RE.match(p):
            errors.append(f"period: YYYY-Qn expected, got {p!r}")

    periods = a.get("periods")
    if periods is not None:
        if not isinstance(periods, list) or not all(isinstance(x, str) and PERIOD_RE.match(x) for x in periods):
            errors.append(f"periods: list of YYYY-Qn expected, got {periods!r}")
            periods = None

    # score / threshold
    if not run_level:
        if not is_number(a.get("score")):
            errors.append(f"score: finite number expected, got {a.get('score')!r}")
        thr = a.get("threshold")
        if code == "VAL":
            if thr is None or (isinstance(thr, float) and not math.isfinite(thr)):
                errors.append(f"threshold: limits expected, got {thr!r}")
        elif not is_number(thr):
            errors.append(f"threshold: finite number expected, got {thr!r}")
    elif not is_number(a.get("threshold")):
        errors.append(f"threshold: finite number expected, got {a.get('threshold')!r}")

    if "value" in a and a["value"] is not None and not is_number(a["value"]):
        errors.append(f"value: finite number or null expected, got {a['value']!r}")

    if a.get("severity") not in SEVERITIES:
        errors.append(f"severity: one of {sorted(SEVERITIES)} expected, got {a.get('severity')!r}")
    if a.get("status") is not None and a.get("status") not in STATUSES:
        errors.append(f"status: one of {sorted(STATUSES)} expected, got {a.get('status')!r}")

    obs = a.get("observations")
    if not isinstance(obs, list) or not obs:
        errors.append("observations: non-empty list expected")

    f = a.get("factors", {})
    if f is None:
        f = {}
    if not isinstance(f, dict):
        errors.append(f"factors: object expected, got {type(f).__name__}")
        f = {}
    if code:
        needed = REQUIRED_FACTORS[code]
        if code == "AN07" and is_identity_alert(a):
            needed = IDENTITY_FACTORS
        elif code == "AN09" and is_absolute_shift(a):
            needed = ABSOLUTE_SHIFT_FACTORS
        for k, kind in needed.items():
            if k not in f or f[k] is None:
                errors.append(f"factors.{k}: missing")
            else:
                _check_type(f"factors.{k}", f[k], kind, errors)

    # business consistency
    if code in SCORE_ABOVE_THRESHOLD and is_number(a.get("score")) and is_number(a.get("threshold")):
        if a["score"] <= a["threshold"]:
            errors.append(f"score {a['score']} is not above threshold {a['threshold']}: the alert should not exist")
    if code == "AN02" and is_number(f.get("duplicates")) and f["duplicates"] < 2:
        errors.append("factors.duplicates: at least 2 rows expected for a duplicate")
    if code == "AN05":
        n = f.get("repeated_quarters")
        if is_number(a.get("threshold")) and is_number(n) and n < a["threshold"]:
            errors.append(f"factors.repeated_quarters {n} is below the rule threshold {a['threshold']}")
        if not periods or len(periods) < 2:
            errors.append("periods: at least 2 quarters expected for a stale series")
        elif is_number(n) and len(periods) != int(n):
            errors.append(f"periods: {len(periods)} quarters listed but factors.repeated_quarters = {n}")
    if code == "AN04" and is_number(f.get("quarters_shifted")) and periods and len(periods) != int(f["quarters_shifted"]):
        errors.append(f"periods: {len(periods)} quarters listed but factors.quarters_shifted = {f['quarters_shifted']}")
    if code == "AN09" and is_number(f.get("duration_quarters")) and periods and len(periods) != int(f["duration_quarters"]):
        errors.append(f"periods: {len(periods)} quarters listed but factors.duration_quarters = {f['duration_quarters']}")
    if code == "AN10" and is_number(f.get("quarters_flagged")) and periods and len(periods) != int(f["quarters_flagged"]):
        errors.append(f"periods: {len(periods)} quarters listed but factors.quarters_flagged = {f['quarters_flagged']}")
    if code == "AN07" and not is_identity_alert(a) and (not periods or len(periods) < 2):
        errors.append("periods: 2 quarters expected for a cross-series check")
    if code == "AN07" and is_identity_alert(a) and len(periods or []) != 1:
        errors.append("periods: 1 quarter expected for an identity check")
    if code == "VAL" and isinstance(f.get("limits"), list) and len(f["limits"]) == 2 and is_number(a.get("value")):
        lo, hi = f["limits"]
        lo_ok = lo is None or a["value"] >= lo
        hi_ok = hi is None or a["value"] <= hi
        if lo_ok and hi_ok:
            errors.append(f"value {a['value']} is inside the limits {f['limits']}: the alert should not exist")
    if code == "AN08":
        items = f.get("missing_items")
        if isinstance(items, list) and not all(isinstance(x, str) and x.strip() for x in items):
            errors.append("factors.missing_items: every item must be a non-empty text")
        cp = f.get("completion_pct")
        if is_number(cp) and not 0 <= cp <= 100:
            errors.append(f"factors.completion_pct: 0 to 100 expected, got {cp}")
    if code in ("AN03", "AN06") and is_number(a.get("value")) and a["value"] < 0 and a.get("measure") == "credit":
        warnings.append("value: negative credit amount")
    return errors, warnings


def validate_batch(alerts: list) -> dict:
    """Returns {alert_index: [batch-level errors]}."""
    ids = Counter(a.get("alert_id") for a in alerts if isinstance(a, dict) and isinstance(a.get("alert_id"), str))
    out = {}
    for i, a in enumerate(alerts):
        if isinstance(a, dict) and ids.get(a.get("alert_id"), 0) > 1:
            out[i] = [f"alert_id: duplicated in the input ({a['alert_id']})"]
    return out


REQUIRED_CONTROL_FIELDS = ["control_id", "name", "layer", "stage", "objective", "type", "active", "datasets", "fields",
                           "rule_logic", "parameters", "severity", "frequency", "owner", "reviewer_role",
                           "expected_output", "evidence", "failure_handling", "resolution_action", "version",
                           "effective_date", "source", "validation_status"]


def load_catalogue(path) -> tuple[dict, bytes]:
    """Read controls.yaml; return (catalogue, raw bytes). Raises ConfigError."""
    p = Path(path)
    try:
        raw = p.read_bytes()
    except OSError as e:
        raise ConfigError(f"catalogue not readable: {p} ({e.strerror})") from None
    try:
        cat = yaml.safe_load(raw)
    except yaml.YAMLError as e:
        raise ConfigError(f"catalogue is not valid YAML: {p}: {e}") from None
    if not isinstance(cat, dict) or not isinstance(cat.get("controls"), list) or not cat.get("catalogue_version"):
        raise ConfigError(f"catalogue {p}: 'catalogue_version' and a 'controls' list are required")
    seen = set()
    for c in cat["controls"]:
        if not isinstance(c, dict):
            raise ConfigError("catalogue: every control must be an object")
        miss = [k for k in REQUIRED_CONTROL_FIELDS if k not in c]
        if miss:
            raise ConfigError(f"catalogue: control {c.get('control_id', '?')} lacks {', '.join(miss)} (brief Appendix C.2)")
        if c["control_id"] in seen:
            raise ConfigError(f"catalogue: control {c['control_id']} defined twice")
        seen.add(c["control_id"])
    ex = next((c for c in cat["controls"] if c["control_id"] == "EX-01"), None)
    if not ex or not ex.get("active"):
        raise ConfigError("catalogue: EX-01 must exist and be active to run stage 4")
    mw = (ex.get("parameters") or {}).get("max_words")
    if not is_number(mw) or mw < 20:
        raise ConfigError(f"catalogue: EX-01 parameters.max_words must be a number >= 20, got {mw!r}")
    for an in cat.get("anomalies", []):
        if an.get("control_id") and not all(x.strip() in seen for x in str(an["control_id"]).split(",")):
            raise ConfigError(f"catalogue: anomaly {an.get('anomaly_id')} points to an unknown control {an['control_id']}")
    return cat, raw
