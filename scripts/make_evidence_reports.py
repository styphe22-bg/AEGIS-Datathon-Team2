#!/usr/bin/env python3
"""Build the two evidence reports required for the submission (brief section 6):
one run on the reference dataset and one on the test dataset.

    # New runs on the team's BIS data (default files and BIS profile):
    python scripts/make_evidence_reports.py

    # Or package runs already reviewed in the app (recommended for the final submission,
    # so the reports show reviewer decisions and business comments):
    python scripts/make_evidence_reports.py --reference-run runs/RUN-... --test-run runs/RUN-...

For each dataset the report, completeness, AN08 alerts and manifest are copied to
docs/evidence_reports/<reference|test>/, with a summary.json at the top.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from aegis import evidence as ev  # noqa: E402
from aegis import pipeline as pl  # noqa: E402

DEFAULTS = {
    "reference": ROOT / "data" / "reference" / "bis_reference_6countries.csv",
    "test": ROOT / "data" / "test" / "bis_test_6countries.csv",
}
BIS_PROFILE = ROOT / "config" / "profile_bis.yaml"


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the reference and test evidence reports")
    ap.add_argument("--reference", default=str(DEFAULTS["reference"]), help="reference CSV (new run)")
    ap.add_argument("--test", default=str(DEFAULTS["test"]), help="test CSV (new run)")
    ap.add_argument("--profile", default=str(BIS_PROFILE), help="detection profile for new runs")
    ap.add_argument("--reference-run", help="existing run folder to package instead of a new run")
    ap.add_argument("--test-run", help="existing run folder to package instead of a new run")
    ap.add_argument("--dest", default=str(ROOT / "docs" / "evidence_reports"))
    ap.add_argument("--runs-root", default=str(pl.RUNS))
    a = ap.parse_args()
    summary = {}
    for role, path, existing in (("reference", a.reference, a.reference_run), ("test", a.test, a.test_run)):
        if existing:
            out = Path(existing)
            if not ev.verify(out)["ok"]:
                print(f"{role}: {out.name} no longer matches its manifest, not packaged", file=sys.stderr)
                return 1
        else:
            out = pl.run_pipeline(path, profile_path=a.profile, runs_root=Path(a.runs_root),
                                  started_by="make_evidence_reports")
        r = pl.load_run(out)
        comp = r["completeness"]
        dest = Path(a.dest) / role
        if dest.exists():
            shutil.rmtree(dest)  # only the copied report folder, never a run
        dest.mkdir(parents=True)
        v = comp["version"]
        for rel in (f"evidence/report_v{v}.html", f"evidence/completeness_v{v}.json",
                    f"evidence/evidence_gap_alerts_v{v}.json", f"evidence/summary_v{v}.json", "manifest.json"):
            shutil.copy2(out / rel, dest / Path(rel).name.replace(f"_v{v}", ""))
        reviewed = sum(1 for x in r["alerts"] if x["status"] != "New")
        summary[role] = {"run_id": out.name, "dataset": r["source"].get("dataset_file"),
                         "dataset_sha256": r["source"].get("dataset_sha256"), "evidence_version": v,
                         "percent": comp["percent"], "status": comp["status"],
                         "acceptance_blocked": comp["acceptance_blocked"],
                         "alerts": len(r["alerts"]), "alerts_reviewed": reviewed,
                         "retention_until": comp.get("retention", {}).get("retain_until")}
        print(f"{role}: {out.name} - {comp['percent']} % ({comp['status']}), "
              f"{len(r['alerts'])} alerts, {reviewed} reviewed -> {dest}")
    (Path(a.dest) / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
