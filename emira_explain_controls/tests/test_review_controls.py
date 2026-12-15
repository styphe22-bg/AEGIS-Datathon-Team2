"""RV-02 (deferred follow-up) and RV-03 (accepted-proposal sampling)."""
from __future__ import annotations

import datetime as dt
import json

import pytest

from review_controls import evaluate, latest_decisions, load_reviews, main, rv02, rv03

TODAY = dt.date(2026, 12, 15)
P2 = {"reminder_after_days": 0, "escalate_after_days": 5}
P3 = {"max_accepted_unchanged_pct": 80, "sample_pct": 10, "min_sample": 1}


def deferred(aid, target, owner="leo"):
    return {"alert_id": aid, "status": "Deferred", "reviewer_id": "emira", "reason": "waiting",
            "info_needed": "source confirmation", "follow_up_owner": owner, "target_review_date": target}


# ------------------------------------------------------------------ reading
def test_latest_decision_per_alert_wins():
    reviews = [deferred("A-1", "2026-12-01"), {"alert_id": "A-1", "status": "Confirmed anomaly"}]
    assert latest_decisions(reviews)["A-1"]["status"] == "Confirmed anomaly"


def test_no_review_file_is_not_an_error(tmp_path):
    assert load_reviews(tmp_path) == []


def test_a_broken_review_line_is_reported(tmp_path):
    (tmp_path / "reviews.jsonl").write_text('{"alert_id": "A-1"}\nnot json\n', encoding="utf-8")
    with pytest.raises(ValueError, match="line 2"):
        load_reviews(tmp_path)


# ------------------------------------------------------------------ RV-02
def test_rv02_passes_when_nothing_is_overdue():
    res = rv02([deferred("A-1", "2026-12-31")], P2, TODAY)
    assert res["status"] == "pass" and res["overdue"] == []


def test_rv02_reminds_before_the_escalation_delay():
    res = rv02([deferred("A-1", "2026-12-13")], P2, TODAY)
    assert res["status"] == "fail" and res["overdue"][0]["level"] == 0
    assert res["overdue"][0]["action"].startswith("remind")


def test_rv02_escalates_after_the_delay():
    res = rv02([deferred("A-1", "2026-12-09")], P2, TODAY)
    assert res["overdue"][0]["days_overdue"] == 6 and res["overdue"][0]["level"] == 1
    assert "escalate" in res["overdue"][0]["action"]


def test_rv02_reports_a_deferred_alert_with_no_target_date():
    res = rv02([deferred("A-1", None)], P2, TODAY)
    assert res["status"] == "fail" and res["missing_target_date"][0]["alert_id"] == "A-1"


def test_rv02_ignores_an_alert_that_was_decided_afterwards():
    reviews = [deferred("A-1", "2026-12-01"),
               {"alert_id": "A-1", "status": "Confirmed anomaly", "reviewer_id": "emira"}]
    assert rv02(reviews, P2, TODAY)["status"] == "pass"


def test_rv02_keeps_the_follow_up_owner_and_the_date_it_was_evaluated_on():
    res = rv02([deferred("A-1", "2026-12-01", owner="basma")], P2, TODAY)
    assert res["overdue"][0]["follow_up_owner"] == "basma" and res["evaluated_on"] == "2026-12-15"


# ------------------------------------------------------------------ RV-03
def confirmations(n, first=0):
    return [{"alert_id": f"A-{i}", "status": "Confirmed anomaly"} for i in range(first, first + n)]


def test_rv03_passes_when_decisions_are_mixed():
    reviews = confirmations(7) + [{"alert_id": f"A-{i}", "status": "False positive"} for i in (7, 8, 9)]
    res = rv03([{"alert_id": f"A-{i}"} for i in range(10)], reviews, P3)
    assert res["status"] == "pass" and res["accepted_unchanged_pct"] == 70.0


def test_rv03_fails_above_the_limit_and_draws_a_sample():
    res = rv03([{"alert_id": f"A-{i}"} for i in range(10)], confirmations(10), P3)
    assert res["status"] == "fail" and res["accepted_unchanged_pct"] == 100.0
    assert len(res["sample_for_second_review"]) == 1


def test_rv03_sample_is_the_same_on_a_replay():
    alerts, reviews = [{"alert_id": f"A-{i}"} for i in range(40)], confirmations(40)
    a = rv03(alerts, reviews, P3, seed=42)["sample_for_second_review"]
    b = rv03(alerts, reviews, P3, seed=42)["sample_for_second_review"]
    assert a == b and len(a) == 4


def test_rv03_sample_never_empty_when_the_limit_is_passed():
    res = rv03([{"alert_id": "A-0"}], confirmations(1), P3)
    assert res["sample_for_second_review"] == ["A-0"]


def test_rv03_passes_when_no_decision_was_recorded():
    res = rv03([{"alert_id": "A-0"}], [], P3)
    assert res["status"] == "pass" and res["decisions"] == 0


def test_rv03_ignores_a_decision_on_an_alert_of_another_run():
    reviews = confirmations(1) + [{"alert_id": "OTHER", "status": "Confirmed anomaly"}]
    assert rv03([{"alert_id": "A-0"}], reviews, P3)["decisions"] == 1


# ------------------------------------------------------------------ both, and the CLI
@pytest.fixture
def run_with_reviews(tmp_path):
    d = tmp_path / "RUN-T"
    d.mkdir()
    (d / "run.json").write_text(json.dumps({"run_id": "RUN-T"}), encoding="utf-8")
    (d / "alerts.json").write_text(json.dumps({"alerts": [{"alert_id": f"A-{i}"} for i in range(5)]}), encoding="utf-8")
    with open(d / "reviews.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps(deferred("A-0", "2026-01-01")) + "\n")
        for r in confirmations(4, first=1):
            f.write(json.dumps(r) + "\n")
    return d


def test_evaluate_reads_a_run_and_reports_both_controls(run_with_reviews, catalogue):
    res = evaluate(run_with_reviews, catalogue, TODAY)
    assert res["result"] == "FAIL" and res["run_id"] == "RUN-T" and res["decisions_read"] == 5
    assert [c["control_id"] for c in res["checks"]] == ["RV-02", "RV-03"]
    assert res["catalogue_version"] == catalogue["catalogue_version"]


def test_cli_writes_a_result_file_and_returns_one(run_with_reviews, tmp_path, root):
    out = tmp_path / "review_controls_result.json"
    code = main([str(run_with_reviews), "--controls", str(root / "controls.yaml"),
                 "--today", "2026-12-15", "-o", str(out)])
    assert code == 1
    assert json.loads(out.read_text(encoding="utf-8"))["result"] == "FAIL"


def test_cli_returns_zero_on_a_clean_run(tmp_path, root):
    d = tmp_path / "RUN-OK"
    d.mkdir()
    (d / "alerts.json").write_text(json.dumps({"alerts": []}), encoding="utf-8")
    assert main([str(d), "--controls", str(root / "controls.yaml")]) == 0


def test_cli_returns_two_on_a_bad_catalogue(tmp_path, run_with_reviews):
    bad = tmp_path / "bad.yaml"
    bad.write_text("controls: [", encoding="utf-8")
    assert main([str(run_with_reviews), "--controls", str(bad)]) == 2
