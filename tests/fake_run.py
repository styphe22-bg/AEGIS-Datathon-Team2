#!/usr/bin/env python3
"""Faux run.py, déterministe, qui écrit un dossier de run au format attendu par
le module de preuves. Sert aux tests et de MODÈLE pour le vrai run.py.

  python tests/fake_run.py --input data.csv --config config.yaml --controls controls.yaml \
      --seed 42 --run-id RUN-TEST-001 --out runs/RUN-TEST-001
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import random
import shutil
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))
from aegis import evidence as ev  # noqa: E402

COLUMNS = ["series_id", "dataset", "bis_series_key", "country", "country_name",
           "measure", "unit", "period", "value"]


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def make_sample_csv(path: Path) -> Path:
    """Petite série inventée : 2 pays, 12 trimestres, un pic et un doublon."""
    rows = []
    for country, base in (("FR", 100.0), ("DE", 80.0)):
        for i in range(12):
            y, q = 2021 + i // 4, i % 4 + 1
            v = base + i * 0.5
            if country == "FR" and i == 7:
                v = base * 3  # pic
            rows.append({"series_id": f"CRED_{country}", "dataset": "WS_TC", "bis_series_key": f"Q.{country}.P.A.M.770.A",
                         "country": country, "country_name": {"FR": "France", "DE": "Germany"}[country],
                         "measure": "credit_to_gdp", "unit": "pct_gdp", "period": f"{y}-Q{q}", "value": f"{v:.2f}"})
    rows.append(dict(rows[3]))  # doublon
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return path


def run(input_csv: Path, config: Path, controls: Path, seed: int, run_id: str, out: Path,
        reviews: list[dict] | None = None) -> Path:
    started = now()
    out.mkdir(parents=True, exist_ok=False)
    ev.capture_environment(out, packages=["pyyaml", "pandas", "numpy", "streamlit", "pytest"])
    steps = []

    # 1. Chargement
    (out / "input").mkdir()
    shutil.copy2(input_csv, out / "input" / input_csv.name)
    with open(input_csv, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    ev.write_json(out / "input" / "source.json", {
        "source_url": "https://data.bis.org/topics/CREDIT_GAPS/data",  # exemple
        "download_date": "2026-12-14",
        "source_file_name": "WS_TC_csv_flat.csv",
        "source_sha256": hashlib.sha256(b"exemple").hexdigest(),
        "dataset_file": input_csv.name,
        "dataset_sha256": ev.sha256_file(input_csv),
        "dataset_role": "test",
        "schema_version": "reference.csv v1",
        "structure_checks": {"required_columns": "pass", "types": "pass", "row_count": len(rows)},
    })
    steps.append({"step": "load", "status": "success", "started_at": started, "ended_at": now(),
                  "row_count": len(rows), "warnings": [], "failures": []})

    # 2. Qualité
    keys = [(r["series_id"], r["period"]) for r in rows]
    dups = len(keys) - len(set(keys))
    (out / "quality").mkdir()
    ev.write_json(out / "quality" / "checks.json", {"checks": [
        {"control_id": "DQ-01", "name": "Doublons", "status": "fail" if dups else "pass",
         "severity": "High", "affected_count": dups},
        {"control_id": "DQ-02", "name": "Valeurs manquantes", "status": "pass",
         "severity": "High", "affected_count": 0},
    ]})
    steps.append({"step": "quality", "status": "success", "started_at": now(), "ended_at": now(),
                  "row_count": len(rows), "warnings": [], "failures": []})

    # 3. Détection (médiane / MAD) + règle doublon
    cfg = ev.load_file(config)
    thr = cfg["thresholds"]["mad_z"]
    rng = random.Random(seed)
    alerts = []
    by_series: dict[str, list[dict]] = {}
    for r in rows:
        by_series.setdefault(r["series_id"], []).append(r)
    for sid, rs in sorted(by_series.items()):
        vals = [float(r["value"]) for r in rs]
        med = statistics.median(vals)
        mad = statistics.median(abs(v - med) for v in vals) or 1e-9
        for r in rs:
            z = round(abs(float(r["value"]) - med) / (1.4826 * mad), 6)
            if z > thr:
                alerts.append({"series_id": sid, "country": r["country"], "period": r["period"],
                               "value": float(r["value"]), "method": "M2_MEDIAN_MAD", "score": z,
                               "threshold": thr, "severity": "High" if z > 2 * thr else "Medium",
                               "reason_code": "POINT_SPIKE",
                               "observations": {"median": med, "mad": mad, "n_periods": len(vals)}})
    seen = set()
    for r in rows:
        k = (r["series_id"], r["period"])
        if k in seen:
            alerts.append({"series_id": r["series_id"], "country": r["country"], "period": r["period"],
                           "value": float(r["value"]), "method": "M1_RULES", "score": 1, "threshold": 1,
                           "severity": "High", "reason_code": "DUPLICATE",
                           "observations": {"duplicate_key": list(k)}})
        seen.add(k)
    _ = rng.random()  # le processus aléatoire (factice) utilise la graine
    alerts.sort(key=lambda a: (-a["score"], a["series_id"], a["period"]))
    for i, a in enumerate(alerts, 1):
        a["rank"] = i
        # Identifiant SANS l'identifiant du run : stable d'un run à l'autre.
        a["alert_id"] = f"{a['reason_code']}-{a['series_id']}-{a['period']}"
    steps.append({"step": "detect", "status": "success", "started_at": now(), "ended_at": now(),
                  "row_count": len(rows), "warnings": [], "failures": []})

    # 4. Explication
    for a in alerts:
        a["explanation"] = (f"La valeur {a['value']} de {a['country']} en {a['period']} a un score de "
                            f"{a['score']}, au-dessus de la limite {a['threshold']}. "
                            "C'est un point à examiner, pas une erreur prouvée.")
        a["status"] = "New"
    ev.write_json(out / "alerts.json", {"run_id": run_id, "alerts": alerts})
    steps.append({"step": "explain", "status": "success", "started_at": now(), "ended_at": now(),
                  "row_count": len(alerts), "warnings": [], "failures": []})

    # 5. Revue (journal en ajout seul)
    with open(out / "reviews.jsonl", "w", encoding="utf-8") as f:
        for rv in reviews or []:
            f.write(json.dumps(rv, ensure_ascii=False) + "\n")
    steps.append({"step": "review", "status": "success", "started_at": now(), "ended_at": now(),
                  "row_count": len(reviews or []), "warnings": [], "failures": []})

    # Configuration, modèle, journal, identité
    (out / "config").mkdir()
    shutil.copy2(config, out / "config" / "config.yaml")
    shutil.copy2(controls, out / "config" / "controls.yaml")
    ev.write_json(out / "model.json", {"code_version": "git:abc1234", "random_seed": seed, "methods": [
        {"method_id": "M1_RULES", "name": "Règles prédéfinies", "version": "1.0", "settings": {"duplicates": True},
         "training_period": "n/a (règles)", "uses_random": False},
        {"method_id": "M2_MEDIAN_MAD", "name": "Médiane et MAD", "version": "1.0", "settings": {"mad_z": thr},
         "training_period": "toutes les périodes de la série", "uses_random": False},
        {"method_id": "M3_ISOFOREST", "name": "Isolation Forest", "version": "1.0", "settings": {"n_estimators": 100},
         "training_period": "2021-Q1 à 2023-Q4", "uses_random": True, "random_seed": seed},
    ]})
    (out / "logs").mkdir()
    with open(out / "logs" / "steps.jsonl", "w", encoding="utf-8") as f:
        for s in steps:
            f.write(json.dumps(s) + "\n")
    ev.write_json(out / "run.json", {
        "run_id": run_id, "started_at": started, "ended_at": now(), "started_by": "pytest",
        "dataset_role": "test", "random_seed": seed,
        "command": f"python tests/fake_run.py --input {input_csv.name} --config config.yaml "
                   f"--controls controls.yaml --seed {seed} --run-id <id> --out runs/<id>",
    })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--controls", required=True)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    run(Path(a.input), Path(a.config), Path(a.controls), a.seed, a.run_id, Path(a.out))


if __name__ == "__main__":
    main()
