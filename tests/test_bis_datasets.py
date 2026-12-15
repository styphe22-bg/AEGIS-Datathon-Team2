from pathlib import Path
import pandas as pd

EXPECTED_COLS = [
    "series_id", "dataset", "bis_series_key", "country", "country_name",
    "measure", "unit", "period", "value"
]

def test_schema_no_ref_duplicates_and_period_start():
    ref_p = Path("data/reference/bis_reference_6countries.csv")
    test_p = Path("data/test/bis_test_6countries.csv")
    assert ref_p.exists() and test_p.exists()
    ref = pd.read_csv(ref_p, dtype={"value": str})
    test = pd.read_csv(test_p, dtype={"value": str})
    assert list(ref.columns) == EXPECTED_COLS
    assert list(test.columns) == EXPECTED_COLS
    assert ref.duplicated(subset=["series_id", "period"]).sum() == 0
    assert ref["period"].min() >= "2014-Q1"
    assert test["period"].min() >= "2014-Q1"
    assert ref["series_id"].nunique() == 24
