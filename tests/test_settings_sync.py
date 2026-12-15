"""The documented controls and the settings the detection code reads must say the same thing.

Lives in the repository's own test folder on purpose: a threshold changed in config/profile_bis.yaml
without the catalogue, or the other way round, fails the whole suite and not only Emira's folder.
"""
from pathlib import Path
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "emira_explain_controls"))

import profile_sync  # noqa: E402


def test_catalogue_and_profile_agree():
    catalogue = yaml.safe_load((ROOT / "emira_explain_controls" / "controls.yaml").read_text(encoding="utf-8"))
    profile = yaml.safe_load((ROOT / "config" / "profile_bis.yaml").read_text(encoding="utf-8"))
    assert profile_sync.mismatches(catalogue, profile) == []


def test_every_run_records_whether_the_settings_were_in_sync():
    import explain
    res = explain.ex01([], catalogue=yaml.safe_load(
        (ROOT / "emira_explain_controls" / "controls.yaml").read_text(encoding="utf-8")))
    assert res["settings_in_sync"] is True and res["settings_drift"] == []
