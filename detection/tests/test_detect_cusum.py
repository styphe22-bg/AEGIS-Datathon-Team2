"""Tests for the AN04 persistent-shift detector (SYNTHETIC data only; no BIS data, no error register)."""
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data"))
import detect  # noqa: E402
import detect_cusum  # noqa: E402
import make_synthetic  # noqa: E402
import make_synthetic_shift  # noqa: E402

CFG = detect.load_config(str(ROOT / "config" / "detection_config.json"))


def an04(alerts):
    return [a for a in alerts if a["anomaly_type"] == "AN04"]


def periods(n, start=2005):
    return [f"{start + i // 4}-Q{i % 4 + 1}" for i in range(n)]


def credit_df(seed=0, n=44, sid="S0", measure="credit"):
    """Log random walk with drift (like a credit level)."""
    rng = np.random.default_rng(seed)
    v, vals = 2400.0, []
    for _ in range(n):
        v *= 1.010 + rng.normal(0, 0.004)
        vals.append(v)
    return pd.DataFrame({"series_id": sid, "country": "FR", "measure": measure, "period": periods(n), "value": vals})


def ratio_df(seed=0, n=44, sid="R0"):
    """Trend plus noise (like a credit-to-GDP ratio)."""
    rng = np.random.default_rng(seed)
    vals = 130 + 0.12 * np.arange(n) + rng.normal(0, 0.35, n)
    return pd.DataFrame({"series_id": sid, "country": "FR", "measure": "ratio", "period": periods(n), "value": vals})


def shifted(df, start, length, factor):
    out = df.copy()
    out.loc[start:start + length - 1, "value"] = out.loc[start:start + length - 1, "value"] * factor
    return out


def run(df, config=None):
    return detect_cusum.run_detection_all_report(df, "R", config)


# ---------------------------------------------------------------- the 4 quarter shift (brief case)
def test_four_quarter_shift_up_is_detected_with_dates_and_size():
    df = shifted(credit_df(seed=3), 25, 4, 1.20)
    alerts = an04(run(df)["alerts"])
    assert len(alerts) == 1
    a = alerts[0]
    f = a["factors"]
    assert a["period"] == df["period"][25] == f["shift_start"]
    assert f["last_shifted_period"] == df["period"][28] and f["shift_end"] == df["period"][28]
    assert f["duration_quarters"] == 4 and a["severity"] == "High"
    assert f["direction"] == "up" and f["ongoing"] is False and f["ended_reason"] == "returned"
    assert abs(f["shift_pct"] - 20.0) < 2.0 and f["shift_abs"] is None
    assert f["before_period"] == df["period"][24] and f["before_value"] == round(df["value"][24], 8)
    assert [x["period"] for x in f["after_values"]] == list(df["period"][25:29])
    assert a["control_id"] == "DT-01" and a["reason_code"] == "PERSISTENT_SHIFT"
    assert a["score"] > a["threshold"] and a["review_status"] == "New" and a["evidence_links"] == []


def test_four_quarter_shift_down_on_a_ratio_series_uses_points():
    df = shifted(ratio_df(seed=5), 22, 4, 0.75)
    alerts = an04(run(df)["alerts"])
    assert len(alerts) == 1
    f = alerts[0]["factors"]
    assert f["direction"] == "down" and f["duration_quarters"] == 4 and f["transform"] == "diff"
    assert f["shift_pct"] is None and -35 < f["shift_abs"] < -25  # about -25 % of ~135
    assert alerts[0]["period"] == df["period"][22]


def test_shift_is_also_seen_by_an03_and_linked():
    df = shifted(credit_df(seed=3), 25, 4, 1.20)
    rep = run(df)
    a = an04(rep["alerts"])[0]
    an03_ids = {x["alert_id"] for x in rep["alerts"] if x["anomaly_type"] == "AN03" and x["period"] in
                (df["period"][25], df["period"][29])}
    assert an03_ids and set(a["factors"]["linked_an03_alert_ids"]) == an03_ids
    assert a["factors"]["also_flagged_by_an03"] is True


# ---------------------------------------------------------------- what must NOT be AN04
def test_single_quarter_spike_is_an03_only():
    df = shifted(credit_df(seed=3), 25, 1, 1.20)
    rep = run(df)
    assert an04(rep["alerts"]) == []
    assert any(a["anomaly_type"] == "AN03" and a["period"] == df["period"][25] for a in rep["alerts"])


def test_clean_series_without_anomaly_gives_no_an04_most_of_the_time():
    fp = [bool(an04(run(credit_df(seed=s))["alerts"])) for s in range(100, 200)]
    fp += [bool(an04(run(ratio_df(seed=s))["alerts"])) for s in range(100, 200)]
    assert sum(fp) / len(fp) < 0.05


def test_demo_data_of_v1_gives_no_an04_and_same_rule_alerts_as_v1():
    df = make_synthetic.build()
    ext = run(df, CFG)
    base = detect.run_detection_report(df, "R", CFG)
    assert an04(ext["alerts"]) == [] and ext["alert_counts"]["AN04"] == 0
    key = lambda r: sorted(a["alert_id"] for a in r["alerts"])
    assert key(ext) == key(base)
    assert [{k: v for k, v in a.items() if k != "rank"} for a in ext["alerts"]] == \
           [{k: v for k, v in a.items() if k != "rank"} for a in base["alerts"]]


# ---------------------------------------------------------------- duration, severity, end of data
def test_two_quarter_shift_is_medium_and_three_is_medium_four_is_high():
    sev = {}
    for length in (2, 3, 4):
        alerts = an04(run(shifted(credit_df(seed=3), 25, length, 1.20))["alerts"])
        assert len(alerts) == 1 and alerts[0]["factors"]["duration_quarters"] == length
        sev[length] = alerts[0]["severity"]
    assert sev == {2: "Medium", 3: "Medium", 4: "High"}


def test_min_duration_config_removes_short_shifts():
    df = shifted(credit_df(seed=3), 25, 2, 1.20)
    assert an04(run(df, {"cusum": {"min_duration": 3}})["alerts"]) == []


def test_permanent_step_is_reported_as_ongoing():
    df = credit_df(seed=3)
    df.loc[25:, "value"] = df.loc[25:, "value"] * 1.20
    alerts = an04(run(df)["alerts"])
    assert len(alerts) >= 1
    a = alerts[0]
    assert a["period"] == df["period"][25] and a["factors"]["ongoing"] is True and a["severity"] == "High"
    assert a["factors"]["ended_reason"] in ("max_duration", "end_of_data") and a["factors"]["shift_end"] is None


def test_shift_running_to_the_last_quarter_is_ongoing_end_of_data():
    df = credit_df(seed=3, n=40)
    df.loc[36:, "value"] = df.loc[36:, "value"] * 1.20
    alerts = an04(run(df)["alerts"])
    assert len(alerts) == 1 and alerts[0]["factors"]["ended_reason"] == "end_of_data"
    assert alerts[0]["factors"]["duration_quarters"] == 4


# ---------------------------------------------------------------- data handling
def test_missing_quarter_cuts_runs_and_does_not_crash():
    df = shifted(credit_df(seed=3), 25, 4, 1.20)
    df = df.drop(index=10).reset_index(drop=True)  # a quarter missing before the shift
    rep = run(df)
    assert len(an04(rep["alerts"])) == 1
    runs = [c for c in rep["cusum"]["coverage"] if c["series_id"] == "S0"]
    assert len(runs) == 2 and sum(c["changes"] for c in runs) < 43


def test_short_series_is_not_evaluated_and_reported_in_coverage():
    df = credit_df(seed=3, n=10)
    rep = run(df)
    assert an04(rep["alerts"]) == []
    assert rep["cusum"]["coverage"][0]["evaluable"] is False


def test_zero_dispersion_series_is_not_evaluated():
    df = pd.DataFrame({"series_id": "FLAT", "country": "FR", "measure": "ratio", "period": periods(40),
                       "value": [100.0] * 30 + [150.0] * 10})
    rep = run(df)
    assert an04(rep["alerts"]) == []
    assert rep["cusum"]["coverage"][0]["zero_dispersion_quarters"] > 0


def test_series_are_independent():
    a = shifted(credit_df(seed=3, sid="A"), 25, 4, 1.20)
    b = credit_df(seed=4, sid="B")
    alerts = an04(run(pd.concat([a, b], ignore_index=True))["alerts"])
    assert [x["series_id"] for x in alerts] == ["A"]


# ---------------------------------------------------------------- contract, reproducibility
def test_reproducible_json_valid_unique_ids_and_source_not_modified():
    df = pd.concat([shifted(credit_df(seed=3, sid="A"), 25, 4, 1.20), shifted(ratio_df(seed=5, sid="B"), 22, 4, 0.75)],
                   ignore_index=True)
    before = df.copy(deep=True)
    r1 = run(df)["alerts"]
    r2 = run(df.copy())["alerts"]
    assert r1 == r2 and json.dumps(r1, allow_nan=False)
    assert len({a["alert_id"] for a in r1}) == len(r1)
    pd.testing.assert_frame_equal(df, before)
    assert [a["rank"] for a in r1] == list(range(1, len(r1) + 1))
    assert all(a["alert_id"].startswith("R-") for a in r1)


def test_ranking_puts_an04_after_an03_within_a_severity():
    rep = run(make_synthetic_shift.build(), CFG)
    high = [a["anomaly_type"] for a in rep["alerts"] if a["severity"] == "High"]
    assert high == sorted(high, key=["AN01", "AN02", "AN03", "AN04"].index)


def test_synthetic_shift_file_finds_both_injected_shifts_and_not_the_single_spike():
    df = make_synthetic_shift.build()
    rep = run(df, CFG)
    found = {(a["series_id"], a["period"]): a for a in an04(rep["alerts"])}
    assert set(found) == {("CREDIT_FR", "2019-Q1"), ("RATIO_DE", "2021-Q2")}
    assert found[("CREDIT_FR", "2019-Q1")]["factors"]["direction"] == "up"
    assert found[("RATIO_DE", "2021-Q2")]["factors"]["direction"] == "down"
    assert all(a["factors"]["duration_quarters"] == 4 and a["severity"] == "High" for a in found.values())
    spike = [a for a in rep["alerts"] if a["series_id"] == "RATIO_FR" and a["period"] == "2020-Q3"]
    assert [a["anomaly_type"] for a in spike] == ["AN03"]


def test_committed_csv_matches_generator():
    committed = pd.read_csv(ROOT / "data" / "synthetic_shift_test.csv")
    pd.testing.assert_frame_equal(committed, make_synthetic_shift.build(), check_dtype=False)


def test_cusum_can_be_disabled_and_counts_stay_those_of_v1():
    rep = run(make_synthetic_shift.build(), {**CFG, "cusum": {"enabled": False}})
    assert "AN04" not in rep["alert_counts"] and an04(rep["alerts"]) == []


@pytest.mark.parametrize("bad", [{"k": -1}, {"h": 0}, {"min_history": 2}, {"min_duration": 0},
                                 {"end_frac": 1.5}, {"max_duration": 1}, {"window": 5}])
def test_invalid_cusum_config_is_rejected(bad):
    with pytest.raises(ValueError):
        run(credit_df(seed=1), {"cusum": bad})


def test_ml_stays_off_unless_enabled_and_works_when_enabled():
    df = make_synthetic_shift.build()
    assert all(a["anomaly_type"] != "ML01" for a in run(df, CFG)["alerts"])
    pytest.importorskip("sklearn")
    rep = run(df, {**CFG, "ml": {"enabled": True}})
    assert "ML01" in rep["alert_counts"] and len(an04(rep["alerts"])) == 2


def test_scan_changes_pure_function_on_a_known_sequence():
    rng = np.random.default_rng(0)
    c = list(rng.normal(0.01, 0.004, 40))
    c[20] += 0.18
    c[24] -= 0.18  # the level is shifted by +0.18 during changes 20..23 (4 quarters)
    events, _ = detect_cusum.scan_changes(c, detect_cusum.CUSUM_DEFAULTS)
    assert len(events) == 1 and events[0]["start"] == 20 and events[0]["duration"] == 4
    assert math.isclose(events[0]["level_deviation"], 0.18, abs_tol=0.02)


def test_cli_end_to_end(tmp_path):
    out, rep = tmp_path / "alerts.json", tmp_path / "report.json"
    rc = detect_cusum.main(["--input", str(ROOT / "data" / "synthetic_shift_test.csv"), "--output", str(out),
                            "--run-id", "RUN-T", "--config", str(ROOT / "config" / "detection_config.json"),
                            "--report", str(rep)])
    assert rc == 0
    alerts = json.loads(out.read_text(encoding="utf-8"))
    report = json.loads(rep.read_text(encoding="utf-8"))
    assert len(an04(alerts)) == 2 and report["alert_counts"]["AN04"] == 2
    assert report["input_file"]["sha256"] and report["output_file"]["sha256"] and "cusum" in report
