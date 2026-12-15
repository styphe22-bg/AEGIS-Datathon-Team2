"""Unit tests for detect.py (synthetic data only)."""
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
from make_synthetic import build  # noqa: E402

RUN = "RUN-TEST"


def quarters(n, start=2010):
    return [f"{start + i // 4}-Q{i % 4 + 1}" for i in range(n)]


def series(values, sid="S_FR", country="FR", measure=None, start=2010, periods=None):
    periods = periods or quarters(len(values), start)
    d = {"series_id": sid, "country": country, "period": periods, "value": values}
    if measure:
        d["measure"] = measure
    return pd.DataFrame(d)


def smooth(n, base=100.0, growth=0.01, seed=0, noise=0.003):
    rng = np.random.default_rng(seed)
    out, v = [], base
    for _ in range(n):
        v *= 1 + growth + rng.normal(0, noise)
        out.append(round(v, 4))
    return out


def by_type(alerts, t):
    return [a for a in alerts if a["anomaly_type"] == t]


# ----------------------------------------------------------------- AN01
def test_complete_series_no_missing():
    a = detect.run_detection(series(smooth(30)), RUN)
    assert by_type(a, "AN01") == []


def test_missing_middle_period():
    df = series(smooth(30)).drop(index=10)
    a01 = by_type(detect.run_detection(df, RUN), "AN01")
    assert [x["period"] for x in a01] == ["2012-Q3"]
    assert a01[0]["factors"]["kind"] == "absent_period"
    assert a01[0]["factors"]["position"] == "middle"
    assert a01[0]["observed_value"] is None and a01[0]["severity"] == "Medium"
    assert "2012-Q3" not in a01[0]["factors"]["observed_periods"]


def test_last_required_period_missing_is_high():
    df = series(smooth(30))  # 2010-Q1 .. 2017-Q2
    cfg = {"missing_periods": {"expected_start": "2010-Q1", "expected_end": "2017-Q3"}}
    a01 = by_type(detect.run_detection(df, RUN, cfg), "AN01")
    assert len(a01) == 1 and a01[0]["period"] == "2017-Q3"
    assert a01[0]["severity"] == "High" and a01[0]["factors"]["is_last_required_period"]


def test_last_period_not_detectable_without_configured_end():
    df = series(smooth(30)).iloc[:-1]
    assert by_type(detect.run_detection(df, RUN), "AN01") == []


def test_first_period_missing_when_start_defined():
    df = series(smooth(30)).iloc[1:]
    cfg = {"missing_periods": {"expected_start": "2010-Q1"}}
    a01 = by_type(detect.run_detection(df, RUN, cfg), "AN01")
    assert [(x["period"], x["factors"]["position"]) for x in a01] == [("2010-Q1", "start")]


def test_legitimate_later_start_not_flagged():
    df = pd.concat([series(smooth(30), "A_FR"), series(smooth(20), "B_FR", start=2012)])
    cfg = {"missing_periods": {"expected_start": "2010-Q1", "series_start": {"B_FR": "2012-Q1"}}}
    assert by_type(detect.run_detection(df, RUN, cfg), "AN01") == []


def test_present_period_with_missing_value_is_distinguished():
    df = series(smooth(30)).astype({"value": object})
    df.loc[5, "value"] = np.nan
    a01 = by_type(detect.run_detection(df, RUN), "AN01")
    assert len(a01) == 1 and a01[0]["factors"]["kind"] == "missing_value"
    assert a01[0]["period"] == "2011-Q2" and a01[0]["factors"]["missing_periods_in_series"] == []


# ----------------------------------------------------------------- AN02
def test_identical_duplicate():
    df = series(smooth(30))
    df = pd.concat([df, df.iloc[[7]]], ignore_index=True)
    a02 = by_type(detect.run_detection(df, RUN), "AN02")
    assert len(a02) == 1
    f = a02[0]["factors"]
    assert f["kind"] == "identical" and f["occurrences"] == 2 and f["row_refs"] == [7, 30]
    assert a02[0]["severity"] == "High" and a02[0]["score"] == 2.0


def test_contradictory_duplicate_excluded_from_statistics():
    df = series(smooth(30))
    dup = df.iloc[[20]].copy()
    dup["value"] = dup["value"] * 1.5
    df = pd.concat([df, dup], ignore_index=True)
    rep = detect.run_detection_report(df, RUN)
    a02 = by_type(rep["alerts"], "AN02")
    assert len(a02) == 1 and a02[0]["factors"]["kind"] == "contradictory"
    assert a02[0]["factors"]["distinct_values"] == 2 and a02[0]["observed_value"] is None
    assert sorted(a02[0]["factors"]["excluded_row_refs"]) == [20, 30]
    reasons = {(n["period"], n["reason"]) for n in rep["not_evaluable"]}
    assert ("2015-Q1", "excluded_contradictory_duplicate") in reasons
    assert ("2015-Q2", "previous_period_excluded_contradictory_duplicate") in reasons
    assert by_type(rep["alerts"], "AN03") == []  # the x1.5 value never reached the statistics


def test_triple_duplicate_single_alert():
    df = series(smooth(30))
    df = pd.concat([df, df.iloc[[3, 3]]], ignore_index=True)
    a02 = by_type(detect.run_detection(df, RUN), "AN02")
    assert len(a02) == 1 and a02[0]["factors"]["occurrences"] == 3


def test_no_duplicate_across_series_or_measures():
    df = pd.concat([series(smooth(30), "S", "FR"), series(smooth(30), "S", "DE"),
                    series(smooth(30), "S", "FR", measure="credit").assign(measure="ratio")
                    .pipe(lambda d: d)], ignore_index=True)
    df["measure"] = df["measure"].fillna("credit")
    a = detect.run_detection(df, RUN)
    assert by_type(a, "AN02") == []


# ----------------------------------------------------------------- AN03
def test_positive_spike():
    v = smooth(40)
    v[30] *= 1.20
    a03 = by_type(detect.run_detection(series(v), RUN), "AN03")
    assert len(a03) == 1
    a = a03[0]
    assert a["period"] == quarters(40)[30] and a["factors"]["direction"] == "spike"
    assert a["factors"]["signed_score"] > 6 and a["severity"] == "High"
    assert a["factors"]["reversal_next_period"]["period"] == quarters(40)[31]
    assert a["expected_range"][0] < a["expected_range"][1] < a["observed_value"]


def test_negative_drop():
    v = smooth(40)
    v[25] *= 0.85
    a03 = by_type(detect.run_detection(series(v), RUN), "AN03")
    assert len(a03) == 1 and a03[0]["factors"]["direction"] == "drop"
    assert a03[0]["factors"]["signed_score"] < -3.5 and a03[0]["score"] > 0


def test_normal_series_no_alert():
    # deterministic trend + moderate seasonal-like oscillation: no alert expected
    v = [round(100 * 1.01 ** t * (1 + 0.004 * math.sin(t * 1.3)), 4) for t in range(60)]
    assert detect.run_detection(series(v), RUN) == []


def test_false_positive_rate_on_random_noise_is_low():
    # Random noise produces some statistical alerts (documented limitation): rate must stay low
    total_alerts, total_eval = 0, 0
    for seed in range(20):
        rep = detect.run_detection_report(series(smooth(60, seed=seed)), RUN)
        total_alerts += len(by_type(rep["alerts"], "AN03"))
        total_eval += 59 - len(rep["not_evaluable"])
    assert total_alerts / total_eval < 0.05


def test_score_formula_matches_manual_computation():
    v = smooth(40)
    v[30] *= 1.2
    a = by_type(detect.run_detection(series(v), RUN), "AN03")[0]
    ch = [math.log(v[i] / v[i - 1]) for i in range(1, 40)]
    hist = np.array(ch[29 - 20:29])
    med = np.median(hist)
    mad = np.median(np.abs(hist - med))
    expected = (ch[29] - med) / (1.4826 * mad)
    assert a["factors"]["signed_score"] == pytest.approx(expected, abs=1e-3)
    assert a["factors"]["history_count"] == 20


def test_constant_series_mad_zero_not_evaluable():
    rep = detect.run_detection_report(series([100.0] * 30), RUN)
    assert by_type(rep["alerts"], "AN03") == []
    assert any(n["reason"] == "zero_dispersion_mad_0" for n in rep["not_evaluable"])


def test_mad_zero_with_floor_detects_break():
    v = [100.0] * 30
    v[25] = 130.0
    cfg = {"point_spikes": {"dispersion_floor": {"log": 0.01}}}
    a03 = by_type(detect.run_detection(series(v), RUN, cfg), "AN03")
    assert len(a03) == 1 and a03[0]["factors"]["floor_applied"] is True
    assert all(math.isfinite(x["score"]) for x in a03)


def test_insufficient_history():
    v = smooth(8)
    v[6] *= 1.5
    rep = detect.run_detection_report(series(v), RUN)
    assert by_type(rep["alerts"], "AN03") == []
    assert sum(n["reason"] == "insufficient_history" for n in rep["not_evaluable"]) == 7


def test_zero_and_negative_values_never_logged():
    v = smooth(30)
    v[12] = 0.0
    v[20] = -5.0
    rep = detect.run_detection_report(series(v), RUN)
    bad = {n["period"] for n in rep["not_evaluable"] if n["reason"] == "non_positive_value_for_log"}
    q = quarters(30)
    assert {q[12], q[13], q[20], q[21]} <= bad
    assert json.dumps(rep["alerts"], allow_nan=False)


def test_negative_values_allowed_with_diff_transform():
    rng = np.random.default_rng(1)
    v = list(np.round(-2 + rng.normal(0, 0.3, 40), 3))
    v[30] = v[29] - 5
    a03 = by_type(detect.run_detection(series(v, measure="ratio"), RUN), "AN03")
    top = a03[0]  # ranked first; random noise may add a Medium alert elsewhere
    assert top["period"] == quarters(40)[30] and top["factors"]["transform"] == "diff"
    assert top["factors"]["direction"] == "drop" and top["severity"] == "High"
    assert top["factors"]["reversal_next_period"]["period"] == quarters(40)[31]


def test_unsorted_input_same_result():
    v = smooth(40)
    v[30] *= 1.2
    df = series(v)
    a1 = detect.run_detection(df, RUN)
    a2 = detect.run_detection(df.sample(frac=1, random_state=7), RUN)
    strip = lambda al: [{k: x[k] for k in ("alert_id", "score", "rank", "period")} for x in al]
    assert strip(a1) == strip(a2)


def test_nan_and_inf_values():
    v = smooth(40)
    df = series(v).astype({"value": object})
    df.loc[15, "value"] = np.nan
    df.loc[25, "value"] = np.inf
    rep = detect.run_detection_report(df, RUN)
    assert json.dumps(rep["alerts"], allow_nan=False)
    reasons = [n for n in rep["not_evaluable"] if n["reason"] == "missing_or_non_finite_value"]
    assert {n["period"] for n in reasons} == {quarters(40)[15], quarters(40)[25]}
    assert rep["input_issues"]["non_finite_values"] == [25]


def test_invalid_period_reported_and_ignored():
    df = series(smooth(30))
    df.loc[3, "period"] = "2010-Q5"
    rep = detect.run_detection_report(df, RUN)
    assert rep["input_issues"]["invalid_periods"][0]["row_ref"] == 3
    assert [a["period"] for a in by_type(rep["alerts"], "AN01")] == ["2010-Q4"]


def test_period_formats_normalised():
    assert detect.parse_period("2024Q1") == "2024-Q1"
    assert detect.parse_period("2024-q3") == "2024-Q3"
    assert detect.parse_period(" 2024 Q4 ") == "2024-Q4"
    assert detect.parse_period("2024-Q0") is None and detect.parse_period("Q1-2024") is None


def test_no_change_across_non_consecutive_periods():
    v = smooth(40)
    df = series(v).drop(index=20)
    df.loc[21, "value"] = v[21] * 1.3  # big jump, but previous quarter is absent
    rep = detect.run_detection_report(df, RUN)
    q = quarters(40)
    assert (q[21], "previous_period_unavailable_non_consecutive") in {(n["period"], n["reason"]) for n in rep["not_evaluable"]}
    assert q[21] not in [a["period"] for a in by_type(rep["alerts"], "AN03")]


def test_no_future_leakage():
    v = smooth(40)
    v[30] *= 1.2
    base = by_type(detect.run_detection(series(v), RUN, {"point_spikes": {"merge_reversals": False}}), "AN03")
    v2 = list(v)
    v2[31:] = [x * 3 for x in v2[31:]]  # drastically alter the future
    alt = by_type(detect.run_detection(series(v2), RUN, {"point_spikes": {"merge_reversals": False}}), "AN03")
    p = quarters(40)[30]
    s1 = next(a for a in base if a["period"] == p)
    s2 = next(a for a in alt if a["period"] == p)
    assert s1["factors"]["signed_score"] == s2["factors"]["signed_score"]
    assert s1["factors"]["history_to"] < p


# ----------------------------------------------------------------- global
def test_reproducible_and_ids_unique():
    df = build()
    a1 = detect.run_detection(df, "RUN-X")
    a2 = detect.run_detection(df.copy(), "RUN-X")
    assert a1 == a2
    ids = [a["alert_id"] for a in a1]
    assert len(ids) == len(set(ids))


def test_ids_unique_when_series_share_id_across_measures():
    v = smooth(30)
    df = pd.concat([series(v, "S", "FR", measure="credit").drop(index=10),
                    series(v, "S", "FR", measure="ratio").drop(index=10)], ignore_index=True)
    a = detect.run_detection(df, RUN)
    assert len(a) == 2 and len({x["alert_id"] for x in a}) == 2


def test_source_dataframe_not_modified():
    df = build()
    before = df.copy(deep=True)
    detect.run_detection(df, RUN)
    pd.testing.assert_frame_equal(df, before)


def test_json_valid_and_contract(tmp_path):
    alerts = detect.run_detection(build(), RUN)
    out = tmp_path / "alerts.json"
    detect.save_alerts(alerts, str(out))
    loaded = json.loads(out.read_text(encoding="utf-8"))
    required = {"alert_id", "run_id", "anomaly_type", "control_id", "reason_code", "series_id", "country",
                "period", "observed_value", "method", "method_version", "score", "threshold", "severity",
                "rank", "expected_range", "factors", "evidence_links", "review_status"}
    assert loaded and all(required <= set(a) for a in loaded)
    assert all(a["review_status"] == "New" and a["evidence_links"] == [] for a in loaded)


def test_deterministic_ranking():
    alerts = detect.run_detection(build(), RUN)
    assert [a["rank"] for a in alerts] == list(range(1, len(alerts) + 1))
    sev = [detect.SEVERITY_ORDER[a["severity"]] for a in alerts]
    assert sev == sorted(sev)
    for t in ("AN03",):
        for s in ("High", "Medium"):
            sc = [a["score"] for a in alerts if a["anomaly_type"] == t and a["severity"] == s]
            assert sc == sorted(sc, reverse=True)


def test_missing_required_column():
    with pytest.raises(ValueError):
        detect.run_detection(pd.DataFrame({"series_id": ["A"], "period": ["2020-Q1"]}), RUN)


def test_column_mapping():
    df = series(smooth(30)).rename(columns={"series_id": "SERIES", "period": "TIME_PERIOD", "value": "OBS_VALUE"})
    df = df.drop(index=10)
    cfg = {"column_mapping": {"series_id": "SERIES", "period": "TIME_PERIOD", "value": "OBS_VALUE"}}
    assert len(by_type(detect.run_detection(df, RUN, cfg), "AN01")) == 1


def test_synthetic_targets_detected():
    cfg = detect.load_config(str(ROOT / "config" / "detection_config.json"))
    alerts = detect.run_detection(build(), RUN, cfg)
    got = {(a["anomaly_type"], a["series_id"], a["period"]) for a in alerts}
    expected = {("AN01", "CREDIT_FR", "2019-Q2"), ("AN01", "RATIO_DE", "2024-Q4"),
                ("AN01", "RATIO_DE", "2016-Q2"), ("AN02", "CREDIT_DE", "2018-Q3"),
                ("AN02", "RATIO_FR", "2017-Q1"), ("AN03", "CREDIT_DE", "2022-Q2"),
                ("AN03", "RATIO_FR", "2021-Q3")}
    assert expected <= got
