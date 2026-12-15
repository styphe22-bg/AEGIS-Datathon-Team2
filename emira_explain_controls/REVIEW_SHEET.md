# Review sheet - control validation and explanation check

For Emira (control owner). Nothing is marked validated by the tool: the person who validates ticks and signs. Update `validation_status` in `controls.yaml` only after the box is ticked, then bump the catalogue version and add a CHANGELOG line.

## 1. The 22 active controls

Checked by the tool: the parameters equal `config/profile.yaml` (`python profile_sync.py`), the module exists, and the rule text was compared with the code.

| Done | Control | Rule (short) | Parameters | In the code | To confirm by the owner |
|---|---|---|---|---|---|
| [ ] | LD-01 | Schema check | `{"required_columns": ["series_id", "dataset", "bis_series_key", "count` | implemented (no dedicated test) | Stop-the-run behaviour is what SG expects |
| [ ] | LD-02 | Types and formats | `{"period_pattern": "^\\d{4}-Q[1-4]$"}` | implemented (no dedicated test) | Stop-the-run behaviour is what SG expects |
| [ ] | LD-03 | Source integrity | `{"algorithm": "SHA-256"}` | implemented (no dedicated test) | Stop-the-run behaviour is what SG expects |
| [ ] | LD-04 | Row count | `{"expected_rows": 600, "row_tolerance_pct": 2}` | implemented (no dedicated test) | Stop-the-run behaviour is what SG expects |
| [ ] | LD-05 | Data age (freshness) | `{"max_data_age_days": 120}` | implemented (no dedicated test) | Stop-the-run behaviour is what SG expects |
| [ ] | DQ-01 | Completeness | `{"frequency": "quarterly", "expected_first_period": "2014-Q1", "expect` | implemented (no dedicated test) | Severity and the alert-per-row rule |
| [ ] | DQ-02 | Uniqueness | `{"key": ["series_id", "period"], "alert_from": 2}` | implemented (no dedicated test) | Severity and the alert-per-row rule |
| [ ] | DQ-03 | Validity | `{"value_limits": {"credit": [0, null], "ratio": [0, 400]}}` | implemented (no dedicated test) | Severity and the alert-per-row rule |
| [ ] | DQ-04 | Timeliness | `{"expected_last_period": "2026-Q2"}` | implemented (no dedicated test) | Severity and the alert-per-row rule |
| [ ] | DQ-05 | Reconciliation | `{}` | implemented (no dedicated test) | Severity and the alert-per-row rule |
| [ ] | DT-01 | Unusual change | `{"window": 20, "min_history": 8, "threshold": 3.5, "high_from": 6, "sh` | implemented (no dedicated test) | Threshold and the severity bands |
| [ ] | DT-02 | Stale series | `{"min_repeats": 2}` | implemented (no dedicated test) | Threshold and the severity bands |
| [ ] | DT-03 | Cross-series consistency | `{"left_prefix": "CREDIT_", "right_prefix": "RATIO_", "tolerance_pct": ` | implemented (no dedicated test) | Threshold and the severity bands |
| [ ] | DT-04 | Peer divergence | `{"threshold": 3.5, "min_group": 5, "min_spread": 0.0075}` | implemented (no dedicated test) | Threshold and the severity bands |
| [ ] | EX-01 | Explanation completeness | `{"max_words": 80}` | implemented and tested | 80-word limit, fixed templates |
| [ ] | RV-01 | Review completeness | `see controls.yaml (aligned with STATUS_FIELDS)` | implemented and tested | Required fields per status |
| [ ] | RV-02 | Deferred follow-up | `{"reminder_after_days": 0, "escalate_after_days": 5}` | planned (not in the code yet) | Required fields per status |
| [ ] | EV-01 | Evidence completeness | `{"min_completion_pct": 95}` | implemented and tested | Blocking items and the 95 % limit |
| [ ] | EV-02 | Evidence blockers | `{"blocking_items": ["input_data", "configuration", "software_versions"` | implemented and tested | Blocking items and the 95 % limit |
| [ ] | EV-03 | Integrity re-check | `{"algorithm": "SHA-256"}` | implemented and tested | Blocking items and the 95 % limit |
| [ ] | EV-04 | Reproduction | `{"score_tolerance": 1e-06}` | implemented and tested | Blocking items and the 95 % limit |
| [ ] | RV-03 | Accepted-proposal sampling | `{"max_accepted_unchanged_pct": 80}` | planned (not in the code yet) | Required fields per status |

Gaps to close before the demo: RV-02 and RV-03 are in the catalogue but not in the code. Either implement them (small) or present them as designed, not run.

## 2. Explanations compared with the data

Run: `python run.py --input data/test.csv` gives 44 alerts, all `complete`, all at most 80 words. The numbers in the text were recomputed from `data/test.csv`:
change in % (AN03, AN06), implied GDP change (AN07), repeated values and counts (AN05), reversal quarter (AN03). All 44 match. Open the chart of each alert below and look at it once.

| Done | Alert | Text | Words |
|---|---|---|---|
| [ ] | AN04-CREDIT_DE-2019Q1 | Germany credit to the private non-financial sector: from 2019-Q1 the level is about 20.57 % above its expected path for 4 quarters. A return to the expected level was observed. The entry change scores 37.87 against a limit of 3.5. A lasting shift can be a reclassification, a break or a loading error; compare with the preceding values. | 58 |
| [ ] | AN03-CREDIT_US-2021Q3 | United States credit to the private non-financial sector: the change in 2021-Q3 is 10.62 % against a typical 1.18 % over the previous 20 quarters (robust spread 0.4 %). Its score of 22.07 exceeds the alert limit of 3.5, and the value reverses in 2021-Q4. The score is not a percentage or proof of an error. | 56 |
| [ ] | AN07-CREDIT_DE-2019Q1 | Germany credit to the private non-financial sector: between 2018-Q4 and 2019-Q1, credit and its ratio imply a GDP change of 21.01 %, beyond the documented tolerance of ±6 %. One related value may have changed without the other. | 38 |
| [ ] | AN02-RATIO_FR-2016Q4 | France credit-to-GDP ratio: 2016-Q4 appears 2 times with the same series and period. Only the first row was used. A duplicate can be counted twice in a report; check whether the file was loaded twice. | 35 |
| [ ] | AN01-CREDIT_IT-2026Q2 | Italy credit to the private non-financial sector: 2026-Q2 is flagged (latest expected quarter absent). The configuration expects every quarter from the first to the latest expected period. Nothing can be checked for this quarter. This is a potential issue for review, not a confirmed error. | 45 |
| [ ] | VAL-RATIO_ES-2020Q4 | Spain credit-to-GDP ratio: the value -15 for 2020-Q4 is outside the documented limits (0 to 400). It was excluded from detection. Check the source value and its unit. | 28 |
| [ ] | AN06-CREDIT_DE-2020Q1 | Germany credit to the private non-financial sector: in 2020-Q1 the change is -15.76 % while the other countries' median is 0.37 % (spread 0.75 %). Its score of 24.81 exceeds the limit of 3.5. A country can diverge for real reasons; compare with the peer values shown. | 47 |
| [ ] | AN05-CREDIT_GB-2015Q2 | United Kingdom credit to the private non-financial sector: the value 2993.6 is repeated unchanged in 3 consecutive quarters (2015-Q2 to 2015-Q4). The rule flags 2 or more repeats. The source may not have been refreshed. | 35 |

Wording to judge by eye: does each text say only what the chart shows, and keep the 'for review, not a confirmed error' tone?

## 3. Things to tell the team

- Leo / Stephen: the pipeline uses `src/aegis/detect.py`. The folder `detection/` (V1.2 with CUSUM and ML) is not called by `run.py`. Decide which one is the detector shown to the jury.
- Same two: a one-way step that never reverses is reported as AN03, not AN04 (see DT-01). A CUSUM method would catch it.
- Two AN04 alerts overlap on RATIO_IT (2020-Q2 and 2020-Q3). Real data, but the reviewer sees two alerts for one episode.
- Root `controls_catalogue.csv` is the old v1 file. Replace it with the generated one or delete it; nothing reads it.
