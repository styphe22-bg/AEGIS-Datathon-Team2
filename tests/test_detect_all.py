"""Combined detection (src/aegis/detect_all.py): every method runs, nothing is dropped, result is repeatable."""
import csv
import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "emira_explain_controls"))

from aegis import detect as det, detect_all as da  # noqa: E402
import explain as ex  # noqa: E402
from validators import load_catalogue  # noqa: E402


@pytest.fixture(scope="module")
def prepared():
    profile = yaml.safe_load((ROOT / "config" / "profile.yaml").read_text(encoding="utf-8"))
    rows = list(csv.DictReader(open(ROOT / "data" / "test.csv", encoding="utf-8-sig")))
    _, dq, clean, meta, _ = det.quality(rows, profile)
    return profile, dq, clean, meta


def run_all(prepared):
    profile, dq, clean, meta = prepared
    return da.detect_all(list(dq), clean, meta, profile, "RUN-TEST")


def test_every_method_runs_and_contributes(prepared):
    alerts, report = run_all(prepared)
    assert report["warnings"] == []
    assert all(m["status"] == "ok" for m in report["methods"].values())
    # M1..M7 all produce alerts on the prototype data; M8 only reads series with negative values (BIS gaps)
    assert set(report["alerts_by_method"]) == set(da.METHOD_LABELS) - {"M8_POINT_CHANGE"}


def test_alert_fields_ids_and_rank(prepared):
    alerts, _ = run_all(prepared)
    ids = [a["alert_id"] for a in alerts]
    assert len(ids) == len(set(ids))
    assert [a["rank"] for a in alerts] == list(range(1, len(alerts) + 1))
    for a in alerts:
        assert a["method"] in da.METHOD_LABELS and a["confirmed_by"]
        assert a["impact"] >= 0 and a["n_methods"] >= 1 and a["config_version"]
        assert json.dumps(a)   # serialisable


def test_every_alert_gets_a_complete_explanation(prepared):
    alerts, _ = run_all(prepared)
    catalogue, _ = load_catalogue(ROOT / "emira_explain_controls" / "controls.yaml")
    explained = ex.explain_all(alerts, catalogue)
    bad = [(a["alert_id"], a["validation_errors"]) for a in explained if a["explanation_status"] != "complete"]
    assert bad == []


def test_same_input_same_alerts(prepared):
    a1, _ = run_all(prepared)
    a2, _ = run_all(prepared)
    key = lambda L: [(a["alert_id"], a["score"], a["rank"], a["impact"], a["n_methods"]) for a in L]  # noqa: E731
    assert key(a1) == key(a2)


def test_a_failing_method_is_reported_and_does_not_stop_the_others(prepared, monkeypatch):
    def boom():
        raise ImportError("scikit-learn missing (test)")
    monkeypatch.setattr(da, "_leo_modules", boom)
    alerts, report = run_all(prepared)
    assert report["warnings"], "a method that did not run must be visible"
    assert any(a["method"] == "M3_MEDIAN_MAD" for a in alerts)      # detect.py still ran
    assert any(a["method"] == "M7_ROLLING_AVERAGE" for a in alerts)  # so did the generic check


def test_rolling_average_flags_a_jump_and_skips_series_around_zero():
    q = lambda i: f"{2016 + i // 4}-Q{i % 4 + 1}"  # noqa: E731
    flat = {q(i): 100.0 for i in range(20)}
    jump = dict(flat, **{q(15): 140.0})
    around_zero = {q(i): (0.5 if i % 2 else -0.5) for i in range(20)}
    around_zero[q(15)] = 9.0
    meta = {s: {"country": "FR", "country_name": "France", "measure": "ratio", "values": v}
            for s, v in {"JUMP": jump, "FLAT": flat, "GAP": around_zero}.items()}
    cfg = dict(da.DEFAULTS["rolling_average"])
    out = da.rolling_average(meta, cfg)
    assert [a["series_id"] for a in out] == ["JUMP"] and out[0]["period"] == q(15)
    assert out[0]["severity"] == "High" and out[0]["factors"]["deviation_pct"] == pytest.approx(40.0)


def test_point_change_reads_series_that_cross_zero():
    """M8: a one-quarter spike on a series with negative values (credit-to-GDP gap) is found; M3 cannot read it."""
    profile = yaml.safe_load((ROOT / "config" / "profile.yaml").read_text(encoding="utf-8"))
    quarters = [det.q_name(det.q_index("2014-Q1") + i) for i in range(40)]
    base = [8.0 - 0.9 * i for i in range(40)]            # smooth decline from +8 to about -27, crossing zero
    spike_at = 30
    values = dict(zip(quarters, base))
    values[quarters[spike_at]] += 12.0                    # injected one-quarter spike
    clean = {"GAP_X": values}
    meta = {"GAP_X": {"country": "FR", "country_name": "France", "measure": "gap", "values": values}}
    cfg = da.settings(profile)["point_change"]
    found = da.point_change(clean, meta, profile, cfg)
    assert [a["period"] for a in found] == [quarters[spike_at]]
    assert found[0]["reason_code"] == "AN03" and found[0]["method"] == "M8_POINT_CHANGE"
    positive = {"P": {q: 100.0 + i for i, q in enumerate(quarters)}}
    assert da.point_change(positive, {"P": meta["GAP_X"]}, profile, cfg) == []   # positive series stay with M3
