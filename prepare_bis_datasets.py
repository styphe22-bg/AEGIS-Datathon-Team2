import hashlib
import json
from pathlib import Path
import pandas as pd

PIPELINE_COLUMNS = [
    "series_id", "dataset", "bis_series_key", "country", "country_name",
    "measure", "unit", "period", "value"
]
DEFAULT_COUNTRIES = ["DE", "ES", "FR", "GB", "JP", "US"]
DEFAULT_START_PERIOD = "2014-Q1"

def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def build_reference_dataframe(
    tc_csv: Path,
    cg_csv: Path,
    countries: list[str] = DEFAULT_COUNTRIES,
    start_period: str = DEFAULT_START_PERIOD,
) -> pd.DataFrame:
    tc_raw = pd.read_csv(tc_csv, dtype=str)
    cg_raw = pd.read_csv(cg_csv, dtype=str)

    tc_sub = tc_raw[
        tc_raw["FREQ:Frequency"].fillna("").str.startswith("Q")
        & tc_raw["BORROWERS_CTY:Borrowers' country"].fillna("").str[:2].isin(countries)
        & (tc_raw["TC_BORROWERS:Borrowing sector"] == "C: Non financial sector")
        & (tc_raw["UNIT_TYPE:Unit type"] == "770: Percentage of GDP")
        & (tc_raw["TIME_PERIOD:Time period or range"].fillna("") >= start_period)
    ].copy()

    cg_sub = cg_raw[
        cg_raw["FREQ:Frequency"].fillna("").str.startswith("Q")
        & cg_raw["BORROWERS_CTY:Borrowers' country"].fillna("").str[:2].isin(countries)
        & (cg_raw["TIME_PERIOD:Time period or range"].fillna("") >= start_period)
    ].copy()

    rows = []
    for _, r in tc_sub.iterrows():
        cty = str(r["BORROWERS_CTY:Borrowers' country"])[:2]
        cty_name = str(r["BORROWERS_CTY:Borrowers' country"]).split(":", 1)[1].strip()
        rows.append({
            "series_id": f"TC_NF_{cty}",
            "dataset": "credit_non_financial_sector",
            "bis_series_key": f"Q:{cty}:C:C:770:WS_TC",
            "country": cty,
            "country_name": cty_name,
            "measure": "total_credit_ratio",
            "unit": str(r["UNIT_TYPE:Unit type"]),
            "period": str(r["TIME_PERIOD:Time period or range"]),
            "value": "" if pd.isna(r["OBS_VALUE:Observation Value"]) else str(r["OBS_VALUE:Observation Value"]),
        })

    for _, r in cg_sub.iterrows():
        cty = str(r["BORROWERS_CTY:Borrowers' country"])[:2]
        cty_name = str(r["BORROWERS_CTY:Borrowers' country"]).split(":", 1)[1].strip()
        dtype_code = str(r["CG_DTYPE:Credit gap data type"]).split(":", 1)[0].strip()
        if dtype_code == "A":
            sid, meas = f"CG_RATIO_{cty}", "ratio"
        elif dtype_code == "B":
            sid, meas = f"CG_TREND_{cty}", "trend"
        elif dtype_code == "C":
            sid, meas = f"CG_GAP_{cty}", "gap"
        else:
            sid, meas = f"CG_{dtype_code}_{cty}", "credit"
        rows.append({
            "series_id": sid,
            "dataset": "credit_to_gdp_gaps",
            "bis_series_key": f"Q:{cty}:P:{dtype_code}:770:WS_CREDIT_GAP",
            "country": cty,
            "country_name": cty_name,
            "measure": meas,
            "unit": str(r["UNIT_MEASURE:Unit of measure"]),
            "period": str(r["TIME_PERIOD:Time period or range"]),
            "value": "" if pd.isna(r["OBS_VALUE:Observation Value"]) else str(r["OBS_VALUE:Observation Value"]),
        })

    df = pd.DataFrame(rows, columns=PIPELINE_COLUMNS)
    df = df.sort_values(["series_id", "period"]).reset_index(drop=True)
    return df

if __name__ == "__main__":
    tc_path = Path("data/raw/WS_TC_csv_flat.csv")
    cg_path = Path("data/raw/WS_CREDIT_GAP_csv_flat.csv")
    out_ref = Path("data/reference/bis_reference_6countries.csv")
    out_ref.parent.mkdir(parents=True, exist_ok=True)
    ref_df = build_reference_dataframe(tc_path, cg_path)
    ref_df.to_csv(out_ref, index=False, lineterminator="\n")
    print("Generated:", out_ref, "rows:", len(ref_df), "SHA-256:", sha256_file(out_ref))
