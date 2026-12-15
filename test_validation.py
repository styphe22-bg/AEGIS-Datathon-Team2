"""Invalid inputs: one bad alert must never crash the run or be explained as complete."""
import json
import math

import pytest

from explain import explain_alert, explain_all
from validators import validate_alert


@pytest.mark.parametrize("mutate, expected", [
    (lambda a: a.pop("period"), "period"),
    (lambda a: a.pop("alert_id"), "alert_id"),
    (lambda a: a.update(factors="spike"), "factors: object expected"),
    (lambda a: a.update(score="high"), "score"),
    (lambda a: a.update(score=math.nan), "score"),
    (lambda a: a.update(score=math.inf), "score"),
    (lambda a: a.update(reason_code="WEIRD"), "reason_code"),
    (lambda a: a.update(observations=[]), "observations"),
    (lambda a: a.update(severity="Critical"), "severity"),
    (lambda a: a.update(score=2.0), "not above threshold"),
    (lambda a: a.update(period="2022Q2"), "period"),
    (lambda a: a["factors"].pop("window"), "factors.window"),
])
def test_invalid_alert_is_flagged_not_crashing(by_code, mutate, expected):
    a = by_code("AN03")
    mutate(a)
    errors, _ = validate_alert(a)
    assert any(expected in e for e in errors), errors
    out = explain_alert(a)
    assert out["explanation_status"] == "explanation incomplete"
    assert out["explanation_variant"] == "fallback" and out["explanation"]


def test_non_dict_alert_does_not_crash():
    out = explain_alert("not an alert")
    assert out["explanation_status"] == "explanation incomplete"


def test_duplicate_count_is_required_not_invented(by_code):
    a = by_code("AN02")
    del a["factors"]["duplicates"]
    out = explain_alert(a)
    assert "factors.duplicates: missing" in out["validation_errors"]
    assert "2 times" not in out["explanation"]


def test_stale_periods_must_match_repeat_count(by_code):
    a = by_code("AN05")
    a["periods"] = a["periods"][:2]
    assert any("repeated_quarters" in e for e in validate_alert(a)[0])


def test_value_inside_limits_is_rejected(by_code):
    a = by_code("VAL")
    a["value"] = 120
    assert any("inside the limits" in e for e in validate_alert(a)[0])


def test_evidence_items_must_be_texts(by_code):
    a = by_code("AN08")
    a["factors"]["missing_items"] = ["manifest", 3]
    assert any("missing_items" in e for e in validate_alert(a)[0])


def test_one_bad_alert_does_not_stop_the_others(samples, catalogue, root):
    bad = json.loads((root / "examples" / "invalid_alerts.json").read_text())
    out = explain_all(samples + bad, catalogue)
    assert len(out) == len(samples) + len(bad)
    assert sum(x["explanation_status"] == "complete" for x in out) == len(samples)


def test_duplicate_alert_ids_are_flagged(samples, catalogue):
    out = explain_all([samples[2], dict(samples[2])], catalogue)
    assert all(x["explanation_status"] == "explanation incomplete" for x in out)
    assert "duplicated" in out[0]["validation_errors"][0]


@pytest.mark.parametrize("code, mutate, expected", [
    ("AN03", lambda a: a.update(periods=["2022Q2"]), "periods"),
    ("AN03", lambda a: a.update(value="12"), "value"),
    ("AN03", lambda a: a.update(status="Closed"), "status"),
    ("AN03", lambda a: a.update(series_id=""), "series_id"),
    ("AN04", lambda a: a.update(periods=a["periods"][:3]), "quarters_shifted"),
    ("AN07", lambda a: a.update(periods=["2023-Q4"]), "2 quarters"),
    ("AN05", lambda a: a.update(threshold=5), "below the rule threshold"),
    ("AN05", lambda a: a.pop("periods"), "at least 2 quarters"),
    ("AN08", lambda a: a["factors"].update(completion_pct=140), "0 to 100"),
    ("AN08", lambda a: a.update(threshold=None), "threshold"),
    ("VAL", lambda a: a.update(threshold=None), "limits expected"),
    ("AN01", lambda a: a["factors"].update(kind=""), "non-empty text"),
    ("AN02", lambda a: a["factors"].update(duplicates=1), "at least 2 rows"),
    ("AN02", lambda a: a["factors"].update(duplicates=2.5), "whole number"),
    ("AN08", lambda a: a["factors"].update(missing_items=[]), "non-empty list"),
])
def test_business_rules(by_code, code, mutate, expected):
    a = by_code(code)
    mutate(a)
    errors, _ = validate_alert(a)
    assert any(expected in e for e in errors), errors


def test_negative_credit_value_is_a_warning_not_an_error(by_code):
    a = by_code("AN03")
    a["value"] = -5
    errors, warnings = validate_alert(a)
    assert not errors and warnings
