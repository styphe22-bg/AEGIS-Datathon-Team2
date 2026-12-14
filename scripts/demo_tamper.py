#!/usr/bin/env python3
"""Failure demo for the jury: change one file of a saved run and show that AEGIS detects it.

    python scripts/demo_tamper.py                 # works in a temporary folder
    python scripts/demo_tamper.py --runs-root runs  # keeps the runs, to show them in the app

Steps:
  1. Run the pipeline on data/test.csv and verify the evidence pack (all hashes match).
  2. Change one alert score in alerts.json, as someone editing a result by hand would.
  3. Verify again: the file is reported as modified (hash recorded vs hash computed).
  4. Try to replay the run: the replay is refused because the original was changed.
  5. Change the saved input data: a new evidence version blocks acceptance (input hash mismatch).
Nothing in data/ is touched; only the copy saved inside the demo run is changed.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from aegis import evidence as ev  # noqa: E402
from aegis import pipeline as pl  # noqa: E402
from aegis import replay as rp  # noqa: E402


def say(n, text):
    print(f"\n[{n}] {text}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs-root", default=None, help="where to write the demo run (default: temporary folder)")
    ap.add_argument("--input", default=str(ROOT / "data" / "test.csv"))
    a = ap.parse_args()
    runs_root = Path(a.runs_root) if a.runs_root else Path(tempfile.mkdtemp(prefix="aegis-demo-"))

    say(1, "Run the pipeline and verify the evidence pack")
    out = pl.run_pipeline(a.input, runs_root=runs_root, started_by="demo_tamper")
    v = ev.verify(out)
    print(f"    run {out.name}: {v['checked']} files checked, integrity OK = {v['ok']}")

    say(2, "Change one alert score by hand in alerts.json")
    data = json.loads((out / "alerts.json").read_text(encoding="utf-8"))
    alert = data["alerts"][0]
    before = alert["score"]
    alert["score"] = round(float(before) / 2, 4)
    (out / "alerts.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"    alert {alert['alert_id']}: score {before} -> {alert['score']}")

    say(3, "Verify again")
    v = ev.verify(out)
    print(f"    integrity OK = {v['ok']}")
    for m in v["modified"]:
        print(f"    MODIFIED {m['path']}\n      recorded {m['expected']}\n      computed {m['actual']}")

    say(4, "Try to replay the changed run")
    try:
        rp.replay(out, runner=lambda p: None)
        print("    replay accepted (unexpected)")
        return 1
    except RuntimeError:
        print("    replay REFUSED: the original run no longer matches its manifest")

    say(5, "Change the saved input data and build a new evidence version")
    src = json.loads((out / "input" / "source.json").read_text(encoding="utf-8"))
    with open(out / "input" / src["dataset_file"], "a", encoding="utf-8") as f:
        f.write("TAMPERED,,,,,,,2026-Q2,1\n")
    c = ev.build_evidence(out)
    print(f"    evidence v{c['version']}: status {c['status']}, acceptance blocked = {c['acceptance_blocked']}")
    for b in c["blockers"]:
        print(f"    BLOCKER {b['id']}: {b['detail']}")
    for g in c["evidence_gap_alerts"]:
        print(f"    AN08 {g['severity']} {g['alert_id']} (blocks acceptance: {g['acceptance_blocker']})")
    print(f"\n    The previous manifest stays in {out / 'evidence'} (v1 still shows the original hashes).")
    print(f"    Report: {c['report_path']}")
    ok = not v["ok"] and c["acceptance_blocked"]
    print("\nDEMO OK: every change was detected." if ok else "\nDEMO FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
