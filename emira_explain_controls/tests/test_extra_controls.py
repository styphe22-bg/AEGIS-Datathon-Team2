"""DQ-06 (current quarter), DT-03 (cross-series identity) and DT-05 (moving average)."""
from __future__ import annotations

import json

import pytest

import extra_controls as ec

PROFILE = {"expected_last_period": "2026-Q2",
           "thresholds": {"value_limits": {"ratio": [0, 400], "trend": [0, 400], "gap": [-100, 100]},
                          "identity": {"tolerance": 0.0002},
                          "moving_average": {"window": 4, "min_history": 4, "tolerance_pct": 20, "tolerance_abs": 15}}}


def meta_for(series, measure="ratio"):
    return {sid: {"country": sid[-2:], "country_name": sid[-2:], "measure": measure, "values": dict(v)}
            for sid, v in series.items()}


def quarters(first="2025-Q1", n=8, start=100.0, step=1.0):
    i = ec.q_index(first)
    return {ec.q_name(i + k): round(start + k * step, 4) for k in range(n)}


# ---------------------------------------------------------------- DQ-06
def test_dq06_passes_when_every_series_has_the_latest_quarter():
    s = {"CG_RATIO_FR": {"2026-Q1": 100.0, "2026-Q2": 101.0}}
    check, alerts = ec.dq06(s, meta_for(s), PROFILE)
    assert check["status"] == "pass" and check["publishable"] and alerts == []


def test_dq06_names_every_series_that_is_missing_it():
    s = {"CG_RATIO_FR": {"2026-Q1": 100.0}, "CG_RATIO_DE": {"2026-Q1": 90.0}, "CG_RATIO_US": {"2026-Q2": 80.0}}
    check, alerts = ec.dq06(s, meta_for(s), PROFILE)
    assert check["series_missing"] == ["CG_RATIO_DE", "CG_RATIO_FR"] and check["affected_count"] == 2
    assert {a["series_id"] for a in alerts} == {"CG_RATIO_DE", "CG_RATIO_FR"}
    assert all(a["reason_code"] == "AN01" and a["periods"] == ["2026-Q2"] for a in alerts)


def test_dq06_alert_shows_the_previous_quarter_as_evidence():
    s = {"CG_RATIO_FR": {"2026-Q1": 100.0}}
    _, alerts = ec.dq06(s, meta_for(s), PROFILE)
    assert alerts[0]["observations"] == [["2026-Q1", 100.0], ["2026-Q2", "absent"]]


# ---------------------------------------------------------------- DT-03
def triplet(ratio, trend, gap=None):
    gap = {p: round(ratio[p] - trend[p], 4) for p in ratio} if gap is None else gap
    return {"CG_RATIO_FR": ratio, "CG_TREND_FR": trend, "CG_GAP_FR": gap}


def test_dt03_passes_when_the_identity_holds():
    s = triplet({"2026-Q1": 150.0, "2026-Q2": 151.0}, {"2026-Q1": 140.0, "2026-Q2": 140.5})
    check, alerts = ec.dt03_identity(s, meta_for(s), PROFILE)
    assert check["status"] == "pass" and alerts == []


def test_dt03_tolerates_the_rounding_of_the_published_values():
    s = triplet({"2026-Q1": 150.0}, {"2026-Q1": 140.0}, gap={"2026-Q1": 10.0001})
    assert ec.dt03_identity(s, meta_for(s), PROFILE)[0]["status"] == "pass"


def test_dt03_reports_the_residual_and_the_related_series():
    s = triplet({"2026-Q1": 150.0}, {"2026-Q1": 140.0}, gap={"2026-Q1": 9.0})
    _, alerts = ec.dt03_identity(s, meta_for(s), PROFILE)
    f = alerts[0]["factors"]
    assert f["identity_residual"] == 1.0 and f["identity"] == "ratio - trend - gap"
    assert f["related_series"] == "CG_TREND_FR, CG_GAP_FR"
    assert len(alerts[0]["observations"]) == 3


def test_dt03_skips_a_country_whose_triplet_is_incomplete():
    s = {"CG_RATIO_FR": {"2026-Q1": 150.0}, "CG_TREND_FR": {"2026-Q1": 140.0}}
    check, alerts = ec.dt03_identity(s, meta_for(s), PROFILE)
    assert check["status"] == "pass" and alerts == []


def test_dt03_only_compares_quarters_present_in_all_three():
    s = triplet({"2026-Q1": 150.0, "2026-Q2": 151.0}, {"2026-Q1": 140.0, "2026-Q2": 140.5})
    del s["CG_GAP_FR"]["2026-Q2"]
    assert ec.dt03_identity(s, meta_for(s), PROFILE)[0]["status"] == "pass"


# ---------------------------------------------------------------- DT-05
def test_dt05_passes_on_a_steady_series():
    s = {"CG_RATIO_FR": quarters()}
    assert ec.dt05_moving_average(s, meta_for(s), PROFILE)[0]["status"] == "pass"


def test_dt05_needs_enough_history():
    s = {"CG_RATIO_FR": {"2026-Q1": 100.0, "2026-Q2": 400.0}}
    assert ec.dt05_moving_average(s, meta_for(s), PROFILE)[0]["status"] == "pass"


def test_dt05_flags_a_value_far_from_the_average_in_percent():
    v = quarters(n=6, start=100.0, step=0.0)
    last = sorted(v, key=ec.q_index)[-1]
    v[last] = 200.0
    s = {"CG_RATIO_FR": v}
    check, alerts = ec.dt05_moving_average(s, meta_for(s), PROFILE)
    assert check["status"] == "fail" and alerts[0]["factors"]["deviation_unit"] == "%"
    assert alerts[0]["factors"]["moving_average"] == 100.0 and alerts[0]["severity"] == "High"


def test_dt05_flags_a_signed_series_in_points():
    v = quarters(n=6, start=2.0, step=0.0)
    last = sorted(v, key=ec.q_index)[-1]
    v[last] = -20.0
    s = {"CG_GAP_FR": v}
    _, alerts = ec.dt05_moving_average(s, meta_for(s, "gap"), PROFILE)
    assert alerts[0]["factors"]["deviation_unit"] == "points" and alerts[0]["score"] == 22.0


def test_dt05_ignores_a_zero_average_rather_than_dividing_by_it():
    v = quarters(n=6, start=0.0, step=0.0)
    last = sorted(v, key=ec.q_index)[-1]
    v[last] = 5.0
    s = {"CG_RATIO_FR": v}
    assert ec.dt05_moving_average(s, meta_for(s), PROFILE)[0]["status"] == "pass"


# ---------------------------------------------------------------- all three, reading, CLI
def test_run_all_returns_the_three_controls_in_order():
    s = triplet({"2026-Q2": 150.0}, {"2026-Q2": 140.0})
    checks, _ = ec.run_all(s, meta_for(s), PROFILE)
    assert [c["control_id"] for c in checks] == ["DQ-06", "DT-03", "DT-05"]


@pytest.fixture
def dataset(tmp_path):
    import csv
    path = tmp_path / "d.csv"
    rows = []
    for sid, measure, base in (("CG_RATIO_FR", "ratio", 150.0), ("CG_TREND_FR", "trend", 140.0),
                               ("CG_GAP_FR", "gap", 10.0)):
        for q, p in enumerate(("2026-Q1", "2026-Q2")):
            rows.append({"series_id": sid, "country": "FR", "country_name": "France", "measure": measure,
                         "period": p, "value": f"{base + q}"})
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return path


def test_from_csv_drops_an_out_of_limits_value_but_keeps_it_in_meta(dataset, tmp_path):
    import csv
    with open(dataset, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(["CG_RATIO_FR", "FR", "France", "ratio", "2025-Q4", "-5"])
    clean, meta = ec.from_csv(dataset, PROFILE)
    assert "2025-Q4" not in clean["CG_RATIO_FR"] and meta["CG_RATIO_FR"]["values"]["2025-Q4"] == -5.0


def test_from_csv_ignores_an_empty_value(dataset):
    import csv
    with open(dataset, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(["CG_RATIO_FR", "FR", "France", "ratio", "2025-Q4", ""])
    clean, _ = ec.from_csv(dataset, PROFILE)
    assert "2025-Q4" not in clean["CG_RATIO_FR"]


def test_cli_writes_the_result_and_returns_one_on_an_alert(dataset, tmp_path, root):
    out = tmp_path / "extra.json"
    code = ec.main([str(dataset), "--config", str(root.parent / "config" / "profile_bis.yaml"), "-o", str(out)])
    data = json.loads(out.read_text(encoding="utf-8"))
    assert code in (0, 1) and [c["control_id"] for c in data["checks"]] == ["DQ-06", "DT-03", "DT-05"]


def test_cli_returns_two_on_an_unreadable_dataset(tmp_path, root):
    assert ec.main([str(tmp_path / "nope.csv"), "--config", str(root.parent / "config" / "profile_bis.yaml")]) == 2
