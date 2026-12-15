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

## Data and evaluation

Streamlit offers two dataset pairs. Use the prototype pair with the Executive MBA register. Use the team BIS pair with the team register and the `config/profile_bis.yaml` profile.

```sh
python run.py --input data/test.csv
python run.py --input data/test/bis_test_6countries.csv --config config/profile_bis.yaml
```

Open the matching register after saving the alerts. For the team data, use `CG_TREND_XX` for HP trend and `CG_GAP_XX` for actual minus trend. The provenance records store the SHA-256 for each BIS raw file, plus a SHA-256 of their filename/hash mapping in `source_sha256`.

## Limits
Roles are declared, not authenticated. Data is stored as local files.
