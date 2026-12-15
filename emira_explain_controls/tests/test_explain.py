"""Functional tests: one per reason code, plus wording rules."""
import pytest

from explain import DISCLAIMER, explain_all, explain_alert

CODES = ["AN01", "AN02", "AN03", "AN04", "AN05", "AN06", "AN07", "VAL", "AN08"]


@pytest.mark.parametrize("code", CODES)
def test_each_reason_code_gives_complete_full_text(by_code, code):
    out = explain_alert(by_code(code))
    assert out["explanation_status"] == "complete", out["validation_errors"]
    assert out["explanation_variant"] == "full"
    assert 0 < out["explanation_words"] <= 80
    assert out["human_review_required"] is True


def test_numbers_in_text_come_from_the_alert(by_code):
    a = by_code("AN03")
    text = explain_alert(a)["explanation"]
    for v in ("9.1", "0.4", "1.1", "7.84", "3.5", "2022-Q3"):
        assert v in text


def test_an04_states_recovery_only_when_recorded(by_code):
    a = by_code("AN04")
    assert "return to the expected level was observed" in explain_alert(a)["explanation"]
    a["factors"]["returned_to_normal"] = False
    assert "still ongoing" in explain_alert(a)["explanation"]
    del a["factors"]["returned_to_normal"]
    t = explain_alert(a)["explanation"]
    assert "has not been confirmed" in t and "moves back" not in t


def test_an02_states_kept_row_only_when_recorded(by_code):
    a = by_code("AN02")
    del a["factors"]["first_row_kept"]
    t = explain_alert(a)["explanation"]
    assert "Only the first row was used" not in t and "not recorded" in t


def test_val_states_exclusion_only_when_recorded(by_code):
    a = by_code("VAL")
    del a["factors"]["excluded"]
    assert "excluded" not in explain_alert(a)["explanation"]


def test_no_text_claims_a_confirmed_error(samples):
    for a in samples:
        t = explain_alert(a)["explanation"].lower()
        assert "is an error" not in t and "confirmed error" not in t.replace("not a confirmed error", "")


def test_metadata_traces_catalogue_and_control(samples, catalogue):
    out = explain_all(samples, catalogue)
    an03 = next(x for x in out if x["anomaly_id"] == "AN03")
    assert an03["control_id"] == "DT-01" and an03["catalogue_version"] == catalogue["catalogue_version"]
    assert an03["template_version"] == "2.0"
