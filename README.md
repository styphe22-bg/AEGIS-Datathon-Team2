# AEGIS – Team 2

Detection, explanation, human review and audit evidence on public BIS credit data.

## Run (VS Code terminal, Python 3.10+)
    python -m venv .venv
    .venv\Scripts\activate          # Mac/Linux: source .venv/bin/activate
    pip install -r requirements.txt
    streamlit run app.py

Command line: `python run.py --input data/test.csv`  ·  Tests: `python -m pytest -q tests emira_explain_controls`

## Who owns what
| Part | Files | Owner |
|---|---|---|
| Application and interface | `app.py`, `ui.py` (French or English) | Leonel |
| Integration | `run.py`, `src/aegis/pipeline.py` | Stephen |
| Load, quality and BIS data | `_load_checks` in pipeline.py, `quality` in detect.py, `data/` | Colombe |
| Detection | `src/aegis/detect.py`, `src/aegis/detect_all.py`, `detection/`, `config/profile*.yaml` | Imene |
| Explanations and controls | `emira_explain_controls/` | Emira |
| Evidence and replay | `src/aegis/evidence.py`, `report.py`, `replay.py` | Basma |

Imene and Leonel swapped parts on 15 December: Leonel took the interface
(work queue, method filter, AN08 display), Imene took detection.

Emira's and Basma's code comes from their branches, unchanged except two report colours (src/aegis/report.py).
`detect.py`, `pipeline.py`, `run.py` and `app.py` are a first AI-written version: each owner reviews and tests them.

## Application screens (FR / EN)
| Group | Page | What it is for |
|---|---|---|
| Start | Start here | What AEGIS does, the six stages, where to find what |
| Work | Run an analysis | Pick a file and run the six stages |
| Work | Work queue | Counters, alerts to handle and all alerts; filters by severity, country, type, **method** and decision; sort by **impact** when the detection provides it; missing-evidence alerts (AN08) |
| Work | Human review | One alert at a time: explanation, curve, decision in two steps (check, then confirm) |
| Understand | Dashboard, Data quality | Charts of the alerts; the load and quality checks |
| Prove and control | Evidence and audit | Evidence pack, AN08 alerts, verification, replay; tabs **Execution log** (empty when all went well) and **Run history** (filterable) |
| Prove and control | Detection settings | Thresholds in force, settings version, gap with the catalogue, comparison with the displayed run |
| Prove and control | Control catalogue | The 31 controls with owners and status |
| Prove and control | Evaluation | **Blind test** (recall and precision) and **Review time** (median, 90th percentile, share within a target) |

### Where to find what (three clicks at most)
Every page is one click away in the left menu; a tab or an action adds one click. The same table is shown on the Start page and is
defined once in `src/aegis/insights.py` (`INFO_MAP`); `tests/test_app.py` checks that no entry needs more than three clicks.

| I am looking for | Path | Clicks |
|---|---|---|
| Alerts to handle | Work queue | 1 |
| All alerts, by method | Work queue, tab All alerts | 2 |
| Missing evidence (AN08) | Work queue (banner) or Evidence and audit | 1 |
| Execution log | Evidence and audit, tab Execution log | 2 |
| Run history | Evidence and audit, tab Run history | 2 |
| Thresholds and settings version | Detection settings | 1 |
| Review time | Evaluation, tab Review time | 2 |

`src/aegis/insights.py` holds the calculations behind these screens (no Streamlit), covered by `tests/test_insights.py`.
Thresholds are read-only in the app: change them in `config/profile.yaml`, raise `profile_version`, align the catalogue with
`python emira_explain_controls/profile_sync.py`, and rerun; every run keeps the settings it used.

## Data and evaluation

Two dataset pairs, public BIS data only (credit to the non-financial sector
and credit-to-GDP gaps, downloaded 2026-12-14, raw files and SHA-256 in
`data/raw/` and `data/sources.json`):

| Pair | Files | Profile | Scope |
|---|---|---|---|
| Prototype v1.8 (Executive MBA) | `data/reference.csv`, `data/test.csv` | `config/profile.yaml` | 12 series, 2014-Q1 to 2026-Q2, 600 rows |
| Team BIS 6 countries | `data/reference/bis_reference_6countries.csv`, `data/test/bis_test_6countries.csv` | `config/profile_bis.yaml` | 24 series (DE ES FR GB JP US), 2014-Q1 to 2026-Q2, 1,200 rows, schema `reference.csv v2` |

    python run.py --input data/test.csv
    python run.py --input data/test/bis_test_6countries.csv --config config/profile_bis.yaml

`CG_TREND_XX` is the HP trend, `CG_GAP_XX` is actual minus trend; they are
separate series. The error register is never read by the detector: alerts are
frozen first, then compared with the register (`evaluate_blind_test.py`).

## Current results (measured, 15 December)
- Prototype pair, combined detection: 62 alerts on the test copy, 44 on
  the reference, evidence and explanations 100 % both.
  - Team BIS pair, 2014-Q1 to 2026-Q2 window (24 series, 1,200 rows, 13
  blind injected errors), combined detection including Isolation Forest:
  170 alerts on the test copy, 149 on the unmodified reference, evidence
  and explanations 100 % both. The reference alerts are genuine movements
  and method sensitivity, not errors; precision/recall against the team
  register are reported separately.
- Detection methods: every run executes the combined engine
  (`src/aegis/detect_all.py`) from `pipeline.py`: M1 rules, M2 cross-series,
  M3 median/MAD, M4 peer comparison, M5 CUSUM (AN09), M6 Isolation Forest
  (ML01) and M7 rolling average (AN10). Method settings live in the
  `detection:` block of the loaded profile (`config/profile.yaml` or
  `config/profile_bis.yaml`); each run records the methods report in
  `quality/detection_methods.json`.

## Limits
Roles are declared, not authenticated. Data is stored as local files.
Known open items at the 15 December freeze: the team error register is held
outside this repository and delivered separately; the reviewer-time test
(brief section 7.3) protocol is prepared, measurements are reported with
the submission; the presentation support is delivered outside the repo.
Alerts are potential issues for review, not confirmed errors.
