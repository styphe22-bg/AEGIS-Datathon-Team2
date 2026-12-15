# Changelog - stage 4 Explain and control catalogue

## 3.2 - 2026-12-15 (catalogue CC-2.1-T2.8)
Freeze alignment, same evening.
- OD-05, OD-06 and OD-07 settled: pipeline.py calls the combined engine, the v2 pipeline and profile are deleted, the detection: block lives in the loaded profiles; AN09/AN10/ML01 map to DT-06/DT-05/DT-07 in code and catalogue; the 2425 missing-quarter alerts belonged to the full-history extract, the submitted 2014 window raises 2 on the test pair and 0 on the reference.
- Stale references repaired: parameters_source points to the detection: block of the loaded profiles, completeness window and settings_file name the 2014 profile (BIS-CREDIT-2014).
- Remeasured with Isolation Forest: BIS test 170 alerts, reference 149, evidence and explanations 100 %.

## 3.1 - 2026-12-15 (catalogue CC-2.1-T2.7)
Written the same afternoon the combined detection module landed.
- Explanation templates for the three methods it adds: AN09 (CUSUM shift, stating its size in percent or in the unit of the series), AN10 (rolling average) and ML01 (Isolation Forest, whose text says plainly that the model gives no reason). The team's own test `tests/test_detect_all.py` now passes.
- Three controls to match: DT-06 (change-point), DT-07 (machine learning) and DT-05 rewired to the rolling average the module runs. 26 generic controls, 9 specific, 74 % generic.
- `profile_sync` now also checks `config/profile_v2.yaml`, where the methods' settings live: 36 shared parameters.
- OD-05, OD-06 and OD-07 opened. OD-07 is blocking: on the BIS pair the combined module raises 2425 missing-quarter alerts against 1 from `detect.py`, because it ignores the per-series start dates, and 2404 explanations come out incomplete as a result.

## 3.0 - 2026-12-15 (catalogue CC-2.0-T2.6)
The 2026-12-14 extract changed the identifiers, so controls written against the old ones were rewritten rather than left silent. Settings for this extract live in `config/profile_bis.yaml`; `config/profile.yaml` still serves the earlier one.
- Raised on the first version of the extract: the trend and the gap of WS_CREDIT_GAP shared one `series_id`, so 1292 rows of the reference file had a duplicate key and carried measure `credit` although they are percentages of GDP. Repaired upstream the same day, which is the right place; the reference file now has no duplicate key and the test file exactly its 2 injected ones.
- DT-03 rewritten: the implied-GDP rule referenced `CREDIT_`/`RATIO_` and could never fire again. The new rule checks the exact identity ratio - trend - gap, and caught all 15 injected value errors of the test extract on its own.
- Two generic controls added, as the jury asked: DQ-06 (the latest quarter must be present and filled, with a publishable flag) and DT-05 (deviation from a moving average, relative for a level series, absolute for a series that can cross zero).
- `nature` (generic or specific) added to every control, following the SG control table: 24 generic, 9 specific, 73 % generic.
- Every EX-01 result now records `settings_in_sync` and any difference between the catalogue and the settings file the detection code reads; the explain command stops with code 2 on a difference unless `--allow-settings-drift` is passed, and `tests/test_settings_sync.py` at the repository root fails the whole suite on one.
- Explanations re-verified on the final extract: 323 alerts, all explained, longest text 54 words, every figure recomputed from the input file.
- OD-02 opened: DT-01 raises 204 point spikes, 113 on the trend series alone, for want of a floor on the dispersion; 0.005 brings them to 92 and 1.
- OD-04 opened: the ceiling on total_credit_ratio raises 7 alerts on correct Japanese values, and the gap measure has no limit at all.
- 150 tests in this folder, plus one at the repository root.

## 2.2 - 2026-12-15 (catalogue CC-1.2-T2.4)
Answers the two requests in the SG control table of 15 December 2026.
- New `review_controls.py`: RV-02 (reminder then escalation on deferred alerts past their target date) and RV-03 (share of decisions accepting the proposed status unchanged, with a reproducible sample for second review). The prototype only counted; these act and name the alerts concerned.
- New `tests/test_control_failures.py`: one failing case per active control, each injected into a clean dataset (`tests/synthetic.py`) that raises no alert at all. DQ-05 carries a property test instead: no data input can unbalance the row bridge.
- The 22 active controls are now implemented and tested; each `implementation` block names its module, its test and how it is called.
- RV-03 gains `sample_pct` and `min_sample`; the sample is drawn with a fixed seed so a replay draws the same one.
- 124 tests in this folder, 98 % coverage.

## 2.1 - 2026-12-15 (catalogue CC-1.2-T2.3, templates 2.0)
- Implementation status per control updated from the code in `main` (20 of 22 active controls executed; RV-02 and RV-03 not built yet).
- Parameters aligned with `config/profile_bis.yaml`, which the code reads (LD-04 expected_rows 600, DQ-01/DQ-04 periods added). New `profile_sync.py` and `tests/test_profile_sync.py` fail if catalogue and profile differ; they also check that a control marked implemented points to a real module.
- RV-01 required fields renamed to the code's (`feedback_label`, `info_needed`, `follow_up_owner`, `target_review_date`).
- Rule text of DT-01, LD-03 and LD-05 aligned with the code (reversal size condition; WARNING when hash or date is missing).
- OD-01 closed: EV-04 tolerance stays 1e-6 (scores rounded to 4 decimals, deterministic methods).
- AN01 explanation reworded ("is flagged (latest expected quarter absent)").
- New: `REVIEW_SHEET.md` (validation checklist), `REPORT_SECTION.md` (draft for the report). CSV gains `parameters_source`.
- 79 tests in this folder.

## 2.0 - 2026-12-14 (catalogue CC-1.2-T2.2, templates 2.0)
- `validators.py`: every alert checked (required fields, types, NaN/infinite values, period format, score above threshold, consistency of periods and counts) before any text is written. A bad alert is marked "explanation incomplete" with its reasons; the others are still processed.
- Duplicate `alert_id` in one input flagged.
- Texts only state what the alert records: kept row (AN02), exclusion (VAL), return to normal (AN04). No invented default (AN02 duplicate count now required).
- 80-word limit guaranteed: a short version is used when the full text is too long; failure recorded if still too long.
- Each explained alert carries `control_id`, `catalogue_version`, `template_version`, `explanation_variant`, `human_review_required`.
- `ex01_result.json`: run ID, compliance %, failures with reasons, SHA-256 of input and catalogue, `error_register_used: false`.
- Exit codes: 0 PASS, 1 FAIL, 2 input or configuration error (invalid JSON or YAML).
- Catalogue: provenance per field, validation status, implementation status per control, run scope. LD-04 `expected_rows` computed from the scope (was 600). Open decision OD-01 for EV-04 tolerance.
- CSV and CONTROL_MAPPING.md generated from the YAML (`scripts/export_catalogue.py`).
- `alert_schema.json`: contract with detect.py. 71 tests, coverage 95 %.

## 1.0 - 2026-12-14 (catalogue CC-1.2-T2.1)
- First version: 31 prototype controls enriched with brief Appendix C.2 fields; templates ported from prototype v1.8.
