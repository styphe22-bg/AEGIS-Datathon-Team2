# AEGIS ML detector (ML01) — V1.1, EXPERIMENTAL

`detect_ml.py` adds an unsupervised **Isolation Forest** (scikit-learn) next to AN01–AN03. `detect.py` is **unchanged** (same SHA-256 as V1.0). The ML detector is optional: without scikit-learn, V1.0 behaves as before.

**Provisional codes (to agree with Emira before integration):** anomaly `ML01`, control `DT-ML-01`, reason `ML_OUTLIER`.

## Method
1. Same quarterly changes as AN03 (log for credit, pp for ratios), consecutive quarters only.
2. Features per change, from the previous 20 changes only: `z = (change − median)/s`, `z_prev` (previous change, same scaling), `s_ratio = s / median of the series' past s`, with `s = 1.4826 × MAD` (robust).
3. **Walk-forward, causal**: every 4 quarters the forest (200 trees, `random_state=42`) is refitted on feature rows of periods strictly before the block, shared across series, then scores the block. No future data (tested).
4. Score = `−score_samples` in (0,1): ~0.5 normal, towards 1 isolated. Alert if ≥ 0.65 (High ≥ 0.75). Both values are initial assumptions, not calibrated and not SG thresholds.
5. Each ML01 alert records features, model parameters, training size, `train_until`, library versions and a link to the AN03 alert covering the same period (`linked_an03_alert_id`).

## Real results (synthetic data, 14/12/2026)
- Tests: **43 passed** (35 V1.0 + 8 ML), 0 failed, 0 skipped.
- Run: 10 alerts = AN01 3, AN02 2, AN03 4, **ML01 1**. `alerts.json` SHA-256 `7bab846d…` identical over 2 runs.
- ML01 alert: CREDIT_DE 2022-Q3, score 0.765 (High) = the **reversal quarter** of the injected CREDIT_DE 2022-Q2 spike, already attached to the AN03 alert. No ML alert is independent of AN03.
- ML01 did **not** flag the injected spike itself (z = 51, ML score 0.58) nor the RATIO_FR drop: an Isolation Forest does not extrapolate far beyond the range seen in training, so very large moves saturate. AN03 (median/MAD) is better for such extremes.
- First attempt (std-based spread) gave 13 alerts, 11 of them artefacts (an old outlier inflated the spread for 20 quarters). Replaced by the MAD-based spread above.

## Interpretation and limits
- On this synthetic data the ML detector **adds no independent finding**; it mostly confirms AN03. This is a result, not a defect: single-series changes are what AN03 already models.
- Expected value of ML: multivariate patterns (peer/cross-series divergence), which V1.1 does not yet implement.
- Score not comparable with AN03 scores; not a probability; never a confirmed error.
- Pooled model, small training set (90 rows at best on this data); needs checking on BIS data volumes.
- Higher explainability cost than AN03: use `features` and `linked_an03_alert_id` in explanations.

## Run
```bash
pip install -r requirements.txt
python detect_ml.py --input data/synthetic_test.csv --output alerts.json --run-id RUN-DEMO-001 --config config/detection_config.json --report detection_report.json
python -m pytest -v tests/
```
Python: `from detect_ml import run_detection_ml_report` (same signature as `detect.run_detection_report`). Config key `ml` (enabled, window, n_estimators, random_state, refit_every, min_train_rows, threshold, high_from). `ml.enabled=false` returns the V1.0 result.
