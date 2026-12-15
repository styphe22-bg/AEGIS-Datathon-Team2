"""Catalogue: brief C.2 fields, single source of truth, bad configuration."""
import csv

import pytest
import yaml

from validators import ConfigError, REQUIRED_CONTROL_FIELDS, load_catalogue


def test_all_35_controls_have_c2_fields_and_provenance(catalogue):
    assert len(catalogue["controls"]) == 35
    for c in catalogue["controls"]:
        assert all(k in c for k in REQUIRED_CONTROL_FIELDS)
        assert c["provenance"] and c["implementation"]


def test_ld04_row_count_is_the_profile_value(catalogue):
    ld04 = next(c for c in catalogue["controls"] if c["control_id"] == "LD-04")
    assert ld04["parameters"]["expected_rows"] == 1200


def test_csv_is_generated_from_yaml(tmp_path, root, catalogue):
    from scripts.export_catalogue import main
    assert main([str(root / "controls.yaml"), "--out-dir", str(tmp_path)]) == 0
    rows = list(csv.DictReader(open(tmp_path / "controls_catalogue.csv", encoding="utf-8-sig"), delimiter=";"))
    assert [r["control_id"] for r in rows] == [c["control_id"] for c in catalogue["controls"]]
    assert (tmp_path / "CONTROL_MAPPING.md").exists()


@pytest.mark.parametrize("content, msg", [
    ("controls: [unclosed", "not valid YAML"),
    ("just text", "required"),
    ("catalogue_version: X\ncontrols:\n- control_id: EX-01\n", "lacks"),
])
def test_bad_catalogue_raises_clear_error(tmp_path, content, msg):
    p = tmp_path / "bad.yaml"
    p.write_text(content)
    with pytest.raises(ConfigError, match=msg):
        load_catalogue(p)


def test_inactive_ex01_is_refused(tmp_path, root):
    cat = yaml.safe_load((root / "controls.yaml").read_text(encoding="utf-8"))
    next(c for c in cat["controls"] if c["control_id"] == "EX-01")["active"] = False
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(cat))
    with pytest.raises(ConfigError, match="EX-01"):
        load_catalogue(p)


def test_missing_catalogue_file(tmp_path):
    with pytest.raises(ConfigError, match="not readable"):
        load_catalogue(tmp_path / "nope.yaml")
