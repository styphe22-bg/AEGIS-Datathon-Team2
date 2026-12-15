import pandas as pd

EXPECTED_COLS = ["series_id", "dataset", "bis_series_key", "country", "country_name", "measure", "unit", "period", "value"]

def test_schema_and_no_ref_duplicates():
    ref = pd.read_csv("data/reference/bis_reference_6countries.csv", dtype={"value": str})
    test = pd.read_csv("data/test/bis_test_6countries.csv", dtype={"value": str})
    assert list(ref.columns) == EXPECTED_COLS
    assert list(test.columns) == EXPECTED_COLS
    assert ref.duplicated(subset=["series_id", "period"]).sum() == 0
