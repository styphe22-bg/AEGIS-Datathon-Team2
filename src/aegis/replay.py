#!/usr/bin/env python3
"""Replay an AEGIS run and compare the results (brief section 7.2).

1. Check the integrity of the original run (SHA-256 against its manifest).
2. Run run.py again with the SAME data, configuration and seed.
3. Compare alerts: same IDs, same reason code / rank / severity, score differences
   within a documented tolerance.
4. Write replay_comparison.json in the NEW run (the original is never changed),
   then build the evidence of the new run.

Usage:
  PYTHONPATH=src python -m aegis.replay runs/RUN-001 --command "python run.py --input {input} --config {config} \\
      --controls {controls} --seed {seed} --run-id {run_id} --out {out_dir}" --runs-root runs

Placeholders in --command: {input} {config} {controls} {seed} {run_id} {out_dir}
{original_run_dir} {original_run_id}. If an alert ID contains the run ID, the run ID is
neutralised before comparison.

Score tolerance, in this order: --tolerance if given; otherwise parameter score_tolerance of
control EV-04 in the run's saved catalogue (config/controls.yaml, Emira's catalogue, currently
1e-6); otherwise DEFAULT_TOLERANCE (1e-6). Scores are stored rounded to 4 decimals by
detect.py and the methods are deterministic, so a replay on the same versions gives a
difference of 0; 1e-6 only absorbs floating-point noise across machines.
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

# Same value as control EV-04 in the catalogue (score_tolerance: 1.0e-06). Used only when the
# run's saved catalogue does not give one.
DEFAULT_TOLERANCE = 1e-6
TOLERANCE_CONTROL_ID = "EV-04"


def catalogue_tolerance(run_dir: Path | str, checklist: dict | None = None) -> tuple[float, str]:
    """Return (tolerance, source) read from EV-04 in the run's saved control catalogue."""
    checklist = checklist or ev.load_checklist()
    p = Path(run_dir) / checklist["files"]["controls"]
    try:
        cat = ev.load_file(p) if p.exists() else None
        for c in (cat or {}).get("controls", []) if isinstance(cat, dict) else []:
            if c.get("control_id") == TOLERANCE_CONTROL_ID:
                value = (c.get("parameters") or {}).get("score_tolerance")
                if value is not None:
                    return float(value), f"{TOLERANCE_CONTROL_ID} score_tolerance in {checklist['files']['controls']}"
    except Exception:
        pass
    return DEFAULT_TOLERANCE, "default (replay.DEFAULT_TOLERANCE), not found in the catalogue"


def _alerts(run_dir: Path, checklist: dict) -> list[dict]:
    p = run_dir / checklist["files"]["alerts"]
    data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    return data.get("alerts", []) if isinstance(data, dict) else data


def _norm_id(alert_id: str, run_id: str) -> str:
    return str(alert_id).replace(run_id, "{RUN}") if run_id else str(alert_id)


def compare_runs(original_dir: Path | str, replay_dir: Path | str,
                 tolerance: float | None = None, checklist: dict | None = None) -> dict:
    original_dir, replay_dir = Path(original_dir), Path(replay_dir)
    checklist = checklist or ev.load_checklist()
    if tolerance is None:
        tolerance, tol_source = catalogue_tolerance(original_dir, checklist)
    else:
        tol_source = "given explicitly"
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
        "tolerance_source": tol_source,
        "tolerance_note": "Largest accepted absolute score difference; methods are deterministic with a fixed seed.",
        "max_score_diff": max_diff,
        "score_differences": diffs,
        "field_mismatches": field_mismatch,
        "identical": identical,
    }


def replay(original_dir: Path | str, command: str | None = None, runs_root: Path | str | None = None,
           tolerance: float | None = None, new_run_id: str | None = None,
           runner: Callable[[dict], None] | None = None, cwd: Path | str | None = None,
           build: bool = True) -> dict:
    """Run again and compare. `runner` (a function) replaces `command` when given."""
    original_dir = Path(original_dir).resolve()
    checklist = ev.load_checklist()
    integrity = ev.verify(original_dir)
    if not integrity["ok"]:
        raise RuntimeError(f"Original run changed since its manifest, replay refused: {integrity}")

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
        raise ValueError("Give --command or runner")

    # Mark the new run as a replay (adds one field; the original is not touched).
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
    ap = argparse.ArgumentParser(description="Replay an AEGIS run and compare")
    ap.add_argument("original_run_dir")
    ap.add_argument("--command", required=False, help="run.py command with {input} {config} ...")
    ap.add_argument("--runs-root", default=None)
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--tolerance", type=float, default=None,
                    help="default: EV-04 score_tolerance from the run's catalogue")
    ap.add_argument("--compare-only", metavar="REPLAY_DIR", help="compare two existing runs")
    a = ap.parse_args(argv)
    if a.compare_only:
        res = compare_runs(a.original_run_dir, a.compare_only, a.tolerance)
    else:
        res = replay(a.original_run_dir, a.command, a.runs_root, a.tolerance, a.run_id)
    print(json.dumps({k: v for k, v in res.items() if k != "evidence"}, indent=2, ensure_ascii=False))
    print("IDENTICAL" if res["identical"] else "DIFFERENCES FOUND")
    return 0 if res["identical"] else 1


if __name__ == "__main__":
    sys.exit(main())
