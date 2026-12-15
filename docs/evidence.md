# Evidence, retention and replay (stage 6)

Owner: Basma. This page describes what AEGIS keeps for every run, for how long, how a run
is replayed, and what is still open. Brief references: Appendix B (evidence pack),
section 5.4 (evidence generator), section 7.2 (acceptance thresholds).

## What is kept for each run

Every run has its own folder under `runs/<run_id>/`. Files are never overwritten: each time
the evidence is rebuilt (for example after a reviewer decision), a new version `_vN` is added.

| File | Content | Written by |
|---|---|---|
| `run.json` | Run ID, start and end time, who started it, final status, seed, command | pipeline |
| `input/<dataset>.csv`, `input/source.json` | Copy of the data used; BIS source URL, download date, SHA-256 of the source and of the dataset, column checks | pipeline |
| `config/config.yaml`, `config/controls.yaml` | Thresholds, countries, series; copy of the control catalogue and its version | pipeline |
| `model.json` | Methods, settings, training period, code version, seed | pipeline |
| `logs/steps.jsonl` | One line per stage: status, times, row count, warnings, failures | pipeline |
| `quality/checks.json` | Result of every data-quality control | pipeline |
| `alerts.json` | Alerts with score, threshold, rank, reason code, observations, explanation | pipeline |
| `reviews.jsonl` | Reviewer decisions, append-only: status, reviewer ID and role, time, reason, action, optional business comment | app |
| `business_comments.jsonl` | Optional run-level business comments, signed and append-only | app |
| `environment.json` | Python and package versions | evidence |
| `replay_instructions.md` | How to repeat the run | evidence |
| `evidence/completeness_vN.json` | Checklist result: numerator, denominator, exclusions with reasons, missing items | evidence |
| `evidence/evidence_gap_alerts_vN.json` | AN08 alerts, one per incomplete component | evidence |
| `evidence/summary_vN.json`, `evidence/report_vN.html` | Summary metrics; readable report | evidence |
| `evidence/manifest_vN.json`, `manifest.json` | File index: path, format, size, SHA-256, creation time, completion status, retention | evidence |

The checklist is `config/evidence_checklist.yaml` (version 1.2.0). Each Appendix B field
becomes one item, per record (one item per alert and per field), so a gap in one alert is
not hidden by another. Completion = 100 × complete items ÷ applicable items. A pack is
**incomplete** as soon as one item is missing, even above 95 %. **Acceptance is blocked**
when the saved input, the settings, the software versions or the file index is missing.

## How long it is kept

Set in `config/evidence_policy.yaml`, never in the code:

- `retention_years: 5`, **validated** by the team on 15/12/2026 against the jury benchmark
  ("at least 5 years"); policy version EP-1.1.
- Rationale: five years is the record-keeping period commonly applied to investment-services
  records in the EU (for example MiFID II, Article 16), and covers several audit cycles.
- Every manifest records the policy version, the number of years and the `retain_until` date;
  the report shows it.
- At expiry nothing is deleted automatically: `evidence.list_expired_runs()` lists the runs
  to review, and deletion stays a human decision.

## Reviewer identity and business comments

Requested by SG GSC (Q&A of 15/12). AEGIS flags and records; it never corrects the data.

- Every decision is signed: `reviewer_id`, `reviewer_role`, `decided_at`. The report lists the
  reviewers and every decision, including earlier ones (nothing is erased).
- A decision may carry a `business_comment` (business context, for example a known economic
  event). It is optional and not counted in completeness.
- A run can also carry signed run-level comments:
  `evidence.add_business_comment(run_dir, author_id, comment, role=None, about=None)`.
  Each call appends to `business_comments.jsonl` and builds a new evidence version.
- Both appear in the readable report and are indexed with their SHA-256 in the manifest.

## Runs that stop or fail

If a run stops at loading (bad file) or fails later (unexpected error in quality checks,
detection or explanation), the pipeline still writes `run.json` with the status
(`stopped at load`, `failed at detect`, ...), logs the failed stage, then builds the evidence
pack. The pack gets a file index, is marked incomplete (`RUN.outcome` missing) and raises AN08
alerts for every missing component. The original error is still reported to the user.

## Evidence-gap alerts (AN08)

`completeness["evidence_gap_alerts"]` (also saved as `evidence/evidence_gap_alerts_vN.json`)
holds one alert per incomplete component: `alert_id`, `severity` (High, per Appendix A.1),
`rank`, `acceptance_blocker`, `missing_count`, `missing_items`, `explanation`, `status`.
Alerts that block acceptance come first.

## How to replay a run

From the app (Evidence page, "Replay this run") or from the command line:

```bash
export PYTHONPATH=src            # Windows PowerShell: $env:PYTHONPATH="src"
python -m aegis.evidence verify runs/<run_id>
python -m aegis.replay runs/<run_id> --runs-root runs --command "python run.py --input {input} --config {config} --controls {controls} --seed {seed} --run-id {run_id} --out {out_dir}"
```

The replay:
1. refuses to start if any file of the original run differs from its manifest;
2. runs the pipeline again with the saved input, configuration, catalogue and seed;
3. compares alert IDs, reason codes, ranks, severities and scores, and writes
   `replay_comparison.json` in the new run (the original is never changed).

**Score tolerance: 1e-6** (absolute), read from control EV-04 (`score_tolerance`) in the run's
saved catalogue, so the catalogue stays the single source. Scores are stored rounded to
4 decimals and the methods are deterministic, so a replay on the same versions gives a
difference of 0; 1e-6 only absorbs floating-point noise between machines.

## Failure demo

```bash
python scripts/demo_tamper.py                  # temporary folder
python scripts/demo_tamper.py --runs-root runs # keep the run to show it in the app
```

It changes one alert score, shows the integrity check failing with both hashes, shows the
replay being refused, then changes the saved input and shows acceptance blocked with an AN08 alert.

## Submission reports

```bash
python scripts/make_evidence_reports.py                       # new runs on the team BIS data
python scripts/make_evidence_reports.py --reference-run runs/<id> --test-run runs/<id>   # reviewed runs
```

Copies each report, completeness file, AN08 alerts, summary and manifest to
`docs/evidence_reports/reference/` and `docs/evidence_reports/test/`, plus `summary.json`.
The version in the repository was built on 15/12 from the team BIS files
(`bis_reference_6countries.csv`, `bis_test_6countries.csv`); all alerts were still New.
For the submission, rebuild it from runs reviewed in the app.

## Tested and still open

Tested (`tests/test_evidence.py`, `tests/test_evidence_v2.py`): hashes, completeness,
exclusions, blockers, AN08 on a removed file, stopped and failed runs, retention from config,
English messages, replay identical and refused, tolerance from EV-04, failure demo,
reviewer identity and business comments in the report, final reports on the team BIS data.

Still open:
- Final reports should be rebuilt from runs reviewed in the app, so they show decisions.
- Hashes detect changes but do not prevent them; files are local, not in write-once storage.
- Creation time in the manifest is the file's last write time (files are never rewritten).
- Reviewer identity is declared, not authenticated.
