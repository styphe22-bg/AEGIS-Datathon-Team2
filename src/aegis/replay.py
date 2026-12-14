#!/usr/bin/env python3
"""Rejeu d'un run AEGIS et comparaison des résultats (brief §7.2).

1. Vérifie l'intégrité du run d'origine (SHA-256 du manifeste).
2. Relance run.py avec les MÊMES données, configuration et graine.
3. Compare les alertes : mêmes identifiants, mêmes codes motif / rang / sévérité,
   écarts de score sous une tolérance documentée.
4. Écrit replay_comparison.json dans le NOUVEAU run (l'original n'est jamais modifié),
   puis reconstruit les preuves du nouveau run.

Usage :
  PYTHONPATH=src python -m aegis.replay runs/RUN-001 --command "python run.py --input {input} --config {config} \\
      --controls {controls} --seed {seed} --run-id {run_id} --out {out_dir}" --runs-root runs

Variables disponibles dans --command : {input} {config} {controls} {seed} {run_id}
{out_dir} {original_run_dir} {original_run_id}.

HYPOTHÈSE : run.py accepte ces paramètres (à caler avec Stephen) et écrit le run dans
{out_dir}. Si l'identifiant d'alerte contient l'identifiant du run, celui-ci est
neutralisé avant comparaison.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Callable

from . import evidence as ev

# Tolérance par défaut sur les scores : 1e-9 en absolu. Les méthodes sont
# déterministes (graine fixée), donc tout écart au-delà signale un problème.
DEFAULT_TOLERANCE = 1e-9


def _alerts(run_dir: Path, checklist: dict) -> list[dict]:
    p = run_dir / checklist["files"]["alerts"]
    data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    return data.get("alerts", []) if isinstance(data, dict) else data


def _norm_id(alert_id: str, run_id: str) -> str:
    return str(alert_id).replace(run_id, "{RUN}") if run_id else str(alert_id)


def compare_runs(original_dir: Path | str, replay_dir: Path | str,
                 tolerance: float = DEFAULT_TOLERANCE, checklist: dict | None = None) -> dict:
    original_dir, replay_dir = Path(original_dir), Path(replay_dir)
    checklist = checklist or ev.load_checklist()
    o_run = json.loads((original_dir / checklist["files"]["run"]).read_text(encoding="utf-8"))
    r_run = json.loads((replay_dir / checklist["files"]["run"]).read_text(encoding="utf-8"))
    o_id, r_id = o_run.get("run_id", original_dir.name), r_run.get("run_id", replay_dir.name)
    o = {_norm_id(a["alert_id"], o_id): a for a in _alerts(original_dir, checklist)}
    r = {_norm_id(a["alert_id"], r_id): a for a in _alerts(replay_dir, checklist)}

    common = sorted(set(o) & set(r))
    diffs, field_mismatch, max_diff = [], [], 0.0
    for k in common:
        so, sr = o[k].get("score"), r[k].get("score")
        if isinstance(so, (int, float)) and isinstance(sr, (int, float)):
            d = abs(float(so) - float(sr))
            max_diff = max(max_diff, d)
            if d > tolerance:
                diffs.append({"alert_id": k, "original": so, "replay": sr, "diff": d})
        elif so != sr:
            diffs.append({"alert_id": k, "original": so, "replay": sr, "diff": None})
        for f in ("reason_code", "rank", "severity", "method", "period", "series_id"):
            if o[k].get(f) != r[k].get(f):
                field_mismatch.append({"alert_id": k, "field": f, "original": o[k].get(f), "replay": r[k].get(f)})

    def _sha(d: Path) -> str | None:
        src = ev.load_file(d / checklist["files"]["source"]) if (d / checklist["files"]["source"]).exists() else {}
        return src.get("dataset_sha256") if isinstance(src, dict) else None

    o_sha, r_sha = _sha(original_dir), _sha(replay_dir)
    only_o, only_r = sorted(set(o) - set(r)), sorted(set(r) - set(o))
    identical = not only_o and not only_r and not diffs and not field_mismatch and o_sha == r_sha
    return {
        "compared_at": ev.now_iso(),
        "original_run_id": o_id,
        "replay_run_id": r_id,
        "original_dataset_sha256": o_sha,
        "replay_dataset_sha256": r_sha,
        "same_input": o_sha == r_sha,
        "original_alert_count": len(o),
        "replay_alert_count": len(r),
        "matched": len(common),
        "only_in_original": only_o,
        "only_in_replay": only_r,
        "tolerance": tolerance,
        "tolerance_note": "Écart absolu maximal accepté sur le score ; méthodes déterministes à graine fixée.",
        "max_score_diff": max_diff,
        "score_differences": diffs,
        "field_mismatches": field_mismatch,
        "identical": identical,
    }


def replay(original_dir: Path | str, command: str | None = None, runs_root: Path | str | None = None,
           tolerance: float = DEFAULT_TOLERANCE, new_run_id: str | None = None,
           runner: Callable[[dict], None] | None = None, cwd: Path | str | None = None,
           build: bool = True) -> dict:
    """Relance un run et compare. `runner` (fonction) remplace `command` si fourni."""
    original_dir = Path(original_dir).resolve()
    checklist = ev.load_checklist()
    integrity = ev.verify(original_dir)
    if not integrity["ok"]:
        raise RuntimeError(f"Run d'origine modifié depuis son manifeste : {integrity}")

    run = json.loads((original_dir / checklist["files"]["run"]).read_text(encoding="utf-8"))
    source = ev.load_file(original_dir / checklist["files"]["source"])
    cfg = ev.load_file(original_dir / checklist["files"]["config"]) or {}
    model = ev.load_file(original_dir / checklist["files"]["model"]) if (original_dir / checklist["files"]["model"]).exists() else {}
    o_id = run.get("run_id", original_dir.name)
    new_run_id = new_run_id or f"{o_id}-REPLAY-{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%S}"
    runs_root = Path(runs_root) if runs_root else original_dir.parent
    out_dir = (runs_root / new_run_id).resolve()

    seed = run.get("random_seed", cfg.get("random_seed") if isinstance(cfg, dict) else None)
    if seed is None and isinstance(model, dict):
        seed = model.get("random_seed")
    params = {
        "input": str((original_dir / checklist["files"]["source"]).parent / source["dataset_file"]),
        "config": str(original_dir / checklist["files"]["config"]),
        "controls": str(original_dir / checklist["files"]["controls"]),
        "seed": "" if seed is None else str(seed),
        "run_id": new_run_id,
        "out_dir": str(out_dir),
        "original_run_dir": str(original_dir),
        "original_run_id": o_id,
    }
    if runner is not None:
        runner(params)
    elif command:
        subprocess.run(shlex.split(command.format(**params)), check=True, cwd=cwd)
    else:
        raise ValueError("Donner --command ou runner")

    # Marque le nouveau run comme rejeu (ajout d'un champ, sans toucher à l'original).
    rp = out_dir / checklist["files"]["run"]
    new_run = json.loads(rp.read_text(encoding="utf-8"))
    if not new_run.get("replay_of"):
        new_run["replay_of"] = o_id
        ev.write_json(rp, new_run)

    comparison = compare_runs(original_dir, out_dir, tolerance, checklist)
    comparison["original_manifest_verified"] = True
    ev.write_json(out_dir / checklist["files"]["replay_comparison"], comparison)
    if build:
        comparison["evidence"] = {k: v for k, v in ev.build_evidence(out_dir).items() if k != "items"}
    comparison["replay_dir"] = str(out_dir)
    return comparison


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Rejouer un run AEGIS et comparer")
    ap.add_argument("original_run_dir")
    ap.add_argument("--command", required=False, help="commande run.py avec {input} {config} ...")
    ap.add_argument("--runs-root", default=None)
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    ap.add_argument("--compare-only", metavar="REPLAY_DIR", help="comparer deux runs déjà faits")
    a = ap.parse_args(argv)
    if a.compare_only:
        res = compare_runs(a.original_run_dir, a.compare_only, a.tolerance)
    else:
        res = replay(a.original_run_dir, a.command, a.runs_root, a.tolerance, a.run_id)
    print(json.dumps({k: v for k, v in res.items() if k != "evidence"}, indent=2, ensure_ascii=False))
    print("IDENTIQUE" if res["identical"] else "ÉCARTS DÉTECTÉS")
    return 0 if res["identical"] else 1


if __name__ == "__main__":
    sys.exit(main())
