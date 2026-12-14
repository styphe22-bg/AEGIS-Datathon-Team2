# AEGIS Detection Engine — V1.2 (V1.0 + experimental ML01 + AN04 persistent shift)

> **V1.2:** adds `detect_cusum.py` (alert type `AN04`, persistent shift, Page CUSUM; pandas and numpy only). `detect.py` (AN01–AN03) and `detect_ml.py` (ML01) are **unchanged** (same SHA-256 as V1.0 / V1.1). New entry point for `run.py`: `from detect_cusum import run_detection` (AN01–AN04, plus ML01 only if `ml.enabled` is true). See `docs/CUSUM_DETECTOR.md` and section 9 of `INTEGRATION_GUIDE.md`. With V1.2 the test count is 72; on `data/synthetic_shift_test.csv` the run gives 10 alerts including 2 AN04. The V1.0 and V1.1 sections below remain valid.

> **V1.1:** adds `detect_ml.py` (Isolation Forest, alert type `ML01`, provisional codes). See `docs/ML_DETECTOR.md`.

**AEGIS** (Anomaly Explanation, Governance, Integrity & Surveillance) is the MVP built by our MBA Big Data & AI team for the MBA ESG × Société Générale Global Solution Centre Datathon (December 2026). It loads public BIS time series, detects anomalies, explains them, records human review decisions and produces audit evidence.

This package is **stage 3 — Detect** of the AEGIS run.

- **Author:** Leonel TAGNE KAMGHEM (Leo), detection engine owner
- **Version:** V1.0 (`ENGINE_VERSION = "1.0.0"` in `detect.py`)
- **Date:** 14 December 2026
- **Status:** first integration release, tested on **synthetic data only** (not BIS data)

## Role of the engine

`detect.py` takes a pandas DataFrame or a CSV file. It runs three independent detectors and returns ranked, JSON-serialisable alerts with review status `New`.

- It never modifies the source data and never corrects anomalies.
- It never reads the error register of injected errors.
- Each alert is a potential issue for human review, not a confirmed error.
- Explanations (explain.py), human review (Streamlit) and the evidence pack (evidence.py) are handled by other team members.

## The three detectors

| Anomaly | Control | Reason code | Method | Severity |
|---|---|---|---|---|
| AN01 | DQ-01 | MISSING_PERIOD | Expected quarterly calendar compared with observed periods, per series. Absent quarters and quarters present with an empty value are reported separately | High if the configured last required period is absent, otherwise Medium |
| AN02 | DQ-02 | DUPLICATE | Rows sharing the business key (series_id, country, dataset, measure, unit, frequency when present, period). One alert per group; identical and contradictory duplicates are distinguished | High |
| AN03 | DT-01 | POINT_SPIKE | Robust score of quarter-on-quarter changes: `(change − median(H)) / (1.4826 × MAD(H))`. H is the last 20 valid changes strictly before the period. Log change for credit levels, difference in percentage points for ratios | High if \|score\| ≥ 6, Medium if \|score\| > 3.5 |

The parameters are initial technical assumptions taken from the AEGIS prototype v1.8. They are not Société Générale regulatory thresholds. All of them live in `config/detection_config.json`.

## Requirements

- Python 3.10 or later (verified with 3.13.18)
- pandas, NumPy and pytest (see `requirements.txt`)

```bash
pip install -r requirements.txt
```

On Windows, use `py` instead of `python` if `python` is not recognised.

## Generate the synthetic data (optional)

`data/synthetic_test.csv` is already included. To regenerate it (fixed seed, identical file):

```bash
python data/make_synthetic.py
```

The file contains **synthetic data** for unit tests: 2 countries, 2 series types and 44 quarters, with 7 injected anomalies. It is not BIS data.

## Run the engine

Run from the package folder and use **relative paths**: the report records paths exactly as you type them.

```bash
python detect.py --input data/synthetic_test.csv --output alerts.json --run-id RUN-DEMO-001 --config config/detection_config.json --report detection_report.json
```

Expected console output:

```
9 alerts -> alerts.json {'AN01': 3, 'AN02': 2, 'AN03': 4} | not evaluable: 41 | sha256 c631c784f475
```

> Without `--config`, no expected end period is set, so the missing last quarter (RATIO_DE 2024-Q4) cannot be detected. You then get 8 alerts (2 AN01). Always pass the configuration.

| Option | Required | Meaning |
|---|---|---|
| `--input` | yes | CSV file |
| `--output` | no (default `alerts.json`) | alert list |
| `--run-id` | yes | run identifier, used in every `alert_id` |
| `--config` | no, but recommended | JSON overriding the default configuration |
| `--report` | no | JSON audit report |

## Run the tests

```bash
python -m pytest -v tests/
```

Expected: `35 passed`.

## Output files

- **`alerts.json`**: UTF-8 JSON list of ranked alerts (NaN and infinity are forbidden). Fields are listed in `INTEGRATION_GUIDE.md`.
- **`detection_report.json`**, which contains:
  - run_id, engine version and library versions;
  - the full effective configuration;
  - input issues;
  - alert counts and the alerts themselves;
  - duplicate exclusions;
  - observations that could not be evaluated, with their reason;
  - SHA-256 of the input and output files.

## Results obtained (14/12/2026)

| Check | Result |
|---|---|
| Tests | 35 passed, 0 failed, 0 skipped (pandas 3.0.5 / numpy 2.5.3 and pandas 3.1.2 / numpy 2.5.5) |
| Alerts | 9: AN01 = 3, AN02 = 2, AN03 = 4 |
| Injected anomalies detected | 7 / 7 |
| Alerts not matching an injection | 2 (AN03, statistical false positives on synthetic noise) |
| Not evaluable observations | 41 |
| `synthetic_test.csv` SHA-256 | `344fe4d7404dd0f75ffbd8bd3df51ed765482d50306f19a3a08d6d49499fef48` |
| `alerts.json` SHA-256 (run id RUN-DEMO-001) | `c631c784f475b18a9ac3ec03dfbe6e6ea992f635e1297b0458fa21a6e6a1b0cd` |

Details are in `DELIVERY_REPORT.md`.

## Reproduce

1. `pip install -r requirements.txt`
2. `python data/make_synthetic.py`, which must give the CSV SHA-256 above.
3. Run the command in "Run the engine". It must give the `alerts.json` SHA-256 above.
4. `python -m pytest -v tests/`

The `alert_id` contains the run id: another run id gives other IDs and therefore another file hash, with identical content otherwise.

## Known limitations

- Covers AN01, AN02 and AN03 only. AN04 to AN08, explanations, review and evidence pack are out of scope.
- Statistical false positives on noise, especially when the history is short (minimum 8 changes).
- A missing last period is detected only when `expected_end` is configured.
- `direction` in AN03 compares the change with the usual change. A `drop` can be a slower growth while the level still rises.
- Not yet run on BIS data or on the team's `data/reference.csv`.

See `docs/DETECTION_ENGINE.md` for formulas, parameters and edge cases.
