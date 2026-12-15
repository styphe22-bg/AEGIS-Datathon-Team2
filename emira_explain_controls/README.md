# AEGIS stage 4 - Explain alerts (EX-01) and control catalogue

Owner: Emira. Deterministic templates, no language model in production: every number in an
explanation comes from the detection result, never from the error register.

## Install and run
```
pip install -r requirements.txt
python explain.py alerts.json --controls controls.yaml --run-id RUN-2026-001 \
    -o alerts_explained.json --check-out ex01_result.json
python review_controls.py runs/RUN-2026-001 --controls controls.yaml   # RV-02 and RV-03 on a finished run
python extra_controls.py ../data/test/bis_test_6countries.csv          # DQ-06, DT-03, DT-05 on a dataset
python profile_sync.py                     # catalogue and config/profile_bis.yaml must agree
python scripts/export_catalogue.py         # regenerate CSV and CONTROL_MAPPING.md after any YAML change
python -m pytest -q emira_explain_controls/tests        # from the repository root
```
Exit codes (for run.py): 0 = EX-01 PASS, 1 = EX-01 FAIL (run continues, gaps reported), 2 = input or configuration error (stop the run).

## Files
| File | Role |
|---|---|
| `controls.yaml` | Single source of truth: 31 controls, brief C.2 fields, provenance, implementation status, open decisions |
| `controls_catalogue.csv`, `CONTROL_MAPPING.md` | Generated from the YAML; do not edit by hand |
| `explain.py` | Stage 4: explanations and EX-01 result |
| `validators.py` | Alert and catalogue validation |
| `alert_schema.json` | Contract with detect.py (Leo) |
| `examples/` | Valid and invalid alerts, and an RV-02/RV-03 result, with the outputs they produce |
| `review_controls.py` | Stage 5: RV-02 deferred follow-up, RV-03 accepted-proposal sampling |
| `extra_controls.py` | DQ-06 current quarter, DT-03 cross-series identity, DT-05 moving-average deviation |
| `profile_sync.py` | Fails if the catalogue and `config/profile_bis.yaml` (what the code reads) disagree: `python profile_sync.py` |
| `REVIEW_SHEET.md`, `REPORT_SECTION.md` | Validation checklist; draft of the report section |
| `tests/synthetic.py` | A clean BIS-shaped dataset that raises no alert: the baseline of the failing cases |
| `tests/test_control_failures.py` | One failing case per active control (SG control table) |
| `tests/` | 148 tests: explanations, invalid data, edge cases, catalogue, profile sync, review controls, control failures, integration |

## Contract with detect.py (Leo)
Shared fields + `factors` + `periods` (AN04, AN05, AN07). `reason_code` may be the AN code or its name.

| reason_code | factors required | optional, stated only if given |
|---|---|---|
| AN01 MISSING_PERIOD | kind | |
| AN02 DUPLICATE | duplicates (>= 2) | first_row_kept |
| AN03 POINT_SPIKE | observed_change_pct, typical_change_pct, robust_sd_pct, window | reversal_in |
| AN04 PERSISTENT_SHIFT | shift_start, level_change_pct, quarters_shifted (= len(periods)) | returned_to_normal |
| AN05 STALE_SERIES | repeated_value, repeated_quarters (= len(periods)) | |
| AN06 PEER_DIVERGENCE | observed_change_pct, peer_median_change_pct, peer_spread_pct | |
| AN07 CROSS_SERIES_INCONSISTENCY | implied_gdp_change_pct | |
| VALUE_OUT_OF_LIMITS | limits [low, high] (null = no limit) | excluded |
| AN07, identity shape | identity, identity_residual (1 period) | related_series |
| MA_DEVIATION | moving_average, deviation, deviation_unit | window |
| AN09 PERSISTENT_SHIFT_CUSUM | shift_start, duration_quarters, and level_change_pct or shift_abs | direction, ongoing, ended_reason |
| AN10 ROLLING_AVERAGE_DEVIATION | deviation_pct, rolling_mean, window | quarters_flagged |
| ML01 ML_OUTLIER | model, observed_change_pct, change_unit | features, ml_version |
| AN08 EVIDENCE_GAP | missing_items, completion_pct | |

## What the others get
- **Colombe**: `alerts_explained.json`; show `explanation`, and flag alerts whose `explanation_status` is "explanation incomplete" with `validation_errors`.
- **Basma**: `ex01_result.json` (compliance %, failures, SHA-256 of input and catalogue) goes in the evidence pack and its manifest.
- **Stephen**: call explain.py after detect.py; stop on exit code 2. To run RV-02 and RV-03 inside the pipeline, add after the review stage:
  ```python
  from review_controls import evaluate as review_checks        # emira_explain_controls
  from extra_controls import run_all as extra_checks
  more, more_alerts = extra_checks(clean, meta, profile)       # DQ-06, DT-03, DT-05, after detection
  checks += more; alerts += more_alerts
  checks += review_checks(out, catalogue)["checks"]            # RV-02 and RV-03, after the review stage
  ```
- **Leo**: the cross-series rule in `detect.py` still looks for `CREDIT_`/`RATIO_`, which the extract no longer has. `dt03_identity()` replaces it and needs no new reading of the file.

## Answer to "how do you prove an alert was explained under the rules in force?"
Each explained alert records the catalogue version and template version; `ex01_result.json` records the
SHA-256 of the input alerts and of the catalogue used, and `settings_in_sync` with the list of any difference
between the catalogue and `config/profile_bis.yaml`, the file the detection code actually reads. Same input and catalogue give byte-identical output
(tested), so the explanation can be replayed.

## Not done yet (needs the others' work)
- Test on Leo's real alerts.json and inside Stephen's run.py.
- Check display with Colombe and the evidence pack with Basma.
- OD-01: EV-04 replay tolerance, with Basma.
- RV-02, RV-03, DQ-06, DT-03 and DT-05 run from their own command line; the lines that put them inside run.py are above, for Stephen.
- OD-02 is open: DT-01 raises 204 point spikes on the new extract, 113 of them on the trend series, for want of a floor on the dispersion.
- OD-07 is open and blocking a demo on the BIS pair: the combined detection module raises 2425 missing-quarter alerts where `detect.py` raises 1, because it ignores the per-series start dates.
- OD-05 is open: three settings files and two pipelines; only `profile_v2.yaml` carries the detection methods and only `profile_bis.yaml` carries the BIS extract.
- OD-04 is open: the ceiling on `total_credit_ratio` raises 7 alerts on correct Japanese values, and the `gap` measure has no limit at all, so DQ-03 can never fire on it.
- Settings for this extract are in `config/profile_bis.yaml`; run with `python run.py --input data/test/bis_test_6countries.csv --config config/profile_bis.yaml`.
- The 22 active controls are validated by the team but not by the organisation: `validation_status` is still `pending_review` on all of them.
- Thresholds live in `config/profile_bis.yaml`; the catalogue copies them and `profile_sync.py` checks they match. The code still assumes quarterly periods, and DT-03 assumes the `CREDIT_`/`RATIO_` pair: another dataset would need code, not only settings (reservation raised by SG on the prototype, still open).
