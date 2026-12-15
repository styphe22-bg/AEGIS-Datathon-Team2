"""Evidence module, second round: retention, stopped runs, AN08 in the app data, replay tolerance."""
import datetime as dt
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import fake_run  # noqa: E402
from aegis import detect as det  # noqa: E402
from aegis import evidence as ev  # noqa: E402
from aegis import pipeline as pl  # noqa: E402
from aegis import replay as rp  # noqa: E402

CONFIG = "controls_version: '1.0'\nthresholds: {mad_z: 3.5}\ncountries: [FR, DE]\nseries: [CRED_FR, CRED_DE]\n"


def fake(tmp_path, run_id="RUN-V2-001", controls="version: '1.0'\n"):
    d = fake_run.make_sample_csv(tmp_path / "in" / "test.csv")
    (tmp_path / "in" / "config.yaml").write_text(CONFIG)
    (tmp_path / "in" / "controls.yaml").write_text(controls)
    return fake_run.run(d, tmp_path / "in" / "config.yaml", tmp_path / "in" / "controls.yaml", 42, run_id,
                        tmp_path / "runs" / run_id)


# ------------------------------------------------------------------ 1. retention
def test_retention_comes_from_config_and_is_in_manifest_and_report(tmp_path):
    run = fake(tmp_path)
    c = ev.build_evidence(run)
    policy = ev.load_policy()
    assert policy["source"] == "evidence_policy.yaml"
    manifest = json.loads((run / "manifest.json").read_text())
    ret = manifest["retention"]
    assert ret["retention_years"] == policy["retention_years"] == 5
    created = dt.date.fromisoformat(manifest["created_at"][:10])
    assert ret["retain_until"] == created.replace(year=created.year + 5).isoformat()
    html = (run / "evidence" / "report_v1.html").read_text()
    assert "Retention" in html and ret["retain_until"] in html
    assert c["retention"]["decision_status"] == "validated"


def test_retention_policy_can_be_changed_without_code(tmp_path, monkeypatch):
    pol = tmp_path / "policy.yaml"
    pol.write_text("policy_version: TEST\nretention_years: 10\ndecision_status: approved\n")
    monkeypatch.setattr(ev, "DEFAULT_POLICY", pol)
    run = fake(tmp_path)
    ev.build_evidence(run)
    assert json.loads((run / "manifest.json").read_text())["retention"]["retention_years"] == 10


def test_expired_runs_are_listed_never_deleted(tmp_path):
    run = fake(tmp_path)
    ev.build_evidence(run)
    later = dt.date.today().replace(year=dt.date.today().year + 6)
    assert [r["run_dir"] for r in ev.list_expired_runs(run.parent, later)] == [str(run)]
    assert ev.list_expired_runs(run.parent) == []
    assert run.exists()


# ------------------------------------------------------------------ 2. stopped and failed runs
def test_run_stopped_at_load_still_gets_an_incomplete_evidence_pack(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("country,period\nFR,2024-Q1\n")
    with pytest.raises(pl.RunStopped):
        pl.run_pipeline(bad, runs_root=tmp_path / "runs", source={})
    out = next((tmp_path / "runs").iterdir())
    assert (out / "manifest.json").exists()
    c = pl.load_run(out)["completeness"]
    assert c["status"] == "incomplete"
    assert c["run_outcome"] == {"status": "stopped at load", "failed": True}
    assert "RUN.outcome" in {m["id"] for m in c["missing"]}
    assert c["evidence_gap_alerts"] and all(g["reason_code"] == "EVIDENCE_GAP" for g in c["evidence_gap_alerts"])
    assert ev.verify(out)["ok"]


def test_run_failing_in_detection_still_gets_evidence(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("detector crashed")
    monkeypatch.setattr(det, "detect", boom)
    with pytest.raises(pl.RunStopped, match="failed at detect"):
        pl.run_pipeline(ROOT / "data" / "test.csv", runs_root=tmp_path / "runs")
    out = next((tmp_path / "runs").iterdir())
    run = json.loads((out / "run.json").read_text())
    assert run["status"] == "failed at detect"
    c = pl.load_run(out)["completeness"]
    assert c["status"] == "incomplete" and c["run_outcome"]["failed"]
    steps = [json.loads(line) for line in (out / "logs" / "steps.jsonl").read_text().splitlines()]
    assert steps[-1]["step"] == "detect" and steps[-1]["status"] == "failed"


def test_successful_pipeline_run_is_not_flagged(tmp_path):
    out = pl.run_pipeline(ROOT / "data" / "test.csv", runs_root=tmp_path / "runs")
    c = pl.load_run(out)["completeness"]
    assert not c["run_outcome"]["failed"]
    assert "RUN.outcome" not in {i["id"] for i in c["items"]}


# ------------------------------------------------------------------ 3. English messages
def test_messages_and_report_are_in_english(tmp_path):
    run = fake(tmp_path)
    (run / "model.json").unlink()
    c = ev.build_evidence(run)
    text = json.dumps(c["missing"]) + json.dumps(c["excluded"]) + json.dumps(c["evidence_gap_alerts"])
    for french in ("fichier", "absent", "manquent", "champ", "statut", "Alerte"):
        assert french not in text, french
    assert "file missing: model.json" in text
    assert '<html lang="en">' in (run / "evidence" / "report_v1.html").read_text()


# ------------------------------------------------------------------ 4. replay tolerance
def test_replay_tolerance_comes_from_catalogue_ev04(tmp_path):
    cat = "controls:\n  - control_id: EV-04\n    parameters: {score_tolerance: 1.0e-06}\n"
    a = fake(tmp_path, "RUN-A", controls=cat)
    b = fake(tmp_path, "RUN-B", controls=cat)
    data = json.loads((b / "alerts.json").read_text())
    data["alerts"][0]["score"] += 5e-7       # inside 1e-6
    (b / "alerts.json").write_text(json.dumps(data))
    res = rp.compare_runs(a, b)
    assert res["tolerance"] == 1e-6 and "EV-04" in res["tolerance_source"]
    assert res["identical"]
    data["alerts"][0]["score"] += 1e-5       # outside
    (b / "alerts.json").write_text(json.dumps(data))
    assert not rp.compare_runs(a, b)["identical"]


def test_replay_tolerance_default_matches_catalogue_value():
    import yaml
    cat = yaml.safe_load((ROOT / "emira_explain_controls" / "controls.yaml").read_text(encoding="utf-8"))
    ev04 = next(c for c in cat["controls"] if c["control_id"] == "EV-04")
    assert rp.DEFAULT_TOLERANCE == float(ev04["parameters"]["score_tolerance"])


# ------------------------------------------------------------------ 5. AN08 for the app
def test_an08_alerts_have_severity_rank_and_blocker_flag(tmp_path):
    run = fake(tmp_path)
    (run / "input" / "test.csv").unlink()    # blocker
    (run / "model.json").unlink()            # not a blocker
    c = ev.build_evidence(run)
    gaps = c["evidence_gap_alerts"]
    assert gaps[0]["acceptance_blocker"] and gaps[0]["rank"] == 1
    assert gaps[0]["component"] == "Input evidence"
    assert all(g["severity"] == "High" for g in gaps)
    model_gap = next(g for g in gaps if g["component"] == "Model evidence")
    assert not model_gap["acceptance_blocker"]


# ------------------------------------------------------------------ 7. failure demo
def test_tamper_demo_detects_every_change(tmp_path):
    import subprocess
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "demo_tamper.py"), "--runs-root", str(tmp_path)],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "MODIFIED alerts.json" in p.stdout and "replay REFUSED" in p.stdout


# ------------------------------------------------------------------ round 3 (15/12)
def test_business_comment_and_reviewer_are_in_the_evidence_pack(tmp_path):
    out = pl.run_pipeline(ROOT / "data" / "test.csv", runs_root=tmp_path / "runs")
    aid = pl.load_run(out)["alerts"][0]["alert_id"]
    pl.add_review(out, aid, "Expected movement", "emira", "Covid-19 rebound",
                  reviewer_role="Business reviewer", business_comment="Known GDP fall in 2020-Q2.")
    rec = ev.add_business_comment(out, "basma", "Data checked with SG GSC; nothing corrected.", role="Auditor")
    assert rec["comment_id"] == "BC-001"
    c = pl.load_run(out)["completeness"]
    assert c["status"] == "complete"
    v = c["version"]
    summary = json.loads((out / "evidence" / f"summary_v{v}.json").read_text())
    assert summary["reviewers"] == ["emira"] and summary["decisions_with_business_comment"] == 1
    assert summary["business_comments_count"] == 1
    html = (out / "evidence" / f"report_v{v}.html").read_text()
    for text in ("emira", "Known GDP fall in 2020-Q2.", "nothing corrected", "Business comments (1)"):
        assert text in html
    manifest = json.loads((out / "manifest.json").read_text())
    assert "business_comments.jsonl" in {f["path"] for f in manifest["files"]}
    with pytest.raises(ValueError):
        ev.add_business_comment(out, "", "no author")


def test_final_reports_script_on_team_bis_data(tmp_path):
    import subprocess
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "make_evidence_reports.py"),
                        "--dest", str(tmp_path / "reports"), "--runs-root", str(tmp_path / "runs")],
                       capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stdout + p.stderr
    s = json.loads((tmp_path / "reports" / "summary.json").read_text())
    for role in ("reference", "test"):
        assert s[role]["percent"] >= 95 and not s[role]["acceptance_blocked"]
        assert (tmp_path / "reports" / role / "report.html").exists()
    assert s["reference"]["dataset"] == "bis_reference_6countries.csv"
