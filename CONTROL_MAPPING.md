# Control mapping - CC-1.2-T2.3

Generated from controls.yaml by scripts/export_catalogue.py. Do not edit by hand.

| Control | Name | Source | Implementation | Module | Owner | Test | Evidence produced | Validation |
|---|---|---|---|---|---|---|---|---|
| LD-01 | Schema check | prototype_v1.8 (catalogue CC-1.2) | implemented (no dedicated test) | src/aegis/pipeline.py, _load_checks() | Stephen / Imene | exercised by tests/test_app.py::test_run_is_complete_and_explained; dedicated unit test to add | Column list, check result | pending_review |
| LD-02 | Types and formats | prototype_v1.8 (catalogue CC-1.2) | implemented (no dedicated test) | src/aegis/pipeline.py, _load_checks() | Stephen / Imene | exercised by tests/test_app.py::test_run_is_complete_and_explained; dedicated unit test to add | Counts, check result | pending_review |
| LD-03 | Source integrity | prototype_v1.8 (catalogue CC-1.2) | implemented (no dedicated test) | src/aegis/pipeline.py, _load_checks() | Stephen / Imene | exercised by tests/test_app.py::test_run_is_complete_and_explained; dedicated unit test to add | SHA-256 of the file, source URL, download date | pending_review |
| LD-04 | Row count | prototype_v1.8 (catalogue CC-1.2) | implemented (no dedicated test) | src/aegis/pipeline.py, _load_checks() | Stephen / Imene | exercised by tests/test_app.py::test_run_is_complete_and_explained; dedicated unit test to add | Row count, expected count | pending_review |
| LD-05 | Data age (freshness) | prototype_v1.8 (catalogue CC-1.2) | implemented (no dedicated test) | src/aegis/pipeline.py, _load_checks() | Stephen / Imene | exercised by tests/test_app.py::test_run_is_complete_and_explained; dedicated unit test to add | Download date, run date, age | pending_review |
| DQ-01 | Completeness | prototype_v1.8 (catalogue CC-1.2) | implemented (no dedicated test) | src/aegis/detect.py (quality rules, bridge) | Leo | exercised by tests/test_evidence.py and tests/test_app.py; dedicated unit test to add | Expected and available periods | pending_review |
| DQ-02 | Uniqueness | prototype_v1.8 (catalogue CC-1.2) | implemented (no dedicated test) | src/aegis/detect.py (quality rules, bridge) | Leo | exercised by tests/test_evidence.py and tests/test_app.py; dedicated unit test to add | Duplicate rows and identifying fields | pending_review |
| DQ-03 | Validity | prototype_v1.8 (catalogue CC-1.2) | implemented (no dedicated test) | src/aegis/detect.py (quality rules, bridge) | Leo | exercised by tests/test_evidence.py and tests/test_app.py; dedicated unit test to add | Value, limits | pending_review |
| DQ-04 | Timeliness | prototype_v1.8 (catalogue CC-1.2) | implemented (no dedicated test) | src/aegis/detect.py (quality rules, bridge) | Leo | exercised by tests/test_evidence.py and tests/test_app.py; dedicated unit test to add | Latest period per series | pending_review |
| DQ-05 | Reconciliation | prototype_v1.8 (catalogue CC-1.2) | implemented (no dedicated test) | src/aegis/detect.py (quality rules, bridge) | Leo | exercised by tests/test_evidence.py and tests/test_app.py; dedicated unit test to add | Row bridge | pending_review |
| DT-01 | Unusual change | prototype_v1.8 (catalogue CC-1.2) | implemented (no dedicated test) | src/aegis/detect.py (detection rules) | Leo | exercised by tests/test_app.py; dedicated unit test to add | Compared periods, score, threshold, window | pending_review |
| DT-02 | Stale series | prototype_v1.8 (catalogue CC-1.2) | implemented (no dedicated test) | src/aegis/detect.py (detection rules) | Leo | exercised by tests/test_app.py; dedicated unit test to add | Repeated periods and rule threshold | pending_review |
| DT-03 | Cross-series consistency | prototype_v1.8 (catalogue CC-1.2) | implemented (no dedicated test) | src/aegis/detect.py (detection rules) | Leo | exercised by tests/test_app.py; dedicated unit test to add | Related values and comparison rule | pending_review |
| DT-04 | Peer divergence | prototype_v1.8 (catalogue CC-1.2) | implemented (no dedicated test) | src/aegis/detect.py (detection rules) | Leo | exercised by tests/test_app.py; dedicated unit test to add | Comparison group, period, values, range and alert limit | pending_review |
| EX-01 | Explanation completeness | prototype_v1.8 (catalogue CC-1.2) | implemented and tested | emira_explain_controls/explain.py: explain_all(), ex01(); called by src/aegis/pipeline.py stage 4 | Emira | tests/test_explain.py, tests/test_integration.py | Alert record | pending_review |
| RV-01 | Review completeness | prototype_v1.8 (catalogue CC-1.2) | implemented and tested | src/aegis/pipeline.py add_review() + app.py review form | Colombe / Imene | tests/test_app.py::test_review_rules_and_history | Status, reviewer, date, reason | pending_review |
| RV-02 | Deferred follow-up | prototype_v1.8 (catalogue CC-1.2) | planned (not in the code yet) | to add: review step (pipeline.py / app.py) | Colombe | to add | Decision traced in the log | pending_review |
| EV-01 | Evidence completeness | prototype_v1.8 (catalogue CC-1.2) | implemented and tested | src/aegis/evidence.py evaluate() | Basma | tests/test_evidence.py::test_full_run_is_complete, test_missing_review_field_is_reported_per_alert | Rate, numerator, denominator, exclusions, missing items | pending_review |
| EV-02 | Evidence blockers | prototype_v1.8 (catalogue CC-1.2) | implemented and tested | src/aegis/evidence.py evaluate() (blockers) | Basma | tests/test_evidence.py::test_missing_input_blocks_acceptance | List of blocking items | pending_review |
| EV-03 | Integrity re-check | prototype_v1.8 (catalogue CC-1.2) | implemented and tested | src/aegis/evidence.py verify() | Basma | tests/test_evidence.py::test_verify_detects_change_and_versions_are_kept | Recomputed hashes | pending_review |
| EV-04 | Reproduction | prototype_v1.8 (catalogue CC-1.2) | implemented and tested | src/aegis/replay.py compare_runs() | Basma | tests/test_evidence.py::test_replay_identical, tests/test_evidence_v2.py (tolerance equals this catalogue) | Comparison of identifiers and scores | pending_review |
| RV-03 | Accepted-proposal sampling | prototype_v1.8 (catalogue CC-1.2) | planned (not in the code yet) | to add: review step (pipeline.py / app.py) | Colombe | to add | Sample list, share | pending_review |
| HR-01 | Payroll vs HRIS headcount | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| HR-02 | Joiner / leaver consistency | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| HR-03 | Personal data minimisation | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| FIN-01 | Trial balance zero-sum | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| FIN-02 | Intercompany reconciliation | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| FIN-03 | FX rate validity | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| REG-01 | Regulatory taxonomy | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| REG-02 | Cross-template consistency | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| REG-03 | Default value usage | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |

Referenced: 31 controls. Active for BIS data: 22. Implemented and tested so far: 6.

## Open decisions

- OD-01 (EV-04): Replay tolerance - current choice: 1e-6 - decided, Basma with Emira
