"""Generate data/synthetic_test.csv: SYNTHETIC data for unit tests only (not BIS data).

2 countries (FR, DE) x 2 series types (credit level, credit-to-GDP ratio), 44 quarters
(2014-Q1 .. 2024-Q4) before injection, fixed seed. Injected anomalies (listed here for the
tests only; detect.py never reads this script):
  CREDIT_FR 2019-Q2 row deleted            -> AN01 middle
  RATIO_DE  2024-Q4 row deleted            -> AN01 last required period (High)
  RATIO_DE  2016-Q2 value emptied          -> AN01 kind missing_value
  CREDIT_DE 2018-Q3 row duplicated as is   -> AN02 identical
  RATIO_FR  2017-Q1 row duplicated, +5 pp  -> AN02 contradictory
  CREDIT_DE 2022-Q2 value x 1.15           -> AN03 spike
  RATIO_FR  2021-Q3 value - 6 pp           -> AN03 drop
"""
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 20261214


def build() -> pd.DataFrame:
    rng = np.random.default_rng(SEED)
    periods = [f"{y}-Q{q}" for y in range(2014, 2025) for q in range(1, 5)]
    rows = []
    for country, name, c0, r0 in [("FR", "France", 2400.0, 130.0), ("DE", "Germany", 2900.0, 95.0)]:
        level = c0
        for t, p in enumerate(periods):
            level *= 1.010 + rng.normal(0, 0.004)
            rows.append(dict(series_id=f"CREDIT_{country}", country=country, country_name=name,
                             dataset="SYNTHETIC_CREDIT", measure="credit", unit="USD bn", frequency="Q",
                             period=p, value=round(level, 2)))
        for t, p in enumerate(periods):
            ratio = r0 + 0.12 * t + rng.normal(0, 0.35)
            # half the rows use the compact period format to test normalisation
            rows.append(dict(series_id=f"RATIO_{country}", country=country, country_name=name,
                             dataset="SYNTHETIC_CREDIT", measure="ratio", unit="% of GDP", frequency="Q",
                             period=p.replace("-", "") if t % 2 else p, value=round(ratio, 2)))
    df = pd.DataFrame(rows)

    def loc(sid, p):
        return (df["series_id"] == sid) & (df["period"].str.replace("-", "") == p.replace("-", ""))

    df.loc[loc("CREDIT_DE", "2022-Q2"), "value"] = round(float(df.loc[loc("CREDIT_DE", "2022-Q2"), "value"].iloc[0]) * 1.15, 2)
    df.loc[loc("RATIO_FR", "2021-Q3"), "value"] = round(float(df.loc[loc("RATIO_FR", "2021-Q3"), "value"].iloc[0]) - 6, 2)
    df["value"] = df["value"].astype(object)
    df.loc[loc("RATIO_DE", "2016-Q2"), "value"] = ""
    dup_id = df.loc[loc("CREDIT_DE", "2018-Q3")].copy()
    dup_ct = df.loc[loc("RATIO_FR", "2017-Q1")].copy()
    dup_ct["value"] = round(float(dup_ct["value"].iloc[0]) + 5, 2)
    df = df.loc[~loc("CREDIT_FR", "2019-Q2") & ~loc("RATIO_DE", "2024-Q4")]
    df = pd.concat([df, dup_id, dup_ct], ignore_index=True)
    return df


if __name__ == "__main__":
    out = Path(__file__).with_name("synthetic_test.csv")
    build().to_csv(out, index=False)
    print(f"written {out}")
