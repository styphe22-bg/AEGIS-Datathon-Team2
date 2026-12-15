"""Edge cases: word limit, negative values, long lists, empty input."""
from explain import explain_alert, explain_all


def test_too_long_full_text_falls_back_to_short_version(by_code):
    out = explain_alert(by_code("AN03"), {"max_words": 30})
    assert out["explanation_variant"] == "short"
    assert out["explanation_words"] <= 30 and out["explanation_status"] == "complete"


def test_limit_too_small_even_for_short_text_fails(by_code):
    out = explain_alert(by_code("AN03"), {"max_words": 8})
    assert out["explanation_status"] == "explanation incomplete"
    assert any("still over" in e for e in out["validation_errors"])


def test_negative_level_change_reads_below(by_code):
    assert "below its expected path" in explain_alert(by_code("AN04"))["explanation"]


def test_many_missing_evidence_items_stay_under_80_words(by_code):
    a = by_code("AN08")
    a["factors"]["missing_items"] = [f"item_{i}" for i in range(40)]
    out = explain_alert(a)
    assert out["explanation_words"] <= 80 and "36 more" in out["explanation"]


def test_empty_alert_list(catalogue):
    assert explain_all([], catalogue) == []


def test_reason_name_and_code_are_equivalent(by_code):
    a, b = by_code("AN03"), by_code("AN03")
    b["reason_code"] = "POINT_SPIKE"
    assert explain_alert(a)["explanation"] == explain_alert(b)["explanation"]
