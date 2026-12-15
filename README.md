# AEGIS – Team 2

Detection, explanation, human review and audit evidence on public BIS credit data.

## Run (VS Code terminal, Python 3.10+)
    python -m venv .venv
    .venv\Scripts\activate          # Mac/Linux: source .venv/bin/activate
    pip install -r requirements.txt
    streamlit run app.py

Command line: `python run.py --input data/test.csv`  ·  Tests: `python -m pytest -q`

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

## Data: replace before the final submission
`data/reference.csv` is rebuilt from the prototype v1.8 data and `data/test.csv` is the prototype's test copy.
They are not our own BIS download. Colombe: produce our reference from the official files, then update `data/sources.json`.

## Current results (prototype data)
- Test copy: 44 alerts; the 11 errors of the prototype register are all found.
- Reference: 20 alerts (to be reviewed; not proven false positives).
- The thresholds come from the prototype, which was tuned on these data: measure again with the team's own hidden errors.

## Limits
Roles are declared, not authenticated. Data is stored as local files.
