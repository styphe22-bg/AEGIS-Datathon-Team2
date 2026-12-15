"""Generate controls_catalogue.csv and CONTROL_MAPPING.md from controls.yaml (single source of truth).

Usage: python scripts/export_catalogue.py [controls.yaml] [--out-dir .]
"""
import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from validators import ConfigError, load_catalogue  # noqa: E402

COLS = ["control_id", "name", "layer", "stage", "type", "active", "objective", "datasets", "fields", "rule_logic",
        "parameters", "parameters_source", "severity", "frequency", "reason_code", "score", "rationale", "owner", "reviewer_role",
        "expected_output", "evidence", "failure_handling", "resolution_action", "version", "effective_date",
        "source", "provenance", "validation_status", "last_updated", "change_reason", "implementation"]


def cell(v):
    return json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else ("" if v is None else v)


def export(catalogue: dict, out_dir: Path) -> None:
    with open(out_dir / "controls_catalogue.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(COLS)
        for c in catalogue["controls"]:
            w.writerow([cell(c.get(k)) for k in COLS])
    lines = [f"# Control mapping - {catalogue['catalogue_version']}", "",
             "Generated from controls.yaml by scripts/export_catalogue.py. Do not edit by hand.", "",
             "| Control | Name | Source | Implementation | Module | Owner | Test | Evidence produced | Validation |",
             "|---|---|---|---|---|---|---|---|---|"]
    for c in catalogue["controls"]:
        i = c.get("implementation") or {}
        lines.append(f"| {c['control_id']} | {c['name']} | {c['source']} | {i.get('status') or ''} | {i.get('module') or ''} | "
                     f"{i.get('owner') or ''} | {i.get('test') or ''} | {c['evidence']} | {c['validation_status']} |")
    n = len(catalogue["controls"])
    run = sum(1 for c in catalogue["controls"] if c.get("active"))
    done = sum(1 for c in catalogue["controls"] if (c.get("implementation") or {}).get("status") == "implemented and tested")
    lines += ["", f"Referenced: {n} controls. Active for BIS data: {run}. Implemented and tested so far: {done}.", ""]
    if catalogue.get("open_decisions"):
        lines += ["## Open decisions", ""] + [f"- {d['id']} ({d['control_id']}): {d['topic']} - current choice: {d['current_choice']} - {d['status']}, {d['owner']}" for d in catalogue["open_decisions"]]
    (out_dir / "CONTROL_MAPPING.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("controls", nargs="?", default="controls.yaml")
    ap.add_argument("--out-dir", default=".")
    a = ap.parse_args(argv)
    try:
        cat, _ = load_catalogue(a.controls)
    except ConfigError as e:
        print(f"CONFIGURATION ERROR: {e}", file=sys.stderr)
        return 2
    export(cat, Path(a.out_dir))
    print(f"exported {len(cat['controls'])} controls from {a.controls}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
