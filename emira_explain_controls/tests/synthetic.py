"""A small, clean dataset shaped like the 2026-12-14 BIS extract, and one injected error at a time.

Four families per country, as in the real extract: total credit as a percentage of GDP, the
credit-to-GDP ratio, its trend, and the gap between the two. The gap is built as ratio - trend, so
the identity DT-03 checks holds exactly, and a test can break it on purpose.

The baseline must raise no alert at all: a test that injects one error then proves that the control
concerned reacts.
"""
from __future__ import annotations

import csv
import math
from pathlib import Path

COLUMNS = ["series_id", "dataset", "bis_series_key", "country", "country_name",
           "measure", "unit", "period", "value"]
COUNTRIES = [("DE", "Germany", 95.0, 118.0), ("ES", "Spain", 102.0, 125.0), ("FR", "France", 134.0, 165.0),
             ("GB", "United Kingdom", 105.0, 130.0), ("JP", "Japan", 146.0, 180.0), ("US", "United States", 99.0, 120.0)]
FAMILIES = {"TC_NF": "total_credit_ratio", "CG_RATIO": "ratio", "CG_TREND": "trend", "CG_GAP": "gap"}
FIRST, LAST = "1999-Q1", "2026-Q2"
UNIT = "770: Percentage of GDP"


def q_index(q: str) -> int:
    y, n = q.split("-Q")
    return int(y) * 4 + int(n) - 1


def q_name(i: int) -> str:
    return f"{i // 4}-Q{i % 4 + 1}"


def periods() -> list[str]:
    return [q_name(i) for i in range(q_index(FIRST), q_index(LAST) + 1)]


def values() -> dict[str, dict[str, float]]:
    """Smooth, deterministic series: no spike, no repeat, no peer divergence, exact identity."""
    out: dict[str, dict[str, float]] = {}
    for k, (code, _, tc0, ratio0) in enumerate(COUNTRIES):
        phase = 0.9 * k
        tc, ratio, trend, gap = {}, {}, {}, {}
        for t, p in enumerate(periods()):
            tc[p] = round(tc0 * (1.004 ** t) * (1 + 0.004 * math.sin(0.5 * t + phase)), 4)
            ratio[p] = round(ratio0 * (1.003 ** t) * (1 + 0.004 * math.sin(0.4 * t + phase)), 4)
            # the gap moves the same way in every country, so no country diverges from its peers
            trend[p] = round(ratio[p] - 8.0 * (1 + 0.2 * math.sin(0.35 * t)), 4)
            gap[p] = round(ratio[p] - trend[p], 4)
        out[f"TC_NF_{code}"] = tc
        out[f"CG_RATIO_{code}"] = ratio
        out[f"CG_TREND_{code}"] = trend
        out[f"CG_GAP_{code}"] = gap
    return out


def rows(vals: dict[str, dict[str, float]] | None = None) -> list[dict]:
    vals = values() if vals is None else vals
    names = {c: n for c, n, _, _ in COUNTRIES}
    out = []
    for sid, series in vals.items():
        family, _, code = sid.rpartition("_")
        dataset = "credit_non_financial_sector" if family == "TC_NF" else "credit_to_gdp_gaps"
        dim = {"TC_NF": "C", "CG_RATIO": "A", "CG_TREND": "B", "CG_GAP": "C"}[family]
        for p, v in series.items():
            out.append({"series_id": sid, "dataset": dataset,
                        "bis_series_key": f"Q:{code}:P:{dim}:770:WS_{'TC' if family == 'TC_NF' else 'CREDIT_GAP'}",
                        "country": code, "country_name": names[code], "measure": FAMILIES[family],
                        "unit": UNIT, "period": p, "value": f"{v}"})
    return out


def write(path: Path, rs: list[dict] | None = None, columns: list[str] | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns or COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rs if rs is not None else rows())
    return path
