# AEGIS Detection Engine V1.0 — Integration Guide

Audience: Stephen (orchestration), Imene, Emira, Colombe and Basma. Author: Leonel TAGNE KAMGHEM.

Every code example here was run and checked on 14/12/2026 against the delivered `detect.py`. `run.py` does not need to be modified by this package: you only call the public functions.

---

## 1. Input contract

### 1.1 Columns

| Column | Required | Type after loading | Role |
|---|---|---|---|
| `series_id` | yes | string | series identifier (e.g. `CREDIT_FR`) |
| `country` | yes | string | country code (e.g. `FR`) |
| `period` | yes | string | quarter |
| `value` | yes | float (read as text, converted) | observation |
| `dataset` | no | string | part of the series key if present |
| `measure` | no | string | part of the series key; `credit` → log change, `ratio` → difference in pp (AN03) |
| `unit` | no | string | part of the series key |
| `frequency` | no | string | part of the series key |
| `country_name` | no | string | information only |

Other columns are kept and ignored by the detectors. For AN02 they are also compared to tell identical rows from rows that differ only in other fields.

### 1.2 Series key

`series_id | country | dataset | measure | unit | frequency`, using only the optional columns that are present. Two rows with different measures or units are **never** merged, even if they share the same `series_id`.

### 1.3 Accepted quarter formats

`2024-Q1`, `2024Q1`, `2024 Q1`, `2024-q1` and `2024_Q1` are all normalised to `2024-Q1`. Anything else (e.g. `2024-Q5`, `Q1-2024`, monthly dates) is invalid. Invalid rows are listed in `input_issues.invalid_periods` and ignored by all detectors.

### 1.4 Values

- Read the CSV with `dtype=str, keep_default_na=False, na_values=[""]`.
- An empty value means a missing value. It produces an AN01 alert of kind `missing_value` and is excluded from AN03.
- A non-numeric value becomes missing and is listed in `input_issues.non_numeric_values`.
- An `inf` value is listed in `input_issues.non_finite_values` and excluded from AN03.
- Zero or negative values are never passed to a logarithm: they are reported as not evaluable with reason `non_positive_value_for_log`.

### 1.5 Mapping BIS column names

Use `column_mapping` in the configuration, in the form canonical name → name in the file. For example, for a BIS bulk download:

```json
{"column_mapping": {"series_id": "KEY", "country": "BORROWERS_CTY", "period": "TIME_PERIOD", "value": "OBS_VALUE"}}
```

The column names shown are an example: adapt them to Imene's final `reference.csv`.

### 1.6 Expected periods (AN01)

```json
{"missing_periods": {
   "expected_start": "2014-Q1",
   "expected_end": "2024-Q4",
   "series_start": {"SERIES_WITH_LATER_START": "2016-Q1"},
   "series_end": {}
}}
```

- Without `expected_end`, the last observed period is taken as the end, so a missing last quarter **cannot** be detected.
- Without `expected_start`, the first observed period is used.
- `series_start` avoids flagging periods before the legitimate start of a series.

---

## 2. Output contract — `alerts.json`

A UTF-8 JSON list, ranked by `rank` (1 is the highest priority). NaN and infinity are forbidden; a missing number is `null`.

| Field | Type | Description |
|---|---|---|
| `alert_id` | string | `RUN_ID-ANxx-SERIES-YYYYQn`. The country is appended when it is not part of the series_id. A `-K<hash8>` suffix is added only if two series would otherwise share the ID. Unique and reproducible |
| `run_id` | string | run identifier passed in |
| `anomaly_type` | string | `AN01`, `AN02` or `AN03` |
| `control_id` | string | `DQ-01`, `DQ-02` or `DT-01` |
| `reason_code` | string | `MISSING_PERIOD`, `DUPLICATE` or `POINT_SPIKE` |
| `series_id` | string | series |
| `country` | string | country |
| `period` | string | `YYYY-Qn` |
| `observed_value` | number or null | value of the flagged period. `null` for an absent or empty period (AN01) and for a contradictory duplicate (AN02) |
| `method` | string | method label |
| `method_version` | string | `1.0.0` |
| `score` | number | see section 2.2 |
| `threshold` | number | see section 2.2 |
| `severity` | string | `High` or `Medium` |
| `rank` | integer | 1..n, deterministic |
| `expected_range` | [number, number] or null | AN03 only: level range for which \|score\| ≤ threshold, given the previous value |
| `factors` | object | detector-specific details (section 3) |
| `evidence_links` | list | always `[]`: no evidence files are invented. Basma's module fills this |
| `review_status` | string | always `New` |
| `series_dimensions` | object | all key dimensions of the series |

### 2.1 Codes

| Anomaly | Control | Reason code |
|---|---|---|
| AN01 | DQ-01 | MISSING_PERIOD |
| AN02 | DQ-02 | DUPLICATE |
| AN03 | DT-01 | POINT_SPIKE |

### 2.2 Scores, thresholds, severities

| Type | score | threshold | Severity |
|---|---|---|---|
| AN01 | 1.0 = number of missing periods represented by the alert | 0.0 | High if the configured last required period is absent, otherwise Medium |
| AN02 | number of rows sharing the key | 1.0 | High |
| AN03 | \|robust score\|, unitless, not a probability | 3.5 | High if score ≥ 6.0, otherwise Medium |

Deterministic scores (AN01, AN02) and statistical scores (AN03) are **not on the same scale** and must never be compared.

### 2.3 Ranking

1. Severity (High first).
2. Anomaly type in the order AN01, AN02, AN03.
3. Score, descending, within a single type only.
4. `series_id`, then `country`, then period, then `alert_id`.

---

## 3. Factors (`factors`)

**AN01**
- `kind`: `absent_period` or `missing_value`.
- `position`: `start`, `middle` or `end`.
- `is_last_required_period`.
- `expected_start`, `expected_end`, and `bounds_source` (`configured` or `observed`).
- `expected_count` and `observed_count`.
- `observed_periods` and `missing_periods_in_series`.
- `previous_period` and `previous_value`.
- `row_refs`, for `missing_value` only.
- `score_meaning`.

**AN02**
- `kind`: `identical`, `contradictory` or `same_value_other_fields_differ`.
- `occurrences` and `business_key`.
- `values` and `distinct_values`.
- `row_refs`: 0-based positions in the source file, header excluded.
- `statistics_policy` and `excluded_row_refs`.
- `score_meaning`.

**AN03**
- `direction`: `spike` or `drop`. It is the sign of the score, i.e. of the change **relative to the usual change**. A `drop` on a growing credit series can mean "much slower growth than usual" while the value still rises. Check `observed_change`.
- `signed_score`.
- `transform` (`log` or `diff`) and `change_formula`.
- `previous_period`, `previous_value` and `observed_change`.
- `historical_window` and `history_count`.
- `history_from` and `history_to`: the first and last periods of the history (always before the alert period).
- `historical_median`, `mad`, `robust_spread`.
- `dispersion_floor`, `floor_applied` and `high_from`.
- `reversal_next_period`: if the next quarter moved back the opposite way, it holds that period, its score and its change. The reversal is attached to the alert instead of creating a second one.
- `expected_range_meaning` and `score_meaning`.

---

## 4. `detection_report.json`

| Key | Content |
|---|---|
| `run_id`, `engine`, `engine_version` | identification |
| `library_versions` | python, pandas, numpy |
| `config` | full effective configuration (defaults merged with the file) |
| `input_issues` | key_columns, rows_in, invalid_periods, non_numeric_values, non_finite_values, empty_series_id |
| `alert_counts` | per type |
| `alerts` | same list as `alerts.json` |
| `duplicate_exclusions` | series_key, period, kind, excluded_row_refs, policy |
| `not_evaluable` | series_key, series_id, country, period, reason (+ details) |
| `input_file`, `output_file` | path as given on the command line, and SHA-256 (CLI only) |

Reasons for `not_evaluable`:

| Reason | Meaning |
|---|---|
| `insufficient_history` | fewer than 8 earlier valid changes |
| `previous_period_unavailable_non_consecutive` | the previous quarter is absent, empty or invalid. This also covers the first period of every series |
| `missing_or_non_finite_value` | the value is empty, NaN or infinite |
| `non_positive_value_for_log` | a zero or negative value with the log transform |
| `zero_dispersion_mad_0` | MAD is 0 and no dispersion floor is set |
| `excluded_contradictory_duplicate` | the period has contradictory duplicates |
| `previous_period_excluded_contradictory_duplicate` | the previous period has contradictory duplicates |

---

## 5. Python integration (tested)

```python
import hashlib, json, sys
from pathlib import Path
import pandas as pd

ENGINE_DIR = Path("AEGIS_Detection_Engine_V1_Leo")      # folder containing detect.py
sys.path.insert(0, str(ENGINE_DIR))
from detect import run_detection_report, save_alerts, load_config

run_id = "RUN-2026-12-14-001"
run_dir = Path("runs") / run_id
run_dir.mkdir(parents=True, exist_ok=True)

input_csv = Path("data/reference.csv")
df = pd.read_csv(input_csv, dtype=str, keep_default_na=False, na_values=[""])
config = load_config(str(ENGINE_DIR / "config" / "detection_config.json"))

report = run_detection_report(df, run_id, config)
alerts_sha = save_alerts(report["alerts"], str(run_dir / "alerts.json"))   # returns the SHA-256
report["input_file"] = {"path": input_csv.name, "sha256": hashlib.sha256(input_csv.read_bytes()).hexdigest()}
report["output_file"] = {"path": "alerts.json", "sha256": alerts_sha}
(run_dir / "detection_report.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
```

Test performed with `data/synthetic_test.csv`, from another working directory: it produced `runs/RUN-2026-12-14-001/alerts.json` and `detection_report.json`, with 9 alerts.

### Public functions (exact signatures)

```python
run_detection(df: pd.DataFrame, run_id: str, config: dict | None = None) -> list[dict]
run_detection_report(df: pd.DataFrame, run_id: str, config: dict | None = None) -> dict
save_alerts(alerts: list[dict], path: str) -> str            # SHA-256 of the written file
load_config(path: str | None) -> dict | None
validate_input(df, config=None) -> tuple[pd.DataFrame, dict]
normalize_periods(df, column="period") -> pd.DataFrame
detect_missing_periods(work, run_id, config=None, key_cols=None) -> list[dict]
detect_duplicates(work, run_id, config=None, key_cols=None) -> tuple[list[dict], pd.DataFrame, list[dict]]
detect_point_spikes(work, run_id, config=None, key_cols=None, excluded_periods=None) -> tuple[list[dict], list[dict]]
```

The `detect_*` functions expect the working copy returned by `validate_input`. For normal use, call `run_detection` or `run_detection_report`.

- A missing required column raises `ValueError`.
- An empty `run_id` raises `ValueError`.
- The source DataFrame is never modified.

## 6. Command-line integration

```bash
python detect.py --input data/reference.csv --output runs/RUN-001/alerts.json --run-id RUN-001 --config config/detection_config.json --report runs/RUN-001/detection_report.json
```

- The output folder must exist.
- Use relative paths so that no machine-specific path is written into the report.
- Exit code 0 means success. A missing column raises an error and the exit code is non-zero.

---

## 7. Per member

### Imene — Data collection
- **Format.** A CSV with `series_id, country, period, value`, plus `dataset, measure, unit, frequency, country_name` where available.
- **One row per observation.** Never merge credit and ratio rows under the same series key.
- **Measure.** Use `measure` = `credit` for levels and `ratio` for credit-to-GDP. This choice drives the AN03 transform; another measure name is treated as `log` unless it is added to `transform_by_measure`.
- **Periods.** Use `YYYY-Qn`.
- **Missing values.** An empty cell is a missing value. Do not write `0` for a missing value.
- **Expected bounds.** Tell me the expected start and end periods of the reference dataset, and any series with a legitimate later start, so I can update `detection_config.json`.
- **Error register.** Keep it in a separate file, outside the engine folder. The engine never reads it.

### Stephen — Orchestration
- **Functions.** `run_detection_report` (recommended), `run_detection`, `save_alerts` and `load_config` (sections 5 and 6).
- **Dependencies.** pandas, numpy, and pytest for the tests (`requirements.txt`).
- **Files produced per run.** `alerts.json` and, optionally, `detection_report.json`.
- **Configuration.** Always pass the configuration: without `expected_end`, the last missing quarter is not detected.
- **Check.** `python -m pytest -v tests/` must give 35 passed.

### Emira — Explanation engine
- **Codes.** Use the codes in section 2.1.
- **Facts for explanations.**
  - AN01: kind, position, expected and observed periods, previous value.
  - AN02: occurrences, values, kind (identical or contradictory), statistics policy.
  - AN03: observed_change against historical_median, score against threshold, history period, expected_range, reversal_next_period.
- **Wording for AN03.** Phrase `drop`/`spike` as "change much lower/higher than usual", not "value fell/rose", unless `observed_change` has that sign.
- **Tone.** Never present an alert as a confirmed error.

### Colombe — Human review
- **Key.** Use `alert_id` (unique per run) as the key for `reviews.jsonl`.
- **Useful fields.** For filters and the table: `rank`, `severity`, `anomaly_type`, `control_id`, `reason_code`, `series_id`, `country`, `period`, `score`, `threshold`, `observed_value` and `expected_range`.
- **Status.** The initial status is `New`. The engine never changes it.
- **Scores.** Display AN01/AN02 scores as counts and AN03 scores as a robust score.

### Basma — Audit evidence
- **Files.** `alerts.json`, `detection_report.json`, `config/detection_config.json` and the input CSV.
- **Hashes.**
  - `save_alerts` returns the SHA-256 of `alerts.json`.
  - The CLI writes the input and output hashes in the report.
- **Reproducibility.**
  - Recorded in the report: engine_version, library_versions, the full config, duplicate_exclusions with excluded_row_refs, and not_evaluable with its reasons.
  - Same input, config and run_id give the same `alerts.json` bytes (verified with two pandas versions).
  - The engine uses no random process, so there is no seed.
- **`evidence_links`.** Left empty by design, for your module.

## 8. Configuration reference

See `config/detection_config.json` and `DEFAULT_CONFIG` in `detect.py`. Any key not given in the file keeps its default. The effective configuration is always written to `detection_report.json`.

---

## 9. V1.2 additions — AN04 persistent shift (`detect_cusum.py`)

V1.2 changes **nothing** in the input contract, the alert fields, `detect.py` or `detect_ml.py`. It adds one alert type and one entry point. Method, parameters and results: `docs/CUSUM_DETECTOR.md`.

### 9.1 One-line change for `run.py` (Stephen decides; this package does not touch `run.py`)
```python
sys.path.insert(0, str(ENGINE_DIR))                    # folder containing detect.py and detect_cusum.py
from detect_cusum import run_detection_all_report as run_detection_report   # instead of: from detect import run_detection_report
from detect import save_alerts, load_config
```
The rest of section 5 stays the same. `run_detection_all_report(df, run_id, config)` returns the same report as `detect.run_detection_report`, with `alert_counts["AN04"]` and a `cusum` block (effective parameters, coverage per series). `detect_cusum.run_detection(df, run_id, config)` returns only the alert list. Command line: `python detect_cusum.py --input ... --output ... --run-id ... --config ... --report ...` (add `--with-ml` for ML01, which needs scikit-learn).

To go back to V1.1 behaviour: `"cusum": {"enabled": false}` in the config, or keep the old import.

### 9.2 Codes and score
| Anomaly | Control | Reason code | score | threshold | Severity |
|---|---|---|---|---|---|
| AN04 | DT-01 | PERSISTENT_SHIFT | largest CUSUM statistic reached (robust-spread units) | `h` = 8.0 | High if duration ≥ 4 quarters, otherwise Medium |

Codes follow the prototype catalogue and are **to be confirmed in `controls.yaml`**. The AN04 score is not comparable with AN03 or ML01 scores. Ranking: severity, then AN01, AN02, AN03, AN04, ML01, then score descending within the type.

### 9.3 `factors` of an AN04 alert
`direction` (up/down), `transform`, `shift_start`, `last_shifted_period`, `shift_end` (null if ongoing), `duration_quarters`, `ongoing`, `ended_reason` (returned / max_duration / end_of_data / gap_after_shift), `shift_pct` (log series) or `shift_abs` (difference series, in the series unit), `before_period`, `before_value`, `after_values` (period and value of each shifted quarter), `cusum_peak`, `k`, `h`, `reference_*` (median change, robust spread, period range, count), `min_duration`, `high_from_duration`, `max_duration`, `also_flagged_by_an03`, `linked_an03_alert_ids`. The alert `period` is the first shifted quarter; `expected_range` is the level range expected for that quarter.

### 9.4 Per member
- **Stephen:** the one-line import above; `python -m pytest -v tests/` must give 72 passed with scikit-learn installed (without it the ML tests are skipped, never failed).
- **Emira:** add AN04 to `controls.yaml` and an explanation template. Facts to use: direction, shift size (`shift_pct` or `shift_abs`), `shift_start`, duration, `before_value` against `after_values`, `ended_reason` ("returned to its usual level" or "still shifted at the end of the data"), `linked_an03_alert_ids` (the same event may already appear as AN03 alerts on the first and last quarters). Wording: "the level moved by about X % from quarter Q and stayed there N quarters", never "error".
- **Colombe:** nothing to change (same fields). An AN04 alert and its AN03 alerts describe one event: the `linked_an03_alert_ids` field lets the review screen group them.
- **Basma:** `detect_cusum.py`, `docs/CUSUM_DETECTOR.md`, `data/make_synthetic_shift.py` and `data/synthetic_shift_test.csv` are new files to list in the manifest.

