# Changelog - stage 4 Explain and control catalogue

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
