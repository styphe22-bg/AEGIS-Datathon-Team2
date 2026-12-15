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
        for page in ["home", "queue", "review", "run", "overview", "quality", "evidence", "controls", "blind"]:
            screen = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
            screen.session_state["lang"], screen.session_state["page"] = language, page
            screen.run()
            assert not screen.exception, (language, page, screen.exception)
    at.sidebar.button(key="nav_review").click().run()
    at.sidebar.selectbox(key="role").set_value("Business reviewer").run()
    at.sidebar.text_input(key="user").set_value("tester").run()
    at.text_area(key="reason").set_value("checked against the source")
    at.text_input(key="action").set_value("reload the file")
    next(b for b in at.button if b.label == "Vérifier la décision").click().run()
    assert pl.load_run(out)["reviews"] == []  # nothing is recorded before the confirmation
    next(b for b in at.button if b.label == "Confirmer et enregistrer").click().run()
    assert not at.exception
    assert len(pl.load_run(out)["reviews"]) == 1


def test_work_queue_opens_review_and_decision_moves_on(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "RUNS", tmp_path)
    out = pl.run_pipeline(ROOT / "data" / "test.csv", runs_root=tmp_path)
    alerts = pl.load_run(out)["alerts"]
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90).run()
    assert at.session_state["page"] == "queue" and not at.exception  # opens on the work queue when a run exists
    next(b for b in at.button if b.label == "Traiter la plus urgente").click().run()
    assert at.session_state["page"] == "review" and at.session_state["review_alert"] == alerts[0]["alert_id"]
    next(b for b in at.button if b.label == "Suivante →").click().run()
    assert at.session_state["review_alert"] == alerts[1]["alert_id"]
    next(b for b in at.button if b.label == "← Précédente").click().run()
    assert at.session_state["review_alert"] == alerts[0]["alert_id"]
    at.sidebar.text_input(key="user").set_value("tester").run()
    at.text_area(key="reason").set_value("checked against the source")
    at.text_input(key="action").set_value("reload the file")
    next(b for b in at.button if b.label == "Vérifier la décision").click().run()
    assert pl.load_run(out)["reviews"] == []  # nothing is recorded before the confirmation
    next(b for b in at.button if b.label == "Confirmer et enregistrer").click().run()
    assert not at.exception
    assert at.session_state["review_alert"] == alerts[1]["alert_id"]  # moved on to the next alert
    assert [r["alert_id"] for r in pl.load_run(out)["reviews"]] == [alerts[0]["alert_id"]]


def test_empty_state_offers_a_demo_run_and_charts_render(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "RUNS", tmp_path)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120).run()
    assert at.session_state["page"] == "home" and not at.exception
    at.session_state["page"] = "queue"
    at.run()
    next(b for b in at.button if b.label == "Analyser le fichier de test").click().run()
    assert not at.exception and at.session_state["page"] == "queue" and pl.list_runs(tmp_path)
    at.session_state["page"] = "review"
    at.run()
    assert not at.exception
    at.checkbox(key=next(c.key for c in at.checkbox if str(c.key).startswith("peers_"))).check().run()  # peer comparison
    assert not at.exception


def test_confirmations_and_grouped_menu(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "RUNS", tmp_path)
    out = pl.run_pipeline(ROOT / "data" / "test.csv", runs_root=tmp_path)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90).run()
    at.sidebar.button(key="nav_review").click().run()
    assert at.session_state["page"] == "review"
    at.sidebar.selectbox(key="role").set_value("Business reviewer").run()
    at.sidebar.text_input(key="user").set_value("tester").run()
    # an incomplete decision is refused before any confirmation is offered
    next(b for b in at.button if b.label == "Vérifier la décision").click().run()
    assert "pending" not in at.session_state and at.error
    # a complete one waits for confirmation; "Modifier" drops it and nothing is recorded
    at.text_area(key="reason").set_value("checked against the source")
    at.text_input(key="action").set_value("reload the file")
    next(b for b in at.button if b.label == "Vérifier la décision").click().run()
    assert "pending" in at.session_state
    at.button(key="decision_edit").click().run()
    assert "pending" not in at.session_state and pl.load_run(out)["reviews"] == []
    # replay: asks first, and cancelling starts nothing
    at.sidebar.button(key="nav_evidence").click().run()
    at.sidebar.selectbox(key="role").set_value("Production analyst").run()
    next(b for b in at.button if b.label == "Rejouer cette analyse").click().run()
    assert at.session_state["confirm_replay"] == out.name
    at.button(key="replay_cancel").click().run()
    assert "confirm_replay" not in at.session_state and len(list(tmp_path.iterdir())) == 1


def test_merged_pages_still_open_through_their_old_names(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "RUNS", tmp_path)
    pl.run_pipeline(ROOT / "data" / "test.csv", runs_root=tmp_path)
    for old, new in [("alerts", "queue"), ("history", "evidence")]:
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
        at.session_state["page"] = old
        at.run()
        assert not at.exception and at.session_state["page"] == new
    assert [t.label for t in at.tabs] == ["Dossier de preuves", "Historique des analyses"]
