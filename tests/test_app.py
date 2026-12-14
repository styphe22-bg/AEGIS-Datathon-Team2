"""End-to-end tests: pipeline, review, integrity, replay and every screen."""
import csv
import subprocess
import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from aegis import evidence as ev  # noqa: E402
from aegis import pipeline as pl  # noqa: E402


@pytest.fixture(scope="module")
def run_dir(tmp_path_factory):
    return pl.run_pipeline(ROOT / "data" / "test.csv", runs_root=tmp_path_factory.mktemp("runs"))


def test_run_is_complete_and_explained(run_dir):
    r = pl.load_run(run_dir)
    assert r["alerts"] and r["bridge"]["balanced"]
    assert all(a["explanation_status"] == "complete" and a["explanation_words"] <= 80 for a in r["alerts"])
    assert r["completeness"]["status"] == "complete"


def test_review_rules_and_history(run_dir):
    aid = pl.load_run(run_dir)["alerts"][0]["alert_id"]
    with pytest.raises(ValueError):
        pl.add_review(run_dir, aid, "Confirmed anomaly", "tester", "reason without action")
    pl.add_review(run_dir, aid, "Expected movement", "tester", "known event")
    r = pl.load_run(run_dir)
    assert r["alerts"][0]["status"] == "Expected movement"
    assert r["completeness"]["status"] == "complete"
    assert ev.verify(run_dir)["ok"]


def test_replay_gives_same_alerts(run_dir):
    cmd = (f'"{sys.executable}" "{ROOT / "run.py"}" --input "{{input}}" --config "{{config}}" '
           '--controls "{controls}" --seed {seed} --run-id {run_id} --out "{out_dir}"')
    p = subprocess.run([sys.executable, "-m", "aegis.replay", str(run_dir), "--command", cmd,
                        "--runs-root", str(run_dir.parent)], cwd=ROOT / "src", capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr


def test_tampering_is_detected(run_dir):
    f = run_dir / "alerts.json"
    f.write_text(f.read_text(encoding="utf-8") + " ", encoding="utf-8")
    assert not ev.verify(run_dir)["ok"]


def test_every_page_and_a_decision_in_the_app(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "RUNS", tmp_path)
    out = pl.run_pipeline(ROOT / "data" / "test.csv", runs_root=tmp_path)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90).run()
    for language in ["Français", "English"]:
        for page in ["home", "overview", "run", "alerts", "review", "quality", "evidence", "history", "controls", "blind"]:
            screen = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
            screen.session_state["lang"], screen.session_state["page"] = language, page
            screen.run()
            assert not screen.exception, (language, page, screen.exception)
    at.sidebar.radio(key="page").set_value("review").run()
    at.sidebar.selectbox(key="role").set_value("Business reviewer").run()
    at.sidebar.text_input(key="user").set_value("tester").run()
    at.text_area(key="reason").set_value("checked against the source")
    at.text_input(key="action").set_value("reload the file")
    next(b for b in at.button if b.label == "Enregistrer la décision").click().run()
    assert not at.exception
    assert len(pl.load_run(out)["reviews"]) == 1
