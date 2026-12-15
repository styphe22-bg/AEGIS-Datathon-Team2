# AEGIS — Detection engine (`detect.py`) — v1.0.0

Owner: Leonel TAGNE KAMGHEM (Leo). Stage 3 "Detect" of the AEGIS run. Status: first version, ready for integration, tested on **synthetic data only** (not BIS data).

## 1. Role
Reads a DataFrame (or CSV), runs three independent detectors and returns ranked, JSON-serialisable alerts with status `New`. It never modifies the source, never corrects data, never reads the error register. An alert is a potential issue for human review, not a confirmed error. Long explanations (Emira), review (Colombe) and evidence pack (Basma) are out of scope.

## 2. Detectors and formulas

| Type | Control | Reason code | Method | Score | Threshold | Severity |
|---|---|---|---|---|---|---|
| AN01 | DQ-01 | MISSING_PERIOD | Expected quarterly calendar vs observed periods, per series | 1 = periods represented by the alert | 0 | High if the **configured** last required period is absent, else Medium |
| AN02 | DQ-02 | DUPLICATE | Group by business key (series_id, country, dataset, measure, unit, frequency if present, period) | number of rows sharing the key | 1 | High |
| AN03 | DT-01 | POINT_SPIKE | Rolling robust MAD score of quarter-on-quarter changes | \|robust_score\| | 3.5 | High if \|score\| ≥ 6, else Medium |

AN03:
- `change_t = ln(v_t / v_{t-1})` (transform `log`, credit levels, strictly positive) or `v_t − v_{t-1}` (transform `diff`, ratios in percentage points). Only between **consecutive** quarters.
- `H` = the last `window` valid changes strictly **before** t (current excluded, no future data).
- `median = median(H)`, `MAD = median(|H − median|)`, `spread = max(1.4826 × MAD, floor)`
- `robust_score = (change_t − median) / spread`; alert when `|score| > threshold`; signed score gives `direction` spike/drop.
- `expected_range` = level range for which |score| ≤ threshold, given v_{t-1}.
- Spike reversal: if the next quarter is also flagged with the opposite sign and a magnitude ratio in [0.5, 2], it is attached to the first alert (`factors.reversal_next_period`) instead of a second alert (same logic as the v1.8 prototype). Scores stay causal; only grouping looks one quarter ahead. Disable with `merge_reversals: false`.

Scores of different types are never compared: ranking = severity > type order (AN01, AN02, AN03) > score desc within the type > series_id > country > period > alert_id.

## 3. Parameters (`config/detection_config.json`, all overridable)

| Parameter | Default | Justification |
|---|---|---|
| window | 20 changes | prototype v1.8 (`window: 20`): 5 years of quarters |
| min_history | 8 | prototype v1.8 (`min_history: 8`) |
| threshold | 3.5 | prototype v1.8; modified z-score cut-off (Iglewicz & Hoaglin, 1993) |
| high_from | 6.0 | prototype v1.8 (`high_from: 6`) |
| transform ratio | `diff` (pp) | **divergence from v1.8**, which uses log for all series: a ratio is a share of GDP, its change in pp is the business-readable unit and works with zero/negative values |
| dispersion_floor | 0 | **divergence from v1.8**: v1.8 skips MAD=0 silently; here it is recorded as not evaluable (`zero_dispersion_mad_0`). A floor per transform can be set if justified by the series |
| expected_start / expected_end | 2014-Q1 / 2024-Q4 (demo) | without them, bounds = observed bounds and a missing last period is **undetectable** |
| series_start / series_end | {} | legitimate later start or earlier end per series |

These values are initial technical assumptions, not SG regulatory thresholds.

## 4. Input contract (for Imene)
CSV/DataFrame, one row per observation. Required: `series_id`, `country`, `period`, `value`. Optional (become part of the series key, so different measures/units are never merged): `dataset`, `measure`, `unit`, `frequency`; `country_name` kept as information. Periods `2024-Q1`, `2024Q1`, `2024 Q1`, `2024-q1` normalised to `2024-Q1`. `measure` = `credit` or `ratio` drives the transform. Other column names: `column_mapping` (e.g. `{"period": "TIME_PERIOD", "value": "OBS_VALUE"}`). Empty value = missing value; invalid periods and non-numeric values are reported in the audit report, not silently fixed.

## 5. Output contract (for Emira, Colombe, Basma)
`alerts.json`: UTF-8 JSON list, NaN/inf forbidden. Fields: `alert_id, run_id, anomaly_type, control_id, reason_code, series_id, country, period, observed_value, method, method_version, score, threshold, severity, rank, expected_range, factors, evidence_links ([] — no invented links), review_status ("New")`, plus `series_dimensions`.
- `alert_id` = `RUN-ANxx-SERIES-YYYYQn` (country added if not in series_id; key hash suffix only on collision). Unique and reproducible.
- AN01 `factors`: kind (`absent_period` | `missing_value`), position, is_last_required_period, expected_start/end, bounds_source, expected/observed counts, observed_periods, missing_periods_in_series, previous value.
- AN02 `factors`: kind (`identical` | `contradictory` | `same_value_other_fields_differ`), occurrences, business_key, values, row_refs (0-based source rows), statistics_policy, excluded_row_refs.
- AN03 `factors`: direction, signed_score, transform, observed_change, previous value, historical_window, history_count, history_from/to, historical_median, mad, robust_spread, floor_applied, reversal_next_period.
- Optional `--report detection_report.json`: effective config, library versions, input/output SHA-256, input issues, duplicate exclusions, not evaluable observations with reason.

## 6. Duplicate policy for statistics (traceable)
Identical duplicates: first row kept once in a working copy. Contradictory duplicates: all rows of the key excluded from AN03 until a validated business rule exists; the period and the next change are logged as not evaluable (`excluded_contradictory_duplicate`, `previous_period_excluded_contradictory_duplicate`). Source untouched.

## 7. Commands
```bash
python data/make_synthetic.py
python detect.py --input data/synthetic_test.csv --output alerts.json --run-id RUN-DEMO-001 \
    --config config/detection_config.json --report detection_report.json
python -m pytest -v tests/
```

## 8. Integration in run.py (Stephen)
```python
from detect import run_detection, run_detection_report, save_alerts, load_config
report = run_detection_report(df, run_id, load_config("config/detection_config.json"))
save_alerts(report["alerts"], f"runs/{run_id}/alerts.json")   # returns the file SHA-256
```
Read the CSV with `dtype=str, keep_default_na=False, na_values=[""]` (as in `main()`). Dependencies: Python ≥ 3.10, pandas, NumPy; pytest for tests.

## 9. Real results (14/12/2026, Python 3.13, pandas 3.0.5, NumPy 2.5.3)
- `pytest`: **35 passed, 0 failed, 0 skipped**.
- Synthetic run: 9 alerts (AN01: 3, AN02: 2, AN03: 4), 41 not evaluable observations; two identical runs → same SHA-256 `c631c784…`.
- 7/7 injected anomalies detected. 2 AN03 alerts with no injection (false positives on synthetic noise): CREDIT_DE 2016-Q3 drop (score 6.75, history of only 9 changes) and RATIO_FR 2024-Q3 spike (3.64).
- On pure Gaussian noise, the test bounds the AN03 alert rate below 5% of evaluated points; alerts do occur (see limitations).
- Same 35/35 and same `alerts.json` SHA-256 with pandas 3.1.2 / NumPy 2.5.5 / pytest 9.2.0.
- Without `--config`, the run gives 8 alerts (AN01 = 2): RATIO_DE 2024-Q4 is missed because no `expected_end` is set.
- AN03 `direction` is the sign of the score (change vs usual change), not of the level change: CREDIT_DE 2016-Q3 is a "drop" while its value rises.

## 10. Edge cases handled
Unsorted input; NaN/inf/empty values; non-numeric values; invalid periods; zero and negative values (never logged); non-consecutive quarters; insufficient history; MAD = 0 (with or without floor); contradictory, identical and triple duplicates; same series_id across measures; legitimate late start; missing first/middle/last period; column mapping.

## 11. Requirements traceability (brief)

| Brief requirement | Where |
|---|---|
| §5.1 ≥ 3 methods incl. 1 rule | AN01 + AN02 (rules), AN03 (univariate MAD) |
| App. A.1 AN01 evidence: expected and available periods; High if latest absent | AN01 factors; severity rule |
| App. A.1 AN02: matching series, country, period and identifiers; High | business key; severity High |
| App. A.1 AN03: compared periods, score, alert limit; Medium/High by magnitude | history_from/to, score, threshold, high_from |
| §3.2 Table 4: distinguish absent quarter from missing value | factors.kind |
| §5.2 alert ID, series, country, period, value, method, score, threshold, severity, expected range | alert fields |
| §4.1 settings separate from code; reproducible | config JSON; tests; SHA-256 |
| §3.2 step 4: no access to the error register | detect.py reads only the input file and config |
| §5.3 status New | review_status |

## 12. Known limitations
- Only AN01–AN03; AN04–AN08 (persistent shift, stale series, peer divergence, cross-series, evidence gap), explanations ≤ 80 words, review, evidence pack: not covered here.
- Statistical false positives on noise, especially with short history (min_history = 8): thresholds to calibrate on real BIS data, per series if needed.
- Missing last period detectable only with a configured `expected_end`.
- A sustained shift (AN04) produces one AN03 alert at its start (no reversal).
- Window counted in valid changes, not calendar quarters (as in v1.8).
- Not yet run on Imene's `data/reference.csv` nor on BIS data; no GitHub repository was available to check Stephen's conventions.

## 13. Next improvements
Run on BIS reference and test datasets; per-series thresholds; AN04 (CUSUM/PELT) and AN05 stale series; calibrated dispersion floors; align field names with Emira's `controls.yaml` once published.
