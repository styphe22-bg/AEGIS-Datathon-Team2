import hashlib, json, re
from pathlib import Path
import pandas as pd

PIPELINE_COLUMNS = ["series_id", "dataset", "bis_series_key", "country", "country_name", "measure", "unit", "period", "value"]

def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

if __name__ == "__main__":
    ref_p = Path("data/reference/bis_reference_6countries.csv")
    test_p = Path("data/test/bis_test_6countries.csv")
    print("Reference SHA-256:", sha256_file(ref_p))
    print("Test SHA-256:     ", sha256_file(test_p))
