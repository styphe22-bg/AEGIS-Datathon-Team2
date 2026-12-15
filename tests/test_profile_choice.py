"""Choosing the settings file from the measures of an uploaded CSV, and the clear message for an unknown measure."""
import csv
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from aegis import pipeline as pl  # noqa: E402


def write_csv(path, measures):
    rows = [dict(zip(pl.COLUMNS, [f"S_{m}", "d", "k", "FR", "France", m, "u", "2020-Q1", "1.0"])) for m in measures]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=pl.COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return path


def test_credit_and_ratio_use_the_default_settings(tmp_path):
    assert pl.pick_profile(write_csv(tmp_path / "a.csv", ["credit", "ratio"])) == pl.PROFILE_CHOICES[0]


def test_gap_trend_and_total_credit_ratio_use_the_four_series_settings(tmp_path):
    f = write_csv(tmp_path / "b.csv", ["gap", "ratio", "trend", "total_credit_ratio"])
    assert pl.pick_profile(f) == pl.PROFILE_CHOICES[1]


def test_unknown_measure_falls_back_and_is_named_by_the_run(tmp_path):
    f = write_csv(tmp_path / "c.csv", ["credit", "mystery"])
    assert pl.pick_profile(f) == pl.PROFILE_CHOICES[0]
    with pytest.raises(Exception, match="mystery"):
        pl.run_pipeline(f, profile_path=pl.pick_profile(f), runs_root=tmp_path / "runs")


def test_four_series_file_runs_to_the_end(tmp_path):
    src = ROOT / "data" / "test.csv"
    rows = list(csv.DictReader(open(src, newline="", encoding="utf-8")))
    for r in rows[:60]:  # same data under a measure only the four-series settings know
        r["measure"] = "gap" if r["measure"] == "credit" else r["measure"]
    f = tmp_path / "d.csv"
    with open(f, "w", newline="", encoding="utf-8") as h:
        w = csv.DictWriter(h, fieldnames=pl.COLUMNS)
        w.writeheader()
        w.writerows(rows)
    assert pl.pick_profile(f) == pl.PROFILE_CHOICES[1]
    out = pl.run_pipeline(f, profile_path=pl.pick_profile(f), runs_root=tmp_path / "runs")
    assert (out / "manifest.json").exists()
