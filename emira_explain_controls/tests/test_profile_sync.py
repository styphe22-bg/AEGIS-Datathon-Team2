"""The code reads config/profile_bis.yaml; the catalogue must say the same, and its implementation claims must be true."""
import copy
import re

import pytest
import yaml

import profile_sync as ps

REPO = ps.Path(__file__).resolve().parents[2]
PROFILE = REPO / "config" / "profile_bis.yaml"
needs_repo = pytest.mark.skipif(not PROFILE.exists(), reason="run inside the team repository")


@pytest.fixture
def profile():
    return yaml.safe_load(PROFILE.read_text(encoding="utf-8"))


@needs_repo
def test_catalogue_and_profile_agree(catalogue, profile):
    assert ps.mismatches(catalogue, profile) == []


@needs_repo
def test_cli_exit_code_zero_when_in_sync(root):
    assert ps.main([str(root / "controls.yaml"), str(PROFILE)]) == 0


@needs_repo
def test_every_shared_parameter_is_covered(catalogue, profile):
    # a threshold added to the profile must be mapped here, otherwise the two files could drift unnoticed
    mapped = {path for m in list(ps.SYNCED.values()) + list(ps.SYNCED_DETECTION.values()) for path in m.values()}
    for key, section in profile["thresholds"].items():
        if key == "cross_series":
            continue            # the implied-GDP rule it configured was replaced by DT-03's identity
        names = section if isinstance(section, dict) and key != "value_limits" else {key: section}
        for n in names:
            path = f"thresholds.{key}.{n}" if key != "value_limits" else "thresholds.value_limits"
            assert path in mapped, f"{path} is in the profile but not checked against the catalogue"


@needs_repo
def test_a_changed_threshold_is_caught(catalogue, profile):
    changed = copy.deepcopy(profile)
    changed["thresholds"]["unusual_change"]["threshold"] = 4.0
    gaps = ps.mismatches(catalogue, changed)
    assert gaps and "DT-01.threshold" in gaps[0]


def test_missing_catalogue_parameter_is_reported(catalogue, profile_stub):
    cat = copy.deepcopy(catalogue)
    next(c for c in cat["controls"] if c["control_id"] == "DT-02")["parameters"].clear()
    assert any("DT-02.min_repeats" in g for g in ps.mismatches(cat, profile_stub))


@pytest.fixture
def profile_stub():
    return {"expected_rows": 1200, "row_tolerance_pct": 2, "max_data_age_days": 120, "expected_first_period": "2014-Q1",
            "expected_last_period": "2026-Q2",
            "thresholds": {"value_limits": {"credit": [0, None], "ratio": [0, 400], "total_credit_ratio": [0, 400],
                                            "trend": [0, None], "gap": [None, None]},
                           "identity": {"tolerance": 0.0002},
                           "moving_average": {"window": 8, "min_history": 8, "tolerance_pct": 20, "tolerance_abs": 15},
                           "unusual_change": {"window": 20, "min_history": 8, "threshold": 3.5, "high_from": 6,
                                              "shift_min": 2, "shift_max": 6},
                           "stale": {"min_repeats": 2}, "peer": {"threshold": 3.5, "min_group": 5, "min_spread": 0.0075}}}


def test_stub_profile_matches_catalogue(catalogue, profile_stub):
    assert ps.mismatches(catalogue, profile_stub) == []


@needs_repo
def test_implemented_controls_point_to_real_code(catalogue):
    """A control marked implemented must name a module that exists; the ones the code labels by id must appear in it."""
    for c in catalogue["controls"]:
        impl = c["implementation"]
        if not str(impl["status"]).startswith("implemented"):
            continue
        files = re.findall(r"[\w/]+\.py", impl["module"])
        assert files, f"{c['control_id']}: no module named"
        paths = [REPO / f if ("/" in f or (REPO / f).exists()) else REPO / "emira_explain_controls" / f for f in files]
        assert all(p.exists() for p in paths), f"{c['control_id']}: {files} not found"
        if c["control_id"][:2] in ("LD", "DQ", "DT") or c["control_id"] in ("EX-01", "EV-04"):
            named = any(c["control_id"] in p.read_text(encoding="utf-8") for p in paths)
            # a control the module runs under another id must be recorded as an open decision, never left silent
            recorded = any(c["control_id"] in str(d.values()) for d in catalogue.get("open_decisions", []))
            assert named or recorded, f"{c['control_id']}: not named in {files} and no open decision says why"


def test_decided_open_decisions_have_a_note(catalogue):
    for od in catalogue.get("open_decisions", []):
        if od["status"] == "decided":
            assert od.get("decision_note")
