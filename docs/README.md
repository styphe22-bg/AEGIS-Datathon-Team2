# Team 2 handover

## Setup
Python 3.12 (CI version), then from the repository root:

    python -m venv .venv
    .venv\Scripts\activate          # Mac/Linux: source .venv/bin/activate
    pip install -r requirements.txt
    python -m pytest -q
    streamlit run app.py

Dependencies are pinned by lower bounds in `requirements.txt` only
(streamlit, pandas, numpy, scikit-learn, plotly, PyYAML, pytest,
jsonschema). Do not install `detection/requirements.txt` or
`requirements_v2.txt`: they are component notes, not the app environment.

## Data selection
Public BIS bulk downloads only (WS_TC credit to the non-financial sector,
WS_CREDIT_GAP credit-to-GDP gaps), retrieved 2026-12-14, originals and
SHA-256 in `data/raw/`. Team pair: 6 countries (DE ES FR GB JP US),
24 series, schema `reference.csv v2`, provenance in `data/sources.json`.
The prototype pair (12 series, 2014-2026) is kept for comparison with the
Executive MBA register.

## Thresholds
All thresholds live in `config/profile.yaml` (prototype pair) and
`config/profile_bis.yaml` (team pair), never in code. Changing one means:
raise `profile_version`, align `emira_explain_controls/controls.yaml`,
run `python emira_explain_controls/profile_sync.py`, rerun. Every run
records the settings it used. Current AN03 threshold 3.5 (modified
z-score); recalibration on the team window is in progress.

## Evidence, retention, replay
See `docs/evidence.md`. Retention 5 years (`config/evidence_policy.yaml`),
evidence pack per run under `runs/<run_id>/`, replay compares alert IDs
and scores within the documented tolerance.

## Reviewer timing
Brief section 7.3 protocol: 10-20 alerts, list-only format versus ranked
explained alerts, same alerts, median decision time per format, agreement
rate. Measurements are reported with the submission; no time saving is
claimed without them.

## Tested versus planned
Tested: pipeline on both dataset pairs, evidence completeness 100 %,
combined detection methods in tests, CI on every push to main.
Planned/open: combined engine called from `pipeline.py`, definitive
precision/recall on the team register, reviewer-time measurements.
