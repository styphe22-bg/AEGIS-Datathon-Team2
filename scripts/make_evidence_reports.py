#!/usr/bin/env python3
"""Build the two evidence reports required for the submission (brief section 6):
one run on the reference dataset and one on the test dataset.

    python scripts/make_evidence_reports.py            # uses data/reference.csv and data/test.csv
    python scripts/make_evidence_reports.py --reference data/processed/reference.csv --test data/processed/test.csv

Each run is saved under runs/ as usual; its report, completeness and manifest are copied to
docs/evidence_reports/<dataset>/ for the submission. Run it again once the team's own BIS data
replaces the prototype data, then commit the new folder.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from aegis import pipeline as pl  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the reference and test evidence reports")
    ap.add_argument("--reference", default=str(ROOT / "data" / "reference.csv"))
    ap.add_argument("--test", default=str(ROOT / "data" / "test.csv"))
    ap.add_argument("--dest", default=str(ROOT / "docs" / "evidence_reports"))
    ap.add_argument("--runs-root", default=str(pl.RUNS))
    a = ap.parse_args()
    summary = {}
    for role, path in (("reference", a.reference), ("test", a.test)):
        out = pl.run_pipeline(path, runs_root=Path(a.runs_root), started_by="make_evidence_reports")
        comp = pl.load_run(out)["completeness"]
        dest = Path(a.dest) / role
        dest.mkdir(parents=True, exist_ok=True)
        v = comp["version"]
        for rel in (f"evidence/report_v{v}.html", f"evidence/completeness_v{v}.json",
                    f"evidence/evidence_gap_alerts_v{v}.json", "manifest.json"):
            shutil.copy2(out / rel, dest / Path(rel).name)
        summary[role] = {"run_id": out.name, "dataset": Path(path).name, "percent": comp["percent"],
                         "status": comp["status"], "acceptance_blocked": comp["acceptance_blocked"],
                         "alerts": comp["alert_reason_coverage"]["alerts"]}
        print(f"{role}: {out.name} - {comp['percent']} % ({comp['status']}) -> {dest}")
    (Path(a.dest) / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
