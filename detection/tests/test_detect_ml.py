"""Tests for the experimental ML01 detector (synthetic data only)."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd, pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "data"))
pytest.importorskip("sklearn")
import detect, detect_ml  # noqa: E402
from make_synthetic import build  # noqa: E402

CFG = detect.load_config(str(ROOT / "config" / "detection_config.json"))


def ml(alerts):
    return [a for a in alerts if a["anomaly_type"] == "ML01"]


def many_series(n_series=4, n=60, seed=0, spike=None):
    rng = np.random.default_rng(seed); frames = []
    for s in range(n_series):
        v, vals = 100.0, []
        for _ in range(n):
            v *= 1.01 + rng.normal(0, 0.004); vals.append(round(v, 4))
        if spike:
            vals[spike] *= 1.2
        per = [f"{2005 + i // 4}-Q{i % 4 + 1}" for i in range(n)]
        frames.append(pd.DataFrame({"series_id": f"S{s}", "country": "FR", "period": per, "value": vals}))
    return pd.concat(frames, ignore_index=True)


def test_runs_and_keeps_rule_alerts_unchanged():
    df = build()
    base = detect.run_detection_report(df, "R", CFG)
    ext = detect_ml.run_detection_ml_report(df, "R", CFG)
    key = lambda r: sorted(a["alert_id"] for a in r["alerts"] if a["anomaly_type"] != "ML01")
    assert key(base) == key(ext)
    assert ext["alert_counts"]["AN01"] == 3 and ext["alert_counts"]["AN02"] == 2 and ext["alert_counts"]["AN03"] == 4


def test_reproducible_and_json_valid():
    df = build()
    a1 = detect_ml.run_detection_ml_report(df, "R", CFG)["alerts"]
    a2 = detect_ml.run_detection_ml_report(df.copy(), "R", CFG)["alerts"]
    assert a1 == a2 and json.dumps(a1, allow_nan=False)
    assert len({a["alert_id"] for a in a1}) == len(a1)


def test_source_not_modified():
    df = build(); before = df.copy(deep=True)
    detect_ml.run_detection_ml_report(df, "R", CFG)
    pd.testing.assert_frame_equal(df, before)


def test_scores_in_unit_interval_and_contract_fields():
    ext = detect_ml.run_detection_ml_report(many_series(spike=50), "R")
    for a in ml(ext["alerts"]):
        assert 0 < a["score"] < 1 and a["control_id"] == "DT-ML-01" and a["reason_code"] == "ML_OUTLIER"
        assert a["review_status"] == "New" and a["evidence_links"] == []
        assert a["factors"]["train_until"] < a["period"]


def test_no_future_leakage():
    df = many_series(spike=45)
    t = detect_ml.score_walk_forward(detect_ml.build_feature_table(
        detect.validate_input(df)[0], ["series_id", "country"], detect_ml._ml_cfg(None)), detect_ml._ml_cfg(None))
    df2 = df.copy(); mask = df2["period"] > "2018-Q4"
    df2.loc[mask, "value"] = df2.loc[mask, "value"] * 7   # wreck the far future
    t2 = detect_ml.score_walk_forward(detect_ml.build_feature_table(
        detect.validate_input(df2)[0], ["series_id", "country"], detect_ml._ml_cfg(None)), detect_ml._ml_cfg(None))
    cut = detect.period_index("2018-Q4")
    a = t[t.period_idx <= cut].sort_values(["series_key", "period_idx"])["ml_score"].to_numpy()
    b = t2[t2.period_idx <= cut].sort_values(["series_key", "period_idx"])["ml_score"].to_numpy()
    np.testing.assert_allclose(a, b, equal_nan=True)


def test_too_little_data_no_alert():
    ext = detect_ml.run_detection_ml_report(many_series(n_series=1, n=15), "R")
    assert ml(ext["alerts"]) == []


def test_disabled_flag():
    ext = detect_ml.run_detection_ml_report(build(), "R", {**CFG, "ml": {"enabled": False}})
    assert "ML01" not in ext["alert_counts"]


def test_no_alert_on_regular_series():
    v = [round(100 * 1.01 ** t * (1 + 0.004 * np.sin(t * 1.3)), 4) for t in range(60)]
    df = pd.DataFrame({"series_id": "S", "country": "FR", "period": [f"{2005 + i // 4}-Q{i % 4 + 1}" for i in range(60)], "value": v})
    assert ml(detect_ml.run_detection_ml_report(df, "R")["alerts"]) == []
