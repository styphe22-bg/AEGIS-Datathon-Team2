"""Calculations behind the screens: method labels, execution log, review time, settings, history filters."""
import datetime as dt
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from aegis import insights as ins  # noqa: E402


def test_method_labels_and_unknown_method():
    assert ins.method_label("M4_PEER") == "Comparaison aux autres pays"
    assert ins.method_label("M4_PEER", french=False) == "Comparison with peer countries"
    assert ins.method_label("ML02_LOF") == "ML02_LOF"  # a method added later is shown as it is
    assert ins.method_label(None) == "-"


def test_execution_log_is_empty_when_everything_went_well():
    ok = [{"step": "load", "status": "success", "warnings": [], "failures": []}]
    assert ins.log_issues(ok) == []
    bad = ok + [{"step": "quality", "status": "success", "warnings": ["w"], "failures": ["f1", "f2"]},
                {"step": "detect", "status": "failed", "warnings": [], "failures": []}]
    issues = ins.log_issues(bad)
    assert [(i["step"], i["kind"]) for i in issues] == [("quality", "failure"), ("quality", "failure"), ("quality", "warning"), ("detect", "failure")]


def test_review_time_statistics_ignore_unusable_durations():
    reviews = [{"alert_id": "A", "reviewer_id": "x", "status": "Expected movement", "review_seconds": "30"},
               {"alert_id": "B", "reviewer_id": "y", "status": "Deferred", "review_seconds": 90},
               {"alert_id": "C", "reviewer_id": "x", "status": "Deferred"},
               {"alert_id": "D", "reviewer_id": "x", "status": "Deferred", "review_seconds": "abc"},
               {"alert_id": "E", "reviewer_id": "x", "status": "Deferred", "review_seconds": -5}]
    times = ins.review_times(reviews, [{"alert_id": "A", "anomaly_id": "AN03"}])
    assert list(times.alert_id) == ["A", "B"] and times.anomaly_id.tolist() == ["AN03", ""]
    s = ins.time_summary(times, target_seconds=60)
    assert (s["count"], s["median"], s["mean"], s["min"], s["max"], s["within_target_pct"]) == (2, 60.0, 60.0, 30.0, 90.0, 50.0)
    assert ins.time_summary(ins.review_times([]), 60)["count"] == 0


def test_settings_rows_and_differences():
    profile = {"expected_rows": 600, "thresholds": {"unusual_change": {"threshold": 3.5}, "value_limits": {"credit": [0, None]}}}
    rows = ins.settings_rows(profile)
    assert {r["path"] for r in rows} == {"expected_rows", "thresholds.unusual_change.threshold", "thresholds.value_limits.credit"}
    assert all(isinstance(r["value"], str) for r in rows)
    used = dict(profile, controls_version="x", countries=["FR"], series=["S"])  # the run copy holds extra keys: not differences
    assert ins.settings_diff(used, profile) == []
    changed = {"expected_rows": 600, "thresholds": {"unusual_change": {"threshold": 4.0}, "value_limits": {"credit": [0, None]}}}
    assert ins.settings_diff(changed, profile) == [{"path": "thresholds.unusual_change.threshold", "used": 4.0, "current": 3.5}]
    assert ins.settings_diff({}, {"a": 1}) == [{"path": "a", "used": "(absent)", "current": 1}]


def test_set_path_writes_back_into_nested_dicts():
    profile = {"expected_rows": 600, "thresholds": {"unusual_change": {"threshold": 3.5}, "peer": {"min_group": 5}}}
    ins.set_path(profile, "thresholds.unusual_change.threshold", 4.0)
    ins.set_path(profile, "expected_rows", 650)
    assert profile == {"expected_rows": 650, "thresholds": {"unusual_change": {"threshold": 4.0}, "peer": {"min_group": 5}}}
    # round-trips with flatten(): writing back every flattened path reproduces the same dict
    original = {"a": {"b": 1, "c": {"d": 2}}, "e": 3}
    copy = {"a": {"b": 0, "c": {"d": 0}}, "e": 0}
    for path, value in ins.flatten(original).items():
        ins.set_path(copy, path, value)
    assert copy == original


def test_history_filters():
    df = pd.DataFrame([
        {"run": "RUN-20261201-100000", "started": "2026-12-01T10:00:00+00:00", "by": "ana", "status": "awaiting review", "dataset": "test.csv", "alerts": 5, "reviewed": 0, "evidence %": 100},
        {"run": "RUN-20261210-090000", "started": "2026-12-10T09:00:00+00:00", "by": "leo", "status": "stopped at load", "dataset": "reference.csv", "alerts": 0, "reviewed": 0, "evidence %": 50}])
    assert len(ins.filter_history(df)) == 2
    assert ins.filter_history(df, statuses=["stopped at load"]).run.tolist() == ["RUN-20261210-090000"]
    assert ins.filter_history(df, datasets=["test.csv"], authors=["ana"]).run.tolist() == ["RUN-20261201-100000"]
    assert ins.filter_history(df, since=dt.date(2026, 12, 5)).run.tolist() == ["RUN-20261210-090000"]
    assert ins.filter_history(df, until=dt.date(2026, 12, 5)).run.tolist() == ["RUN-20261201-100000"]
    assert ins.filter_history(df, text="1210").run.tolist() == ["RUN-20261210-090000"]
    assert ins.filter_history(df, statuses=["nothing"]).empty


def test_evidence_gap_rows_and_click_count():
    rows = ins.gap_rows([{"rank": 1, "component": "RUN", "acceptance_blocker": True, "missing_items": ["a", "b"], "missing_count": 2, "explanation": "x"}])
    assert rows == [{"rank": 1, "component": "RUN", "blocker": True, "missing": 2, "items": "a, b", "explanation": "x"}]
    assert ins.clicks(("q", "q", "queue", 0, "t", "t", 0)) == 1      # first tab: one menu click
    assert ins.clicks(("q", "q", "evidence", 2, "t", "t", 0)) == 2   # another tab: one more click
    assert ins.clicks(("q", "q", "evidence", 0, "t", "t", 1)) == 2   # an action button
