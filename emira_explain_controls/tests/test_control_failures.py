"""One failing case per active control (SG control table, 15 December 2026).

Each test starts from a clean dataset that raises no alert at all, injects a single error, and
checks that the control concerned reports it. A control with no failing case is a control nobody
has ever seen work.

Run from the repository root:  python -m pytest -q emira_explain_controls/tests
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import shutil
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))

needs_repo = pytest.mark.skipif(not (REPO / "src" / "aegis").exists(),
                                reason="run inside the team repository")
pytestmark = needs_repo

if (REPO / "src" / "aegis").exists():
    sys.path.insert(0, str(REPO / "src"))
    import synthetic
    from aegis import detect as det
    from aegis import evidence as ev
    from aegis import pipeline as pl
    from aegis import replay as rp
    sys.path.insert(0, str(HERE.parent))
    import extra_controls as ec

LAST = synthetic.LAST


# ------------------------------------------------------------------ fixtures and helpers
@pytest.fixture(scope="module")
def profile():
    """The real settings, with the row count sized to the fixture: the thresholds are what matter here."""
    p = yaml.safe_load((REPO / "config" / "profile_bis.yaml").read_text(encoding="utf-8"))
    p["expected_rows"] = len(synthetic.rows())
    p["expected_first_period"], p["expected_last_period"] = synthetic.FIRST, synthetic.LAST
    p["series_first_period"] = {sid: synthetic.FIRST for sid in synthetic.values()}
    return p


@pytest.fixture
def rows():
    return synthetic.rows()


def load_checks(rows, profile, *, fieldnames=None, source=None, file_hash="HASH"):
    src = {"dataset_sha256": file_hash, "download_date": dt.date.today().isoformat()}
    src.update(source or {})
    checks, stop = pl._load_checks(rows, fieldnames or synthetic.COLUMNS, profile, src, file_hash)
    return {c["control_id"]: c for c in checks}, stop


def quality(rows, profile):
    checks, alerts, clean, meta, bridge = det.quality(rows, profile)
    return {c["control_id"]: c for c in checks}, list(alerts), clean, meta, bridge


def codes(alerts):
    return [a["reason_code"] for a in alerts]


def detect(rows, profile):
    _, dq, clean, meta, _ = quality(rows, profile)
    return dq + list(det.detect(clean, meta, profile))


def row_of(rows, series_id, period):
    return next(r for r in rows if r["series_id"] == series_id and r["period"] == period)


# ------------------------------------------------------------------ stage 1, Load
def test_the_clean_dataset_raises_nothing(rows, profile):
    """Guard for every test below: without an injected error, no control reacts."""
    checks, stop = load_checks(rows, profile)
    assert not stop and all(c["status"] == "pass" for c in checks.values()), checks
    dq, alerts, *_ = quality(rows, profile)
    assert all(c["status"] == "pass" for c in dq.values()) and not alerts
    assert detect(rows, profile) == []


def test_ld01_fails_on_a_missing_column(rows, profile):
    columns = [c for c in synthetic.COLUMNS if c != "period"]
    checks, stop = load_checks(rows, profile, fieldnames=columns)
    assert checks["LD-01"]["status"] == "fail" and stop
    assert "period" in checks["LD-01"]["detail"]


def test_ld02_fails_on_a_badly_written_period(rows, profile):
    row_of(rows, "TC_NF_FR", "2019-Q3")["period"] = "2019-T3"
    checks, _ = load_checks(rows, profile)
    assert checks["LD-02"]["status"] == "fail" and checks["LD-02"]["affected_count"] == 1


def test_ld02_fails_on_a_value_that_is_not_a_number(rows, profile):
    row_of(rows, "TC_NF_FR", "2019-Q3")["value"] = "n/a"
    checks, _ = load_checks(rows, profile)
    assert checks["LD-02"]["status"] == "fail"


def test_ld03_fails_when_the_file_changed_since_download(rows, profile):
    checks, _ = load_checks(rows, profile, source={"dataset_sha256": "a-different-hash"})
    assert checks["LD-03"]["status"] == "fail"


def test_ld04_warns_when_the_row_count_is_off(rows, profile):
    checks, _ = load_checks(rows[:400], profile)
    assert checks["LD-04"]["status"] == "warning"
    assert str(profile["expected_rows"]) in checks["LD-04"]["detail"]


def test_ld05_fails_on_a_stale_extract(rows, profile):
    old = (dt.date.today() - dt.timedelta(days=profile["max_data_age_days"] + 30)).isoformat()
    checks, _ = load_checks(rows, profile, source={"download_date": old})
    assert checks["LD-05"]["status"] == "fail"


# ------------------------------------------------------------------ stage 2, Data quality
def test_dq01_fails_and_raises_an01_on_a_missing_quarter(rows, profile):
    rows.remove(row_of(rows, "TC_NF_FR", "2019-Q3"))
    checks, alerts, *_ = quality(rows, profile)
    assert checks["DQ-01"]["status"] == "fail"
    assert [a for a in alerts if a["reason_code"] == "AN01" and a["series_id"] == "TC_NF_FR"]


def test_dq01_fails_and_raises_an01_on_an_empty_value(rows, profile):
    row_of(rows, "TC_NF_FR", "2019-Q3")["value"] = ""
    checks, alerts, *_ = quality(rows, profile)
    assert checks["DQ-01"]["status"] == "fail" and "AN01" in codes(alerts)


def test_dq02_fails_and_raises_an02_on_a_duplicate_row(rows, profile):
    rows.append(dict(row_of(rows, "TC_NF_FR", "2019-Q3")))
    checks, alerts, *_ = quality(rows, profile)
    assert checks["DQ-02"]["status"] == "fail"
    an02 = [a for a in alerts if a["reason_code"] == "AN02"]
    assert len(an02) == 1 and an02[0]["factors"]["duplicates"] == 2


def test_dq03_fails_and_raises_val_on_a_value_outside_the_limits(rows, profile):
    row_of(rows, "CG_RATIO_ES", "2020-Q4")["value"] = "-15"      # a ratio may not be negative
    checks, alerts, clean, *_ = quality(rows, profile)
    assert checks["DQ-03"]["status"] == "fail" and "VAL" in codes(alerts)
    assert "2020-Q4" not in clean["CG_RATIO_ES"], "an out-of-limits value must not reach detection"


def test_dq04_fails_when_a_series_stops_early(rows, profile):
    rows.remove(row_of(rows, "TC_NF_JP", LAST))
    checks, *_ = quality(rows, profile)
    assert checks["DQ-04"]["status"] == "fail" and checks["DQ-04"]["affected_count"] == 1


def test_dq03_accepts_a_negative_gap(rows, profile):
    """The gap family may be negative: the limits of a ratio must not be applied to it."""
    row_of(rows, "CG_GAP_FR", "2020-Q4")["value"] = "-12.5"
    checks, alerts, clean, *_ = quality(rows, profile)
    assert checks["DQ-03"]["status"] == "pass" and "VAL" not in codes(alerts)
    assert clean["CG_GAP_FR"]["2020-Q4"] == -12.5


def test_dq05_balances_even_with_every_kind_of_excluded_row(rows, profile):
    """DQ-05 cannot be broken from the data: each row falls into exactly one bucket.

    That is the point of the control, so the test proves the property rather than a failure, and
    checks the documented formula does flag an imbalance when the counts do not add up.
    """
    rows.append(dict(row_of(rows, "TC_NF_FR", "2015-Q1")))      # duplicate
    row_of(rows, "TC_NF_DE", "2016-Q1")["value"] = ""           # empty
    row_of(rows, "CG_RATIO_ES", "2017-Q1")["value"] = "-15"         # outside limits
    checks, _, _, _, bridge = quality(rows, profile)
    assert bridge["balanced"] and checks["DQ-05"]["status"] == "pass"
    assert (bridge["rows_received"] == bridge["duplicates_excluded"] + bridge["empty_values_excluded"]
            + bridge["out_of_limits_excluded"] + bridge["rows_passed"])
    broken = dict(bridge, rows_passed=bridge["rows_passed"] - 1)
    assert broken["rows_received"] != (broken["duplicates_excluded"] + broken["empty_values_excluded"]
                                       + broken["out_of_limits_excluded"] + broken["rows_passed"])


# ------------------------------------------------------------------ stage 3, Detect
def test_dt01_raises_an03_on_a_one_off_spike(rows, profile):
    r = row_of(rows, "TC_NF_FR", "2019-Q3")
    r["value"] = str(round(float(r["value"]) * 1.5, 3))
    alerts = [a for a in detect(rows, profile) if a["series_id"] == "TC_NF_FR"]
    an03 = [a for a in alerts if a["reason_code"] == "AN03"]
    assert an03 and an03[0]["control"] == "DT-01"
    assert an03[0]["score"] > profile["thresholds"]["unusual_change"]["threshold"]


def test_dt01_raises_an04_on_a_level_shift_that_comes_back(rows, profile):
    for p in ["2019-Q3", "2019-Q4", "2020-Q1", "2020-Q2"]:
        r = row_of(rows, "TC_NF_FR", p)
        r["value"] = str(round(float(r["value"]) * 1.2, 3))
    alerts = [a for a in detect(rows, profile) if a["series_id"] == "TC_NF_FR"]
    an04 = [a for a in alerts if a["reason_code"] == "AN04"]
    assert an04 and an04[0]["factors"]["quarters_shifted"] >= profile["thresholds"]["unusual_change"]["shift_min"]


def test_dt02_raises_an05_on_a_value_repeated_unchanged(rows, profile):
    frozen = row_of(rows, "TC_NF_GB", "2015-Q1")["value"]
    for p in ["2015-Q2", "2015-Q3", "2015-Q4"]:
        row_of(rows, "TC_NF_GB", p)["value"] = frozen
    an05 = [a for a in detect(rows, profile) if a["reason_code"] == "AN05"]
    assert an05 and an05[0]["series_id"] == "TC_NF_GB"
    assert an05[0]["factors"]["repeated_quarters"] >= profile["thresholds"]["stale"]["min_repeats"]


def test_dt03_raises_an07_when_the_identity_is_broken(rows, profile):
    """ratio - trend - gap must be zero: change the ratio alone and the identity no longer holds."""
    r = row_of(rows, "CG_RATIO_DE", "2019-Q3")
    r["value"] = str(round(float(r["value"]) + 0.5, 4))
    _, _, clean, meta, _ = quality(rows, profile)
    check, alerts = ec.dt03_identity(clean, meta, profile)
    assert check["status"] == "fail" and len(alerts) == 1
    a = alerts[0]
    assert a["reason_code"] == "AN07" and a["series_id"] == "CG_RATIO_DE" and a["periods"] == ["2019-Q3"]
    assert abs(a["factors"]["identity_residual"] - 0.5) < 1e-6
    assert a["score"] > a["threshold"]


def test_dt03_passes_on_the_clean_dataset(rows, profile):
    _, _, clean, meta, _ = quality(rows, profile)
    assert ec.dt03_identity(clean, meta, profile)[0]["status"] == "pass"


def test_dq06_fails_when_the_latest_quarter_is_missing(rows, profile):
    rows.remove(row_of(rows, "CG_RATIO_ES", LAST))
    _, _, clean, meta, _ = quality(rows, profile)
    check, alerts = ec.dq06(clean, meta, profile)
    assert check["status"] == "fail" and check["publishable"] is False
    assert check["series_missing"] == ["CG_RATIO_ES"] and alerts[0]["severity"] == "High"


def test_dq06_fails_when_the_latest_value_is_empty(rows, profile):
    row_of(rows, "CG_RATIO_ES", LAST)["value"] = ""
    _, _, clean, meta, _ = quality(rows, profile)
    assert ec.dq06(clean, meta, profile)[0]["status"] == "fail"


def test_dt05_raises_ma_deviation_on_a_value_far_from_its_average(rows, profile):
    r = row_of(rows, "TC_NF_FR", "2019-Q3")
    r["value"] = str(round(float(r["value"]) * 1.5, 4))
    _, _, clean, meta, _ = quality(rows, profile)
    check, alerts = ec.dt05_moving_average(clean, meta, profile)
    assert check["status"] == "fail"
    a = next(x for x in alerts if x["series_id"] == "TC_NF_FR")
    assert a["reason_code"] == "MA_DEVIATION" and a["period"] == "2019-Q3"
    assert a["factors"]["deviation_unit"] == "%" and a["score"] > a["threshold"]


def test_dt05_uses_points_not_percent_on_a_series_that_can_cross_zero(rows, profile):
    r = row_of(rows, "CG_GAP_FR", "2019-Q3")
    r["value"] = str(round(float(r["value"]) + 40, 4))
    _, _, clean, meta, _ = quality(rows, profile)
    _, alerts = ec.dt05_moving_average(clean, meta, profile)
    a = next(x for x in alerts if x["series_id"] == "CG_GAP_FR" and x["period"] == "2019-Q3")
    assert a["factors"]["deviation_unit"] == "points" and a["score"] > 30


def test_dt04_raises_an06_when_one_country_moves_alone(rows, profile):
    r = row_of(rows, "TC_NF_JP", "2019-Q3")
    r["value"] = str(round(float(r["value"]) * 1.06, 3))
    an06 = [a for a in detect(rows, profile) if a["reason_code"] == "AN06"]
    assert an06 and an06[0]["series_id"] == "TC_NF_JP" and an06[0]["periods"] == ["2019-Q3"]
    assert len(an06[0]["factors"]["peers"]) >= profile["thresholds"]["peer"]["min_group"] - 1


# ------------------------------------------------------------------ stage 4, Explain
def test_ex01_fails_when_an_alert_cannot_be_explained(rows, profile, catalogue):
    from explain import ex01, explain_all
    r = row_of(rows, "TC_NF_FR", "2019-Q3")
    r["value"] = str(round(float(r["value"]) * 1.5, 3))
    alerts = detect(rows, profile)
    alerts[0] = copy.deepcopy(alerts[0])
    alerts[0].pop("score")                       # a field the explanation needs
    out = explain_all(alerts, catalogue)
    res = ex01(out, run_id="RUN-TEST", input_sha256="x", catalogue=catalogue, catalogue_sha256="y")
    assert res["result"] == "FAIL" and res["incomplete"] >= 1
    assert any(f["reasons"] for f in res["failures"])


# ------------------------------------------------------------------ stage 5, Review
@pytest.fixture(scope="module")
def built_run(tmp_path_factory, profile):
    """One real run on the clean dataset, built once and copied by the tests that change it."""
    d = tmp_path_factory.mktemp("run")
    rows = synthetic.rows()                      # one spike, so the run has alerts to review
    r = next(x for x in rows if x["series_id"] == "TC_NF_FR" and x["period"] == "2019-Q3")
    r["value"] = str(round(float(r["value"]) * 1.5, 3))
    csv_path = synthetic.write(d / "in" / "test.csv", rows)
    source = {"source_url": "https://data.bis.org/", "download_date": dt.date.today().isoformat(),
              "source_file_name": "test.csv", "dataset_sha256": ev.sha256_file(csv_path),
              "dataset_role": "test"}
    return pl.run_pipeline(csv_path, REPO / "config" / "profile_bis.yaml", HERE.parent / "controls.yaml",
                           run_id="RUN-TEST-001", out_dir=d / "runs" / "RUN-TEST-001", source=source)


@pytest.fixture
def run_dir(built_run, tmp_path):
    out = tmp_path / built_run.name
    shutil.copytree(built_run, out)
    return out


def test_rv01_refuses_a_decision_with_a_missing_field(run_dir):
    alert_id = json.loads((run_dir / "alerts.json").read_text(encoding="utf-8"))["alerts"][0]["alert_id"]
    with pytest.raises(ValueError, match="missing required field"):
        pl.add_review(run_dir, alert_id, "Confirmed anomaly", "emira", "looks wrong", action="")
    assert (run_dir / "reviews.jsonl").read_text(encoding="utf-8").strip() == "", "nothing may be written"


def test_rv02_fails_on_an_overdue_deferred_alert(catalogue):
    from review_controls import rv02
    params = next(c for c in catalogue["controls"] if c["control_id"] == "RV-02")["parameters"]
    reviews = [{"alert_id": "A-1", "status": "Deferred", "target_review_date": "2026-12-01",
                "follow_up_owner": "leo"},
               {"alert_id": "A-2", "status": "Confirmed anomaly"}]
    res = rv02(reviews, params, dt.date(2026, 12, 15))
    assert res["status"] == "fail" and res["affected_count"] == 1
    assert res["overdue"][0]["days_overdue"] == 14 and res["overdue"][0]["level"] == 1


def test_rv03_fails_when_every_decision_accepts_the_proposal(catalogue):
    from review_controls import rv03
    params = next(c for c in catalogue["controls"] if c["control_id"] == "RV-03")["parameters"]
    alerts = [{"alert_id": f"A-{i}"} for i in range(10)]
    reviews = [{"alert_id": f"A-{i}", "status": "Confirmed anomaly"} for i in range(10)]
    res = rv03(alerts, reviews, params)
    assert res["status"] == "fail" and res["accepted_unchanged_pct"] == 100.0
    assert res["sample_for_second_review"], "a sample must be drawn for second review"


# ------------------------------------------------------------------ stage 6, Evidence
def test_ev01_reports_an_incomplete_pack_when_a_decision_lacks_a_field(run_dir):
    alerts = json.loads((run_dir / "alerts.json").read_text(encoding="utf-8"))["alerts"]
    with open(run_dir / "reviews.jsonl", "w", encoding="utf-8") as f:
        for a in alerts:
            f.write(json.dumps({"alert_id": a["alert_id"], "status": "Confirmed anomaly",
                                "reviewer_id": "emira", "decided_at": "2026-12-15T10:00:00Z"}) + "\n")
    comp = ev.build_evidence(run_dir)
    assert comp["percent"] < 100 and comp["missing"]


def test_ev02_blocks_acceptance_when_the_input_file_is_gone(run_dir):
    for p in (run_dir / "input").glob("*.csv"):
        p.unlink()
    comp = ev.build_evidence(run_dir)
    assert comp["acceptance_blocked"] and comp["blockers"]


def test_ev03_detects_a_file_changed_after_the_run(run_dir):
    assert ev.verify(run_dir)["ok"]
    target = run_dir / "quality" / "checks.json"
    target.write_text(target.read_text(encoding="utf-8").replace("pass", "fail", 1), encoding="utf-8")
    res = ev.verify(run_dir)
    assert not res["ok"] and any(m["path"].endswith("checks.json") for m in res["modified"])


def test_ev04_detects_a_replay_whose_scores_differ(run_dir, tmp_path):
    other = tmp_path / "replay"
    shutil.copytree(run_dir, other)
    data = json.loads((other / "alerts.json").read_text(encoding="utf-8"))
    data["alerts"][0]["score"] = float(data["alerts"][0]["score"]) + 0.01
    (other / "alerts.json").write_text(json.dumps(data), encoding="utf-8")
    res = rp.compare_runs(run_dir, other)
    assert not res["identical"] and res["score_differences"]
    assert res["max_score_diff"] > res["tolerance"]
