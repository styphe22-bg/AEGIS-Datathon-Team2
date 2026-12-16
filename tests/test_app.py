"""End-to-end tests: pipeline, review, integrity, replay and every screen."""
import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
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
    at.session_state["run_name"] = out.name  # pick the run before opening it, like a real user would
    at.run()
    at.sidebar.selectbox(key="role").set_value("Business reviewer").run()
    at.sidebar.button(key="nav_review").click().run()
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
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
    at.session_state["run_name"] = out.name  # simulate a user picking the run from the sidebar
    at.session_state["page"] = "queue"
    at.run()
    assert at.session_state["page"] == "queue" and not at.exception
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
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
    at.session_state["run_name"] = out.name  # simulate a user picking the run from the sidebar
    at.run()
    at.sidebar.selectbox(key="role").set_value("Business reviewer").run()
    at.sidebar.button(key="nav_review").click().run()
    assert at.session_state["page"] == "review"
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
    at.sidebar.selectbox(key="role").set_value("Internal reviewer or auditor").run()
    at.sidebar.button(key="nav_evidence").click().run()
    at.sidebar.selectbox(key="role").set_value("Production analyst").run()
    next(b for b in at.button if b.label == "Rejouer cette analyse").click().run()
    assert at.session_state["confirm_replay"] == out.name
    at.button(key="replay_cancel").click().run()
    assert "confirm_replay" not in at.session_state and len(list(tmp_path.iterdir())) == 1


def test_merged_pages_still_open_through_their_old_names(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "RUNS", tmp_path)
    out = pl.run_pipeline(ROOT / "data" / "test.csv", runs_root=tmp_path)
    for old, new in [("alerts", "queue"), ("history", "evidence")]:
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
        at.session_state["run_name"] = out.name  # simulate a user picking the run from the sidebar
        at.session_state["page"] = old
        at.run()
        assert not at.exception and at.session_state["page"] == new
    assert [t.label for t in at.tabs] == ["Dossier de preuves", "Journal d'exécution", "Historique des analyses"]


def _with_extras(monkeypatch, *, impact=False, gaps=False):
    """Make load_run add what the detection / evidence stages do not provide yet (impact) or only provide on failures (AN08)."""
    original = pl.load_run

    def patched(path):
        r = original(path)
        if impact:
            for i, a in enumerate(r["alerts"]):
                a["impact"] = float(len(r["alerts"]) - i) if i % 2 else float(i)
        if gaps:
            r["completeness"]["evidence_gap_alerts"] = [{"rank": 1, "component": "RUN", "acceptance_blocker": True, "blocking_items": ["RUN.outcome"],
                                                         "missing_count": 1, "missing_items": ["RUN.outcome"], "explanation": "1 evidence item(s) missing", "status": "New"}]
        return r
    monkeypatch.setattr(pl, "load_run", patched)


def test_method_filter_and_impact_sort_in_the_work_queue(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "RUNS", tmp_path)
    out = pl.run_pipeline(ROOT / "data" / "test.csv", runs_root=tmp_path)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
    at.session_state["run_name"] = out.name  # simulate a user picking the run from the sidebar
    at.session_state["page"] = "queue"
    at.run()
    assert "Méthode" in [m.label for m in at.multiselect]  # the filter exists on both tabs
    assert [m.label for m in at.multiselect].count("Méthode") == 2
    assert [s.label for s in at.selectbox].count("Trier par") == 2  # detect_all provides impact: sort choice on both tabs
    at.multiselect(key="q_method_Français").set_value(["Comparaison aux autres pays"]).run()
    assert not at.exception
    next(b for b in at.button if b.label == "Traiter la plus urgente").click().run()
    first = at.session_state["review_alert"]
    assert pl.load_run(out)["alerts"][[a["alert_id"] for a in pl.load_run(out)["alerts"]].index(first)]["method"] == "M4_PEER"
    # with an impact provided by the detection, the sort choice appears and orders by impact
    _with_extras(monkeypatch, impact=True)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
    at.session_state["run_name"] = out.name
    at.session_state["page"] = "queue"
    at.run()
    assert [s for s in at.selectbox if s.label == "Trier par"]
    at.selectbox(key="q_sort").set_value("impact").run()
    assert not at.exception
    next(b for b in at.button if b.label == "Traiter la plus urgente").click().run()
    best = max(pl.load_run(out)["alerts"], key=lambda a: a["impact"])
    assert at.session_state["review_alert"] == best["alert_id"]


def test_evidence_gap_alerts_are_shown(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "RUNS", tmp_path)
    out = pl.run_pipeline(ROOT / "data" / "test.csv", runs_root=tmp_path)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
    at.session_state["run_name"] = out.name  # simulate a user picking the run from the sidebar
    at.session_state["page"] = "queue"
    at.run()
    assert not [m for m in at.markdown if "preuves manquantes" in m.value]  # nothing to show when the pack is complete
    _with_extras(monkeypatch, gaps=True)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
    at.session_state["run_name"] = out.name
    at.session_state["page"] = "queue"
    at.run()
    assert [m for m in at.markdown if "1 alerte(s) de preuves manquantes (AN08)" in m.value]
    at.session_state["page"] = "evidence"
    at.run()
    assert not at.exception and "Alertes de preuves manquantes (AN08)" in [s.value for s in at.subheader]


def test_settings_log_history_and_review_time_screens(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "RUNS", tmp_path)
    out = pl.run_pipeline(ROOT / "data" / "test.csv", runs_root=tmp_path)
    aid = pl.load_run(out)["alerts"][0]["alert_id"]
    pl.add_review(out, aid, "Expected movement", "tester", "known event", review_seconds=42)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
    at.session_state["run_name"] = out.name  # simulate a user picking the run from the sidebar
    at.session_state["page"] = "settings"
    at.run()
    assert not at.exception
    assert [m for m in at.markdown if "Version des réglages" in m.value] and [m for m in at.markdown if "alignés" in m.value]
    assert [s for s in at.success if "exactement les réglages actuels" in s.value]
    # a run made with other settings is reported as such
    cfg = out / "config" / "config.yaml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace("threshold: 3.5", "threshold: 4.0", 1), encoding="utf-8")
    at.run()
    assert [m for m in at.markdown if "Réglages différents" in m.value]
    # review time: the decision recorded above is timed
    at.session_state["page"] = "blind"
    at.run()
    assert not at.exception and [t.label for t in at.tabs] == ["Test à l'aveugle", "Temps de relecture"]
    assert [m for m in at.markdown if "Décisions chronométrées" in m.value]
    # history filters narrow the list
    at.session_state["page"] = "evidence"
    at.run()
    assert not at.exception
    at.text_input(key="h_text").set_value("no such run").run()
    assert [m for m in at.markdown if "Aucune analyse ne correspond aux filtres" in m.value]


def test_every_piece_of_information_is_within_three_clicks():
    from aegis import insights as ins
    assert all(ins.clicks(e) <= 3 for e in ins.INFO_MAP)
    pages = {e[2] for e in ins.INFO_MAP}
    assert {"queue", "review", "run", "overview", "quality", "evidence", "settings", "controls", "blind"} <= pages


def test_run_page_only_offers_to_upload_a_file(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "RUNS", tmp_path)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
    at.session_state["page"] = "run"
    at.run()
    assert not at.exception
    assert not [r for r in at.radio if r.label == "Quel fichier analyser ?"]  # no test / reference file choice any more
    start = next(b for b in at.button if b.label == "Lancer les six étapes")
    assert start.disabled  # nothing to analyse until a file is uploaded


def test_pipeline_reports_each_stage_as_it_advances(tmp_path):
    events = []
    pl.run_pipeline(ROOT / "data" / "test.csv", runs_root=tmp_path, progress=lambda stage, state: events.append((stage, state)))
    assert events == [(1, "running"), (1, "done"), (2, "running"), (2, "done"), (3, "running"), (3, "done"),
                      (4, "running"), (4, "done"), (5, "waiting"), (6, "running"), (6, "done")]


def test_pipeline_reports_a_failure_at_load(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("not,the,right,columns\n1,2,3,4\n", encoding="utf-8")
    events = []
    with pytest.raises(pl.RunStopped):
        pl.run_pipeline(bad, runs_root=tmp_path / "runs", progress=lambda stage, state: events.append((stage, state)))
    assert events == [(1, "running"), (1, "failed")]  # the later stages never started


def test_stage_cards_show_where_the_run_is():
    def screen(root):
        import sys
        sys.path.insert(0, root)
        import streamlit as st
        import ui
        st.session_state["lang"] = "Français"
        ui.steps({1: "done", 2: "running", 3: "failed", 5: "waiting"})
        ui.steps()  # no states: the plain cards of the start page

    at = AppTest.from_function(screen, args=(str(ROOT),)).run()
    assert not at.exception
    html = " ".join(m.value for m in at.markdown)
    for expected in ("step done", "step running", "step failed", "step waiting", "step todo", "Terminé", "En cours…", "Échec", "À vous : décider sur les alertes"):
        assert expected in html, expected
    assert html.count('class="step "') == 6  # the plain version carries no state


def test_control_owner_can_edit_thresholds_and_the_change_is_logged(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "RUNS", tmp_path)
    config_dir = tmp_path / "config"  # mirrors the real "<root>/config/profile.yaml" layout so the sibling "logs" folder resolves correctly
    config_dir.mkdir()
    profile_path = config_dir / "profile.yaml"
    profile_path.write_text((ROOT / "config" / "profile.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (config_dir / "profile_bis.yaml").write_text((ROOT / "config" / "profile_bis.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(pl, "PROFILE_PATH", profile_path)
    before = yaml.safe_load(profile_path.read_text(encoding="utf-8"))

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
    at.session_state["page"] = "settings"
    at.session_state["role"] = "Control owner"
    at.run()
    assert not at.exception
    # no name yet: the editing form is hidden behind a reminder, not shown
    assert not [n for n in at.number_input if str(n.key).startswith("th_")]
    at.sidebar.text_input(key="user").set_value("tester").run()
    assert not at.exception

    at.number_input(key="th_thresholds.unusual_change.threshold").set_value(4.0)
    at.text_area(key="threshold_reason").set_value("tightening after an audit finding")
    next(b for b in at.button if b.label == "Enregistrer les réglages").click().run()
    assert not at.exception

    after = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    assert after["thresholds"]["unusual_change"]["threshold"] == 4.0
    assert after["profile_version"] == "1.2" and before["profile_version"] == "1.1"  # bumped automatically
    assert after["thresholds"]["peer"]["threshold"] == before["thresholds"]["peer"]["threshold"]  # untouched fields survive

    log = tmp_path / "logs" / "threshold_changes.jsonl"
    entries = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert len(entries) == 1
    assert entries[0]["by"] == "tester" and entries[0]["reason"] == "tightening after an audit finding"
    assert entries[0]["profile_version_from"] == "1.1" and entries[0]["profile_version_to"] == "1.2"
    assert entries[0]["changes"] == [{"path": "thresholds.unusual_change.threshold", "old": 3.5, "new": 4.0}]


def test_threshold_edits_are_rejected_without_a_reason_or_with_a_bad_value(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "RUNS", tmp_path)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    profile_path = config_dir / "profile.yaml"
    profile_path.write_text((ROOT / "config" / "profile.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (config_dir / "profile_bis.yaml").write_text((ROOT / "config" / "profile_bis.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(pl, "PROFILE_PATH", profile_path)
    before = profile_path.read_text(encoding="utf-8")

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
    at.session_state["page"] = "settings"
    at.session_state["role"] = "Control owner"
    at.session_state["user"] = "tester"
    at.run()
    at.number_input(key="th_thresholds.unusual_change.threshold").set_value(4.0)
    next(b for b in at.button if b.label == "Enregistrer les réglages").click().run()
    assert not at.exception and at.error  # reason is required: nothing is saved
    assert profile_path.read_text(encoding="utf-8") == before

    at.text_area(key="threshold_reason").set_value("a reason")
    at.number_input(key="th_expected_rows").set_value(-5)
    next(b for b in at.button if b.label == "Enregistrer les réglages").click().run()
    assert not at.exception and at.error  # a negative row count is rejected before anything is written
    assert profile_path.read_text(encoding="utf-8") == before
