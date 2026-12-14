"""Tests du module de preuves sur un faux run. Lancer : python -m pytest -q"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import fake_run  # noqa: E402
from aegis import evidence as ev  # noqa: E402
from aegis import replay as rp  # noqa: E402

CONFIG = "controls_version: '1.0'\nthresholds: {mad_z: 3.5}\ncountries: [FR, DE]\nseries: [CRED_FR, CRED_DE]\n"
CONTROLS = "version: '1.0'\ncontrols:\n  - {id: DQ-01, name: Doublons}\n"


@pytest.fixture
def inputs(tmp_path):
    data = fake_run.make_sample_csv(tmp_path / "in" / "test.csv")
    (tmp_path / "in" / "config.yaml").write_text(CONFIG)
    (tmp_path / "in" / "controls.yaml").write_text(CONTROLS)
    return data, tmp_path / "in" / "config.yaml", tmp_path / "in" / "controls.yaml"


def make_run(tmp_path, inputs, run_id="RUN-T-001", reviews=None):
    d, c, k = inputs
    return fake_run.run(d, c, k, 42, run_id, tmp_path / "runs" / run_id, reviews=reviews)


def reviews_for(run_dir):
    alerts = json.loads((run_dir / "alerts.json").read_text())["alerts"]
    out = []
    for a in alerts:
        out.append({"alert_id": a["alert_id"], "status": "Confirmed anomaly", "reviewer_id": "basma",
                    "decided_at": "2026-12-14T15:00:00Z", "reason": "Valeur triplée", "action": "Corriger la source"})
    return out


def test_sha256_known_value(tmp_path):
    p = tmp_path / "a.txt"
    p.write_bytes(b"abc")
    assert ev.sha256_file(p) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_full_run_is_complete(tmp_path, inputs):
    run = make_run(tmp_path, inputs)
    # 2e run avec revues de toutes les alertes
    run2 = make_run(tmp_path, inputs, "RUN-T-002")
    with open(run2 / "reviews.jsonl", "a") as f:
        for r in reviews_for(run2):
            f.write(json.dumps(r) + "\n")
    for d in (run, run2):
        c = ev.build_evidence(d)
        assert c["missing"] == [], c["missing"]
        assert c["percent"] == 100.0
        assert c["status"] == "complete"
        assert not c["acceptance_blocked"]
        assert c["alert_reason_coverage"]["percent"] == 100.0
        assert (d / "manifest.json").exists()
        assert (d / "evidence" / "report_v1.html").read_text().startswith("<!DOCTYPE html>")


def test_new_alerts_exclude_review_fields(tmp_path, inputs):
    c = ev.build_evidence(make_run(tmp_path, inputs))
    ex = [e for e in c["excluded"] if e["id"].startswith("REVIEW.")]
    assert ex and all("New" in e["reason"] for e in ex)
    # graine exclue seulement pour les méthodes sans aléatoire
    seeds = {i["id"]: i["status"] for i in c["items"] if i["id"].startswith("METHOD.random_seed")}
    assert seeds["METHOD.random_seed[M3_ISOFOREST]"] == "complete"
    assert seeds["METHOD.random_seed[M1_RULES]"] == "excluded"


def test_missing_review_field_is_reported_per_alert(tmp_path, inputs):
    run = make_run(tmp_path, inputs)
    revs = reviews_for(run)
    del revs[0]["reviewer_id"]
    with open(run / "reviews.jsonl", "a") as f:
        for r in revs:
            f.write(json.dumps(r) + "\n")
    c = ev.build_evidence(run)
    ids = [m["id"] for m in c["missing"]]
    assert ids == [f"REVIEW.reviewer_id[{revs[0]['alert_id']}]"]
    assert c["status"] == "incomplete"  # incomplet même au-dessus de 95 %
    assert c["meets_threshold"]
    gaps = json.loads((run / "evidence" / "evidence_gap_alerts_v1.json").read_text())
    assert gaps[0]["reason_code"] == "EVIDENCE_GAP" and gaps[0]["severity"] == "High"


def test_deferred_requires_follow_up(tmp_path, inputs):
    run = make_run(tmp_path, inputs)
    aid = json.loads((run / "alerts.json").read_text())["alerts"][0]["alert_id"]
    (run / "reviews.jsonl").write_text(json.dumps({"alert_id": aid, "status": "deferred", "reviewer": "leo",
                                                   "decision_time": "2026-12-14T16:00:00Z", "motif": "attente SG"}) + "\n")
    c = ev.build_evidence(run)
    ids = {m["id"] for m in c["missing"]}
    assert ids == {f"REVIEW.{f}[{aid}]" for f in ("info_needed", "follow_up_owner", "target_review_date")}


def test_missing_input_blocks_acceptance(tmp_path, inputs):
    run = make_run(tmp_path, inputs)
    (run / "input" / "test.csv").unlink()
    (run / "environment.json").unlink()
    c = ev.build_evidence(run)
    blocked = {b["id"] for b in c["blockers"]}
    assert {"INPUT.dataset_file", "INPUT.dataset_sha256"} <= blocked
    assert c["acceptance_blocked"]
    # environnement recréé à l'étape preuves, avec un avertissement
    assert c["warnings"] and (run / "environment.json").exists()


def test_tampered_input_hash(tmp_path, inputs):
    run = make_run(tmp_path, inputs)
    with open(run / "input" / "test.csv", "a") as f:
        f.write("x\n")
    c = ev.build_evidence(run)
    assert "INPUT.dataset_sha256" in {b["id"] for b in c["blockers"]}


def test_explanation_over_80_words(tmp_path, inputs):
    run = make_run(tmp_path, inputs)
    data = json.loads((run / "alerts.json").read_text())
    data["alerts"][0]["explanation"] = "mot " * 81
    data["alerts"][1]["reason_code"] = ""
    (run / "alerts.json").write_text(json.dumps(data))
    c = ev.build_evidence(run)
    ids = {m["id"] for m in c["missing"]}
    assert f"ALERT.explanation[{data['alerts'][0]['alert_id']}]" in ids
    assert f"ALERT.reason_code[{data['alerts'][1]['alert_id']}]" in ids
    assert c["alert_reason_coverage"]["percent"] < 100


def test_zero_alerts_is_valid(tmp_path, inputs):
    run = make_run(tmp_path, inputs)
    (run / "alerts.json").write_text(json.dumps({"alerts": []}))
    c = ev.build_evidence(run)
    assert c["missing"] == []
    summary = json.loads((run / "evidence" / "summary_v1.json").read_text())
    assert summary["alert_count"] == 0


def test_verify_detects_change_and_versions_are_kept(tmp_path, inputs):
    run = make_run(tmp_path, inputs)
    ev.build_evidence(run)
    assert ev.verify(run)["ok"]
    with open(run / "reviews.jsonl", "a") as f:
        f.write(json.dumps({"alert_id": "x", "status": "New"}) + "\n")
    r = ev.verify(run)
    assert not r["ok"] and r["modified"][0]["path"] == "reviews.jsonl"
    c2 = ev.build_evidence(run)  # nouvelle version, l'ancienne est conservée
    assert c2["version"] == 2
    assert (run / "evidence" / "manifest_v1.json").exists()
    assert ev.verify(run)["ok"]


def test_replay_identical(tmp_path, inputs):
    run = make_run(tmp_path, inputs)
    ev.build_evidence(run)

    def runner(p):
        fake_run.run(Path(p["input"]), Path(p["config"]), Path(p["controls"]), int(p["seed"]),
                     p["run_id"], Path(p["out_dir"]))

    res = rp.replay(run, runner=runner, new_run_id="RUN-T-001-R1")
    assert res["identical"], res
    assert res["matched"] == res["original_alert_count"] > 0
    new = Path(res["replay_dir"])
    assert json.loads((new / "run.json").read_text())["replay_of"] == "RUN-T-001"
    assert res["evidence"]["missing"] == []
    comp_items = json.loads((new / "evidence" / "completeness_v1.json").read_text())["items"]
    assert {i["id"]: i["status"] for i in comp_items}["REPRO.comparison"] == "complete"
    assert ev.verify(run)["ok"]  # l'original n'a pas bougé


def test_replay_detects_difference(tmp_path, inputs):
    run = make_run(tmp_path, inputs)
    other = make_run(tmp_path, inputs, "RUN-T-009")
    data = json.loads((other / "alerts.json").read_text())
    data["alerts"][0]["score"] += 0.5
    data["alerts"].pop()
    (other / "alerts.json").write_text(json.dumps(data))
    res = rp.compare_runs(run, other)
    assert not res["identical"]
    assert res["score_differences"] and res["only_in_original"]


def test_replay_refuses_tampered_original(tmp_path, inputs):
    run = make_run(tmp_path, inputs)
    ev.build_evidence(run)
    (run / "config" / "config.yaml").write_text(CONFIG.replace("3.5", "2.0"))
    with pytest.raises(RuntimeError):
        rp.replay(run, runner=lambda p: None)


def test_removed_evidence_file_raises_an08(tmp_path, inputs):
    """Acceptance test de tests/README.md : retirer un fichier de preuve -> AN08."""
    run = make_run(tmp_path, inputs)
    (run / "model.json").unlink()
    c = ev.build_evidence(run)
    gaps = json.loads((run / "evidence" / "evidence_gap_alerts_v1.json").read_text())
    assert c["status"] == "incomplete"
    assert any(g["anomaly_type"] == "AN08" and g["component"] == "Model evidence" for g in gaps)
