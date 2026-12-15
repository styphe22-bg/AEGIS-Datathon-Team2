"""Generate data/synthetic_shift_test.csv: SYNTHETIC data for the AN04 tests only (not BIS data).

Same two countries and two series types as make_synthetic.py (44 quarters 2014-Q1 .. 2024-Q4, fixed seed,
different from V1 so the series differ), no missing / duplicate / empty rows. Injected anomalies (known
here and in the tests only; the detectors never read this script):
  CREDIT_FR 2019-Q1 .. 2019-Q4  value x 1.20  (+20 % for 4 consecutive quarters)  -> AN04 up, duration 4
  RATIO_DE  2021-Q2 .. 2022-Q1  value x 0.75  (-25 % for 4 consecutive quarters)  -> AN04 down, duration 4
  RATIO_FR  2020-Q3             value + 8 pp   (one quarter only)                  -> AN03 only, NOT AN04
CREDIT_DE and the rest of the series are left clean.
"""
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 20261215


def build() -> pd.DataFrame:
    rng = np.random.default_rng(SEED)
    periods = [f"{y}-Q{q}" for y in range(2014, 2025) for q in range(1, 5)]
    rows = []
    for country, name, c0, r0 in [("FR", "France", 2400.0, 130.0), ("DE", "Germany", 2900.0, 95.0)]:
        level = c0
        for p in periods:
            level *= 1.010 + rng.normal(0, 0.004)
            rows.append(dict(series_id=f"CREDIT_{country}", country=country, country_name=name,
                             dataset="SYNTHETIC_CREDIT", measure="credit", unit="USD bn", frequency="Q",
                             period=p, value=round(level, 2)))
        for t, p in enumerate(periods):
            ratio = r0 + 0.12 * t + rng.normal(0, 0.35)
            rows.append(dict(series_id=f"RATIO_{country}", country=country, country_name=name,
                             dataset="SYNTHETIC_CREDIT", measure="ratio", unit="% of GDP", frequency="Q",
                             period=p, value=round(ratio, 2)))
    df = pd.DataFrame(rows)

    def scale(sid, first, last, factor):
        m = (df["series_id"] == sid) & (df["period"] >= first) & (df["period"] <= last)
        df.loc[m, "value"] = (df.loc[m, "value"] * factor).round(2)

    scale("CREDIT_FR", "2019-Q1", "2019-Q4", 1.20)
    scale("RATIO_DE", "2021-Q2", "2022-Q1", 0.75)
    m = (df["series_id"] == "RATIO_FR") & (df["period"] == "2020-Q3")
    df.loc[m, "value"] = (df.loc[m, "value"] + 8).round(2)
    return df


if __name__ == "__main__":
    out = Path(__file__).with_name("synthetic_shift_test.csv")
    build().to_csv(out, index=False)
    print(f"written {out}")
