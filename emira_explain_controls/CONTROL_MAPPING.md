# Control mapping - CC-1.2-T2.2

Generated from controls.yaml by scripts/export_catalogue.py. Do not edit by hand.

| Control | Name | Source | Implementation | Module | Owner | Test | Evidence produced | Validation |
|---|---|---|---|---|---|---|---|---|
| LD-01 | Schema check | prototype_v1.8 (catalogue CC-1.2) | planned | load step in run.py | Stephen / Imene | to add by the owner | Column list, check result | pending_review |
| LD-02 | Types and formats | prototype_v1.8 (catalogue CC-1.2) | planned | load step in run.py | Stephen / Imene | to add by the owner | Counts, check result | pending_review |
| LD-03 | Source integrity | prototype_v1.8 (catalogue CC-1.2) | planned | load step in run.py | Stephen / Imene | to add by the owner | SHA-256 of the file, source URL, download date | pending_review |
| LD-04 | Row count | prototype_v1.8 (catalogue CC-1.2) | planned | load step in run.py | Stephen / Imene | to add by the owner | Row count, expected count | pending_review |
| LD-05 | Data age (freshness) | prototype_v1.8 (catalogue CC-1.2) | planned | load step in run.py | Stephen / Imene | to add by the owner | Download date, run date, age | pending_review |
| DQ-01 | Completeness | prototype_v1.8 (catalogue CC-1.2) | planned | detect.py (quality rules) | Leo | to add by the owner | Expected and available periods | pending_review |
| DQ-02 | Uniqueness | prototype_v1.8 (catalogue CC-1.2) | planned | detect.py (quality rules) | Leo | to add by the owner | Duplicate rows and identifying fields | pending_review |
| DQ-03 | Validity | prototype_v1.8 (catalogue CC-1.2) | planned | detect.py (quality rules) | Leo | to add by the owner | Value, limits | pending_review |
| DQ-04 | Timeliness | prototype_v1.8 (catalogue CC-1.2) | planned | detect.py (quality rules) | Leo | to add by the owner | Latest period per series | pending_review |
| DQ-05 | Reconciliation | prototype_v1.8 (catalogue CC-1.2) | planned | detect.py (quality rules) | Leo | to add by the owner | Row bridge | pending_review |
| DT-01 | Unusual change | prototype_v1.8 (catalogue CC-1.2) | planned | detect.py | Leo | to add by the owner | Compared periods, score, threshold, window | pending_review |
| DT-02 | Stale series | prototype_v1.8 (catalogue CC-1.2) | planned | detect.py | Leo | to add by the owner | Repeated periods and rule threshold | pending_review |
| DT-03 | Cross-series consistency | prototype_v1.8 (catalogue CC-1.2) | planned | detect.py | Leo | to add by the owner | Related values and comparison rule | pending_review |
| DT-04 | Peer divergence | prototype_v1.8 (catalogue CC-1.2) | planned | detect.py | Leo | to add by the owner | Comparison group, period, values, range and alert limit | pending_review |
| EX-01 | Explanation completeness | prototype_v1.8 (catalogue CC-1.2) | implemented and tested | explain.py: explain_all(), ex01() | Emira | tests/test_explain.py, tests/test_integration.py | Alert record | pending_review |
| RV-01 | Review completeness | prototype_v1.8 (catalogue CC-1.2) | planned | app.py | Colombe | to add by the owner | Status, reviewer, date, reason | pending_review |
| RV-02 | Deferred follow-up | prototype_v1.8 (catalogue CC-1.2) | planned | app.py | Colombe | to add by the owner | Decision traced in the log | pending_review |
| EV-01 | Evidence completeness | prototype_v1.8 (catalogue CC-1.2) | planned | evidence.py | Basma | to add by the owner | Rate, numerator, denominator, exclusions, missing items | pending_review |
| EV-02 | Evidence blockers | prototype_v1.8 (catalogue CC-1.2) | planned | evidence.py | Basma | to add by the owner | List of blocking items | pending_review |
| EV-03 | Integrity re-check | prototype_v1.8 (catalogue CC-1.2) | planned | evidence.py | Basma | to add by the owner | Recomputed hashes | pending_review |
| EV-04 | Reproduction | prototype_v1.8 (catalogue CC-1.2) | planned | evidence.py | Basma | to add by the owner | Comparison of identifiers and scores | pending_review |
| RV-03 | Accepted-proposal sampling | prototype_v1.8 (catalogue CC-1.2) | planned | app.py | Colombe | to add by the owner | Sample list, share | pending_review |
| HR-01 | Payroll vs HRIS headcount | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| HR-02 | Joiner / leaver consistency | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| HR-03 | Personal data minimisation | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| FIN-01 | Trial balance zero-sum | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| FIN-02 | Intercompany reconciliation | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| FIN-03 | FX rate validity | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| REG-01 | Regulatory taxonomy | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| REG-02 | Cross-template consistency | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |
| REG-03 | Default value usage | prototype_v1.8 (catalogue CC-1.2) | not executed (illustrative, outside BIS data) |  |  |  | to be defined | illustrative |

Referenced: 31 controls. Active for BIS data: 22. Implemented and tested so far: 1.

## Open decisions

- OD-01 (EV-04): Replay tolerance - current choice: 1e-6, provided evidence.py stores unrounded scores - to confirm, Basma with Emira
