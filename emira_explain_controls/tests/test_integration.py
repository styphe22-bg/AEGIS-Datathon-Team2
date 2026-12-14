"""End-to-end: CLI, exit codes for Stephen's run.py, outputs for Basma and Colombe, determinism."""
import json

import jsonschema

from explain import main


def run(root, tmp_path, alerts_file, *extra):
    out, chk = tmp_path / "out.json", tmp_path / "ex01.json"
    rc = main([str(alerts_file), "--controls", str(root / "controls.yaml"), "-o", str(out), "--check-out", str(chk), *extra])
    return rc, out, chk


def test_cli_pass_and_ex01_evidence(root, tmp_path):
    rc, out, chk = run(root, tmp_path, root / "examples" / "sample_alerts.json", "--run-id", "RUN-T")
    res = json.loads(chk.read_text())
    assert rc == 0 and res["result"] == "PASS" and res["compliance_pct"] == 100.0
    assert res["run_id"] == "RUN-T" and len(res["catalogue_sha256"]) == 64 and len(res["input_sha256"]) == 64
    assert res["error_register_used"] is False


def test_cli_fail_exit_code_and_failure_reasons(root, tmp_path):
    rc, _, chk = run(root, tmp_path, root / "examples" / "invalid_alerts.json")
    res = json.loads(chk.read_text())
    assert rc == 1 and res["result"] == "FAIL" and res["incomplete"] == 7
    assert all(f["reasons"] for f in res["failures"])


def test_invalid_json_exit_2(root, tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("[{oops")
    rc, _, _ = run(root, tmp_path, bad)
    assert rc == 2 and "not valid JSON" in capsys.readouterr().err


def test_invalid_catalogue_exit_2(root, tmp_path, capsys):
    bad = tmp_path / "c.yaml"
    bad.write_text("controls: [")
    rc = main([str(root / "examples" / "sample_alerts.json"), "--controls", str(bad), "-o", str(tmp_path / "o.json"), "--check-out", str(tmp_path / "e.json")])
    assert rc == 2 and "CONFIGURATION ERROR" in capsys.readouterr().err


def test_object_input_keeps_run_fields(root, tmp_path):
    f = tmp_path / "in.json"
    f.write_text(json.dumps({"run_id": "RUN-9", "alerts": json.loads((root / "examples" / "sample_alerts.json").read_text())}))
    rc, out, chk = run(root, tmp_path, f)
    assert json.loads(out.read_text())["run_id"] == "RUN-9" and json.loads(chk.read_text())["run_id"] == "RUN-9"


def test_deterministic_output(root, tmp_path):
    _, out1, _ = run(root, tmp_path, root / "examples" / "sample_alerts.json")
    first = out1.read_bytes()
    _, out2, _ = run(root, tmp_path, root / "examples" / "sample_alerts.json")
    assert first == out2.read_bytes()


def test_sample_alerts_match_the_shared_schema(root):
    schema = json.loads((root / "alert_schema.json").read_text())
    for a in json.loads((root / "examples" / "sample_alerts.json").read_text()):
        jsonschema.validate(a, schema)
