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
| Application | `app.py`, `ui.py` (French or English) | Imene |
| Integration | `run.py`, `src/aegis/pipeline.py` | Stephen |
| Load and quality | `_load_checks` in pipeline.py, `quality` in detect.py | Colombe |
| Detection | `src/aegis/detect.py`, `config/profile.yaml` | Leo |
| Explanations and controls | `emira_explain_controls/` | Emira |
| Evidence and replay | `src/aegis/evidence.py`, `report.py`, `replay.py` | Basma |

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

## Data: replace before the final submission
`data/reference.csv` is rebuilt from the prototype v1.8 data and `data/test.csv` is the prototype's test copy.
They are not our own BIS download. Colombe: produce our reference from the official files, then update `data/sources.json`.

## Current results (prototype data)
- Test copy: 44 alerts; the 11 errors of the prototype register are all found.
- Reference: 20 alerts (to be reviewed; not proven false positives).
- The thresholds come from the prototype, which was tuned on these data: measure again with the team's own hidden errors.

## Data and evaluation

Streamlit offers two dataset pairs. Use the prototype pair with the Executive MBA register. Use the team BIS pair with the team register and the `config/profile_bis.yaml` profile.

```sh
python run.py --input data/test.csv
python run.py --input data/test/bis_test_6countries.csv --config config/profile_bis.yaml
```

Open the matching register after saving the alerts. For the team data, use `CG_TREND_XX` for HP trend and `CG_GAP_XX` for actual minus trend. The provenance records store the SHA-256 for each BIS raw file, plus a SHA-256 of their filename/hash mapping in `source_sha256`.

## Limits
Roles are declared, not authenticated. Data is stored as local files.
