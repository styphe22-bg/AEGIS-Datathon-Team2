# AEGIS persistent-shift detector (AN04) — V1.2

`detect_cusum.py` adds **AN04 – Persistent shift** next to AN01–AN03 (`detect.py`, unchanged, same SHA-256 as V1.0) and the optional ML01 (`detect_ml.py`, unchanged). It needs only pandas and numpy.

**Codes:** anomaly `AN04`, control `DT-01`, reason `PERSISTENT_SHIFT`. They are the codes of the prototype catalogue (same control as AN03). To be confirmed in Emira's `controls.yaml` before `explain.py` relies on them.

## What it detects
A level that leaves its usual path and **stays away for several quarters** (brief, Appendix A.1: "Persistent shift – detect lasting changes in values – High beyond the set duration"; injected error "sustained change in level": 4 consecutive quarters shifted by 15–30 %). A spike that comes back the next quarter stays an AN03 alert: AN04 needs at least `min_duration` shifted quarters.

## Method (deterministic, no randomness, no ML)
1. Quarter-on-quarter change: log for credit levels, difference for ratios, consecutive quarters only. A missing quarter cuts the series into **runs**; each run is analysed on its own.
2. Reference: median and robust spread (`1.4826 × MAD`) of the 20 changes before the point tested; `z = (change − median) / spread`.
3. **Two-sided Page CUSUM** on `z`: `S+ = max(0, S+ + z − k)`, `S− = max(0, S− − z − k)`. When a statistic leaves 0, an *excursion* starts and the **reference is frozen** (the shift cannot contaminate it). Confirmed when a statistic exceeds `h`.
4. **Persistence:** `D` = cumulated `(change − median)` since the excursion started = deviation of the level from the reference path. The shifted period is the run of quarters where `|D|` stays ≥ 50 % of its maximum. It ends when the level comes back (reverse jump), after `max_duration` quarters, or at the end of the data.
5. Alert if the shifted period lasts ≥ `min_duration` quarters. **Alert period = first shifted quarter.** High from `high_from_duration` quarters, else Medium.
6. Causal: an alert uses data up to the end of the shifted period (or of the data), never later data.

Why not a CUSUM on the level itself? Tested first: credit levels behave like a random walk, so the level drifts away from any extrapolated trend and nearly every clean series raised an alert. Cumulating the *changes* since the break date avoids this.

## Parameters (config key `cusum`; initial assumptions, not SG thresholds)
| Parameter | Default | Meaning |
|---|---|---|
| `k` / `h` | 2.0 / 8.0 | CUSUM allowance / decision interval, in robust spreads |
| `window`, `min_history` | 20, 12 | changes used for the reference; minimum inside one run |
| `min_duration` | 2 | quarters the level must stay shifted |
| `high_from_duration` | 4 | High from this many quarters (the "set duration" of the brief: **to confirm**) |
| `max_duration` | 12 | excursion closed after this many quarters (reference refreshed) |
| `end_frac` | 0.5 | still shifted while `|D|` ≥ this share of its maximum |
| `enabled` | true | `false` returns the V1.1 result without AN04 |

`k`, `h`, `min_history` were chosen on **simulated clean series** (credit-like random walk, ratio-like trend + noise), not on BIS data and not on the injected-error register.

## Real results (synthetic data, 14/12/2026)
- Tests: **72 passed** (35 V1.0 + 8 ML + 29 AN04), 0 failed, 0 skipped.
- `data/synthetic_shift_test.csv` (generator `data/make_synthetic_shift.py`): CREDIT_FR +20 % for 4 quarters from 2019-Q1 → AN04 up, duration 4, shift +19.8 %, High. RATIO_DE −25 % for 4 quarters from 2021-Q2 → AN04 down, duration 4, −24.49 points, High. A one-quarter spike (RATIO_FR 2020-Q3, +8 pp) → **AN03 only**, no AN04.
- On the V1.0 demo data (`synthetic_test.csv`): 0 AN04 and the 9 alerts of V1.0 unchanged (same `alerts.json` SHA-256 `c631c784…`).
- Simulation with the real engine, 400 series per type, shifts of 15–30 % over 4 quarters at random positions: detected **100 %** (credit and ratio), duration exactly 4 in 100 %, false positives on clean series 0.5 % (credit) and 0 % (ratio), single-quarter spike reported as AN04 0 %, permanent step detected 100 %.
- Sensitivity (200 series per cell, 4 quarters shifted): 1 % → 0 %, 2 % → 7–8 %, 3 % → 30–33 %, 5 % → 83–91 %, 8 % and above → 100 %. The detector targets **large** shifts; small ones are missed by design (`k=2`, `h=8`).

## Limits
- Simulated data only; thresholds not calibrated on BIS series, whose noise is smoother. Re-check `k`, `h` on Imene's `reference.csv` before relying on the sensitivity above.
- The alert is dated at the first shifted quarter, but it is only produced once the shift has lasted `min_duration` quarters or ended: it is a retrospective alert.
- A permanent step is also reported (ongoing, High) and is flagged by AN03 on its first quarter: this overlap is intended and recorded in `linked_an03_alert_ids`.
- Runs shorter than `min_history + 1` changes are not evaluated (listed in `report["cusum"]["coverage"]`, `evaluable: false`). A missing quarter splits a run, so a shift spanning a gap can be missed or split.
- A slow drift of the growth rate is also an AN04 candidate (the CUSUM accumulates it), but this was not tested.
- AN04 is a suggestion for human review, never a confirmed error. Nothing is corrected automatically.

## Run
```bash
pip install -r requirements.txt
python detect_cusum.py --input data/synthetic_shift_test.csv --output alerts.json --run-id RUN-DEMO-001 --config config/detection_config.json --report detection_report.json
python detect_cusum.py ... --with-ml        # also the experimental ML01 (needs scikit-learn)
python -m pytest -v tests/
```
Python: `from detect_cusum import run_detection, run_detection_all_report` (same signatures as `detect.run_detection` / `run_detection_report`; the report adds a `cusum` block with the effective parameters and the coverage per series).
