# Review sheet - control validation and explanation check

Catalogue CC-2.1-T2.7, measured on 15 December 2026 against `data/test/bis_test_6countries.csv`.
Figures for the load, quality and first detection controls come from `run.py --config config/profile_bis.yaml`; figures for DT-05, DT-06 and DT-07 come from the combined detection module with the `detection` block of `config/profile_v2.yaml`.

The tool marks nothing as validated. Each line carries a proposed decision and the measurement behind it, so the control owner confirms or corrects rather than starting from a blank page. After ticking, set `validation_status` to `validated` in `controls.yaml`, bump the catalogue version and add a CHANGELOG line.

## 1. The 26 active controls

| Done | Control | Name | Proposed decision | Why |
|---|---|---|---|---|
| [ ] | LD-01 | Schema check | Validate as is | A missing column stops the run, as the catalogue says. |
| [ ] | LD-02 | Types and formats | Validate as is | A bad quarter and a non-numeric value both fail the control. |
| [ ] | LD-03 | Source integrity | Validate as is | Warning, not failure, when no hash was recorded at download: confirm that is what SG wants. |
| [ ] | LD-04 | Row count | Validate as is | 5136 rows, the size of the reference extract, tolerance 2 %. |
| [ ] | LD-05 | Data age (freshness) | Validate as is | 120 days is a team choice: one quarter plus publication lag. |
| [ ] | DQ-01 | Completeness | Validate, but OD-07 first | With detect.py the long history gives 1 missing-quarter alert, the real one. Through detect_all.py it gives 2425, because that module ignores the per-series start dates. |
| [ ] | DQ-02 | Uniqueness | Validate as is | The reference file has no duplicate key and the test file exactly its 2 injected ones. |
| [ ] | DQ-03 | Validity | Validate once OD-04 is settled | The ceiling of 400 on total credit raises 7 alerts on correct Japanese values (410.4), and the gap measure has no limit at all, so the control can never fire on it. |
| [ ] | DQ-04 | Timeliness | Validate as is | All 24 series reach 2026-Q2. |
| [ ] | DQ-05 | Reconciliation | Validate as is | No data input can unbalance it: every row falls into exactly one bucket. |
| [ ] | DQ-06 | Current quarter present | Validate as is | New. Catches the empty value of CG_RATIO_US at 2026-Q2 and marks the run not publishable. |
| [ ] | DT-01 | Unusual change | Do not validate yet | 204 point spikes, 113 of them on the trend series, which is smooth by construction. OD-02: a floor of 0.005 on the dispersion brings the total to 92 and the trend series to 1. |
| [ ] | DT-02 | Stale series | Validate as is | Catches the value repeated three quarters in CG_RATIO_ES. |
| [ ] | DT-03 | Cross-series consistency | Validate the new rule | The old implied-GDP rule could never fire on the new identifiers. The identity caught all 15 injected value errors on its own; largest residual on clean data 9.9e-5 against a tolerance of 2e-4. |
| [ ] | DT-04 | Peer divergence | To settle with Leo | 68 peer alerts. The peer group is one measure at a time, which is right, but the threshold still needs calibrating. |
| [ ] | DT-05 | Deviation from a rolling average | Validate as reusable | Asked for by the jury. Runs in the detection module (AN10, 52 alerts on the BIS pair) and, for series that can cross zero, in extra_controls (30). On this dataset it adds no detection beyond DT-01 and DT-03, which the catalogue says. |
| [ ] | DT-06 | Lasting shift (change-point) | To settle with Leo | CUSUM, 63 alerts on the BIS pair. It is the method that catches a one-way step DT-01 reports as a spike. Thresholds k=2 and h=8 are the usual starting values and need a pilot. |
| [ ] | DT-07 | Unusual quarter (machine learning) | Validate as a second opinion only | Isolation Forest, 48 alerts. Seed, versions and training window are recorded so a run replays. Its explanation says the model gives no reason; it must never be the sole ground for a decision. |
| [ ] | EX-01 | Explanation completeness | Validate as is | 333 alerts explained, longest text 54 words against a limit of 80, every figure recomputed from the data. |
| [ ] | RV-01 | Review completeness | Validate as is | Field names follow the code; a decision missing one is refused and nothing is written. |
| [ ] | RV-02 | Deferred follow-up | Validate, confirm the delays | Reminder the day after the target date and escalation after 5 days are team proposals; SG should set them. |
| [ ] | EV-01 | Evidence completeness | Validate as is | 95 % comes from the brief; the run reaches 100 %. |
| [ ] | EV-02 | Evidence blockers | Validate as is | Removing the input file blocks acceptance. |
| [ ] | EV-03 | Integrity re-check | Validate as is | A file changed after the run is detected. |
| [ ] | EV-04 | Reproduction | Validate as is | OD-01 settled at 1e-6; scores are stored to 4 decimals and the methods are deterministic. |
| [ ] | RV-03 | Accepted-proposal sampling | Validate, confirm the share | 80 % is a team proposal to be set after a pilot. The sample is drawn with a fixed seed so a replay draws the same one. |

The 9 layer-3 controls (HR, FIN, REG) stay illustrative: described, not run, shown as an extension of the method.

## 2. Explanations on the final data

333 alerts (AN01 2, AN02 2, AN03 204, AN04 4, AN05 1, AN06 68, AN07 15, MA_DEVIATION 30, VAL 7), all explained, longest text 54 words against a limit of 80, none falling back to the short version. Every figure quoted was recomputed from the input file and matches. The three methods added on 15 December (AN09, AN10, ML01) have templates too, checked by the team's own test.

| Done | Type | Explanation | Words |
|---|---|---|---|
| [ ] | AN01 | United States credit-to-GDP ratio: 2026-Q2 is flagged (missing value in an existing row). The configuration expects every quarter from the first to the latest expected period. Nothing can be checked for this quarter. This is a potential issue for review, not a confirmed error. | 44 |
| [ ] | AN02 | Germany credit-to-GDP ratio: 2020-Q2 appears 2 times with the same series and period. Only the first row was used. A duplicate can be counted twice in a report; check whether the file was loaded twice. | 35 |
| [ ] | AN03 | Germany credit-to-GDP ratio: the change in 2026-Q2 is 13.57 % against a typical -0.43 % over the previous 20 quarters (robust spread 0.55 %). Its score of 23.9 exceeds the alert limit of 3.5. The score is not a percentage or proof of an error. | 45 |
| [ ] | AN04 | France TC_NF_FR: from 2003-Q1 the level is about 1.44 % above its expected path for 3 quarters. A return to the expected level was observed. The entry change scores 4.53 against a limit of 3.5. A lasting shift can be a reclassification, a break or a loading error; compare with the preceding values. | 53 |
| [ ] | AN05 | Spain credit-to-GDP ratio: the value 164.07 is repeated unchanged in 3 consecutive quarters (2020-Q3 to 2021-Q1). The rule flags 2 or more repeats. The source may not have been refreshed. | 30 |
| [ ] | AN06 | France CG_GAP_FR: in 2001-Q1 the change is 314.76 % while the other countries' median is -16.45 % (spread 3.03 %). Its score of 53.85 exceeds the limit of 3.5. A country can diverge for real reasons; compare with the peer values shown. | 42 |
| [ ] | AN07 | Germany credit-to-GDP ratio: in 2026-Q2 the identity ratio - trend - gap does not hold: the three published values leave 18 instead of zero, beyond the rounding tolerance of 0.0002. One of the three related values is wrong; the related series are shown. | 43 |
| [ ] | MA_DEVIATION | United Kingdom TC_NF_GB: in 1967-Q3 the value is 19.33 % away from the average of the previous 6 quarters (124.27), beyond the tolerance of 15. A lasting economic movement can do this; compare with the preceding quarters. | 37 |
| [ ] | VAL | Japan TC_NF_JP: the value 406.5 for 2020-Q3 is outside the documented limits (0 to 400). It was excluded from detection. Check the source value and its unit. | 27 |

## 3. To settle with the team, in this order

1. **OD-07, blocking for a demo on the BIS pair.** `detect.quality` raises 1 missing-quarter alert on the BIS test file; the combined module raises 2425, because its own missing-period rule ignores the per-series start dates that `config/profile_bis.yaml` lists. Those alerts carry no observations, so 2404 explanations come out incomplete. Leo.
2. **OD-05.** Three settings files and two pipelines. Only `profile_v2.yaml` carries the detection methods and only `profile_bis.yaml` carries the BIS extract, so a run of the BIS pair uses the methods' default thresholds rather than the documented ones. Merging the two settles it. Stephen.
3. **OD-02.** A floor on the dispersion of the robust z-score removes 112 of the 113 spikes on the trend series. Leo.
4. **OD-06.** The module reports AN09, AN10 and ML01 all under control DT-01, so four methods answer to one control. The catalogue now gives each its own. Leo.
5. **OD-04.** The ceiling on `total_credit_ratio` flags 7 correct Japanese values, and `gap` has no limit at all. Proposal: 500, and -100 to 100. Colombe.
6. Nature: 26 generic controls and 9 specific extensions, that is 74 % generic. Reaching 80 % means adding generic controls or keeping two illustrative extensions per domain instead of three. A presentation choice.
