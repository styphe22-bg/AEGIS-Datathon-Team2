# AEGIS stage 4 - Explain alerts (EX-01) and control catalogue

Owner: Emira. Deterministic templates, no language model in production: every number in an
explanation comes from the detection result, never from the error register.

## Install and run
```
pip install -r requirements.txt
python explain.py alerts.json --controls controls.yaml --run-id RUN-2026-001 \
    -o alerts_explained.json --check-out ex01_result.json
python scripts/export_catalogue.py          # regenerate CSV and CONTROL_MAPPING.md after any YAML change
python -m pytest --cov=explain --cov=validators --cov-report=term-missing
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
| `examples/` | Valid and invalid alerts, with the outputs they produce |
| `profile_sync.py` | Fails if the catalogue and `config/profile.yaml` (what the code reads) disagree: `python profile_sync.py` |
| `REVIEW_SHEET.md`, `REPORT_SECTION.md` | Validation checklist; draft of the report section |
| `tests/` | 79 tests: functional, invalid data, edge cases, catalogue, profile sync, integration |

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
| AN08 EVIDENCE_GAP | missing_items, completion_pct | |

## What the others get
- **Colombe**: `alerts_explained.json`; show `explanation`, and flag alerts whose `explanation_status` is "explanation incomplete" with `validation_errors`.
- **Basma**: `ex01_result.json` (compliance %, failures, SHA-256 of input and catalogue) goes in the evidence pack and its manifest.
- **Stephen**: call explain.py after detect.py; stop on exit code 2.

## Answer to "how do you prove an alert was explained under the rules in force?"
Each explained alert records the catalogue version and template version; `ex01_result.json` records the
SHA-256 of the input alerts and of the catalogue used. Same input and catalogue give byte-identical output
(tested), so the explanation can be replayed.

## Not done yet (needs the others' work)
- Test on Leo's real alerts.json and inside Stephen's run.py.
- Check display with Colombe and the evidence pack with Basma.
- OD-01: EV-04 replay tolerance, with Basma.
- 20 of the 22 active controls are executed by the code of the other modules (see CONTROL_MAPPING.md); RV-02 and RV-03 are not built yet. Only 6 have a dedicated test.
- Thresholds live in `config/profile.yaml`; the catalogue copies them and `profile_sync.py` checks they match.
