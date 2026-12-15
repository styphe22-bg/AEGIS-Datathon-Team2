"""AEGIS ML detector (V1.1, experimental): Isolation Forest on quarterly changes.

Complementary to the rule/statistical detectors of detect.py (which is NOT modified).
Alert type ML01 / control DT-ML-01 / reason code ML_OUTLIER. These codes are PROVISIONAL:
they must be agreed with Emira (controls.yaml) before integration in the explanation module.

Design
------
* Unsupervised: no labels, and the error register is never read.
* Causal walk-forward: every `refit_every` quarters the model is refitted on feature rows of
  periods strictly BEFORE the scoring block; rows of the block are scored with that model.
  No future data. The model is shared across series (pooled), features are scale-free.
* Features of a change c_t (log or pp difference, consecutive quarters only), computed from the
  `window` changes preceding t:  z = (c_t - median) / s,  z_prev = (c_{t-1} - median) / s,
  s_ratio = s / median(past s of the series), with s = 1.4826 x MAD of the history (robust: a past outlier does not inflate it).
* Score = Isolation Forest anomaly score in (0, 1) = -score_samples (0.5 ~ normal, -> 1 isolated).
* Deterministic: fixed random_state. Same input + config -> same alerts.
* An ML alert is a statistical suggestion for human review, never a confirmed error.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

import detect

try:  # scikit-learn is an optional dependency of the engine
    import sklearn
    from sklearn.ensemble import IsolationForest
except ImportError:  # pragma: no cover
    IsolationForest = None
    sklearn = None

ML_VERSION = "1.0.0"
detect.METHODS["ML01"] = ("DT-ML-01", "ML_OUTLIER",
                          "Isolation Forest on robust-normalised quarterly changes (walk-forward)", ML_VERSION)

ML_DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "window": 20,            # past changes used to build features
    "min_history": 8,        # same as AN03
    "n_estimators": 200,
    "random_state": 42,
    "refit_every": 4,        # quarters between refits
    "min_train_rows": 30,    # minimum feature rows before the first scoring
    "threshold": 0.65,       # alert when anomaly score >= threshold (initial assumption)
    "high_from": 0.75,       # High when anomaly score >= high_from
    "transform_by_measure": {"ratio": "diff"},
    "default_transform": "log",
}
FEATURES = ["z", "z_prev", "s_ratio"]


def _ml_cfg(config: dict | None) -> dict:
    cfg = dict(ML_DEFAULTS)
    if config and isinstance(config.get("ml"), dict):
        cfg.update(config["ml"])
    return cfg


def build_feature_table(work: pd.DataFrame, key_cols: list[str], cfg: dict) -> pd.DataFrame:
    """One row per evaluable change, features computed from earlier changes only."""
    rows = []
    for skey, g in work.loc[work["period_valid"] & (work["series_id"] != "")].groupby("series_key", sort=True):
        dims = {c: str(g.iloc[0][c]) for c in key_cols}
        transform = cfg["transform_by_measure"].get(dims.get("measure", ""), cfg["default_transform"])
        g = g.sort_values(["period_idx", "row_ref"])
        vals = {int(p): float(v) for p, v in zip(g["period_idx"], g["value"]) if pd.notna(v) and np.isfinite(v)}
        changes: list[tuple[int, float]] = []
        for p in sorted(vals):
            if p - 1 not in vals:
                continue
            a, b = vals[p - 1], vals[p]
            if transform == "log":
                if a <= 0 or b <= 0:
                    continue
                changes.append((p, math.log(b / a)))
            else:
                changes.append((p, b - a))
        past_s: list[float] = []
        for k, (p, c) in enumerate(changes):
            hist = np.array([h for _, h in changes[max(0, k - cfg["window"]):k]], dtype=float)
            if len(hist) < cfg["min_history"]:
                continue
            med = float(np.median(hist))
            s = detect.MAD_SCALE * float(np.median(np.abs(hist - med)))  # robust spread (not inflated by one outlier)
            if s <= 0 or not math.isfinite(s):
                continue
            prev_c = changes[k - 1][1] if k > 0 and changes[k - 1][0] == p - 1 else med
            ref_s = float(np.median(past_s)) if past_s else s
            past_s.append(s)
            rows.append({"series_key": skey, "period_idx": p, "change": c, "transform": transform,
                         "median": med, "spread": s, "prev_value": vals[p - 1], "value": vals[p],
                         "z": (c - med) / s, "z_prev": (prev_c - med) / s, "s_ratio": s / ref_s if ref_s > 0 else 1.0,
                         **{f"dim_{d}": v for d, v in dims.items()}})
    return pd.DataFrame(rows)


def score_walk_forward(table: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Add `ml_score`, `train_rows`, `train_until_idx` using only earlier periods to fit."""
    if IsolationForest is None:
        raise ImportError("scikit-learn is required for the ML detector (pip install scikit-learn)")
    out = table.copy()
    out["ml_score"] = np.nan
    out["train_rows"] = 0
    out["train_until_idx"] = -1
    if out.empty:
        return out
    lo, hi = int(out["period_idx"].min()), int(out["period_idx"].max())
    start = lo
    while start <= hi:
        block = (out["period_idx"] >= start) & (out["period_idx"] < start + cfg["refit_every"])
        train = out.loc[out["period_idx"] < start]
        if len(train) >= cfg["min_train_rows"] and block.any():
            model = IsolationForest(n_estimators=cfg["n_estimators"], random_state=cfg["random_state"],
                                    contamination="auto", n_jobs=1)
            model.fit(train[FEATURES].to_numpy())
            out.loc[block, "ml_score"] = -model.score_samples(out.loc[block, FEATURES].to_numpy())
            out.loc[block, "train_rows"] = len(train)
            out.loc[block, "train_until_idx"] = start - 1
        start += cfg["refit_every"]
    return out


def detect_ml_outliers(work: pd.DataFrame, run_id: str, config: dict | None = None,
                       key_cols: list[str] | None = None) -> tuple[list[dict], list[dict]]:
    """Return (ML01 alerts, not_evaluable). `work` = deduplicated working copy."""
    cfg = _ml_cfg(config)
    key_cols = key_cols or ["series_id", "country"]
    table = score_walk_forward(build_feature_table(work, key_cols, cfg), cfg)
    alerts, not_eval = [], []
    for r in table.itertuples(index=False):
        row = r._asdict()
        period = detect.index_to_period(int(row["period_idx"]))
        dims = {c: str(row[f"dim_{c}"]) for c in key_cols}
        if not math.isfinite(row["ml_score"]):
            not_eval.append({"series_key": row["series_key"], "series_id": dims["series_id"],
                             "country": dims["country"], "period": period, "reason": "ml_not_enough_training_rows"})
            continue
        if row["ml_score"] < cfg["threshold"]:
            continue
        a = detect._base_alert("ML01", run_id, dims, period, row["series_key"])
        a.update({"observed_value": detect._num(row["value"]), "score": detect._num(row["ml_score"], 4),
                  "threshold": float(cfg["threshold"]),
                  "severity": "High" if row["ml_score"] >= cfg["high_from"] else "Medium"})
        a["factors"] = {
            "direction": "up" if row["change"] > row["median"] else "down",
            "model": "IsolationForest", "ml_version": ML_VERSION, "sklearn_version": sklearn.__version__,
            "n_estimators": cfg["n_estimators"], "random_state": cfg["random_state"],
            "refit_every": cfg["refit_every"], "train_rows": int(row["train_rows"]),
            "train_until": detect.index_to_period(int(row["train_until_idx"])),
            "features": {f: detect._num(row[f], 4) for f in FEATURES},
            "transform": row["transform"], "observed_change": detect._num(row["change"]),
            "historical_median": detect._num(row["median"]), "history_robust_spread": detect._num(row["spread"]),
            "previous_period": detect.index_to_period(int(row["period_idx"]) - 1),
            "previous_value": detect._num(row["prev_value"]),
            "high_from": cfg["high_from"],
            "score_meaning": "Isolation Forest anomaly score in (0,1): ~0.5 normal, towards 1 isolated. "
                             "Not a probability; not comparable with AN03 robust scores; not proof of an error",
        }
        alerts.append(a)
    return alerts, not_eval


def run_detection_ml_report(df: pd.DataFrame, run_id: str, config: dict | None = None) -> dict:
    """Run AN01-AN03 (unchanged) plus the ML01 detector; returns the extended report."""
    base = detect.run_detection_report(df, run_id, config)
    cfg = _ml_cfg(config)
    if not cfg["enabled"]:
        return base
    mcfg = detect.merge_config(config)
    work, issues = detect.validate_input(df, mcfg)
    _, dedup, _ = detect.detect_duplicates(work, run_id, mcfg, issues["key_columns"])
    ml_alerts, ml_ne = detect_ml_outliers(dedup, run_id, config, issues["key_columns"])
    detect._assign_ids(ml_alerts)
    an03: dict[tuple, str] = {}
    for a in base["alerts"]:
        if a["anomaly_type"] == "AN03":
            an03[(a["series_id"], a["country"], a["period"])] = a["alert_id"]
            rev = a["factors"].get("reversal_next_period")
            if rev:  # the reversal quarter is already attached to this AN03 alert
                an03[(a["series_id"], a["country"], rev["period"])] = a["alert_id"]
    for a in ml_alerts:
        link = an03.get((a["series_id"], a["country"], a["period"]))
        a["factors"]["also_flagged_by_an03"] = link is not None
        a["factors"]["linked_an03_alert_id"] = link
        a.pop("_series_key", None)
    alerts = detect.rank_alerts(base["alerts"] + ml_alerts, mcfg)
    base["alerts"] = alerts
    base["alert_counts"]["ML01"] = len(ml_alerts)
    base["not_evaluable"] = base["not_evaluable"] + ml_ne
    base["ml"] = {"config": cfg, "ml_version": ML_VERSION, "sklearn_version": sklearn.__version__,
                  "status": "experimental, provisional codes ML01 / DT-ML-01 / ML_OUTLIER"}
    return base


def main(argv: list[str] | None = None) -> int:
    """CLI: python detect_ml.py --input ... --output alerts.json --run-id ... [--config ...] [--report ...]"""
    import argparse, hashlib, json, sys
    p = argparse.ArgumentParser(description="AEGIS detection engine V1.1: AN01-AN03 + experimental ML01")
    p.add_argument("--input", required=True)
    p.add_argument("--output", default="alerts.json")
    p.add_argument("--run-id", required=True)
    p.add_argument("--config", default=None)
    p.add_argument("--report", default=None)
    a = p.parse_args(argv)
    df = pd.read_csv(a.input, dtype=str, keep_default_na=False, na_values=[""])
    report = run_detection_ml_report(df, a.run_id, detect.load_config(a.config))
    digest = detect.save_alerts(report["alerts"], a.output)
    if a.report:
        with open(a.input, "rb") as fh:
            report["input_file"] = {"path": a.input, "sha256": hashlib.sha256(fh.read()).hexdigest()}
        report["output_file"] = {"path": a.output, "sha256": digest}
        with open(a.report, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2, allow_nan=False)
    print(f"{len(report['alerts'])} alerts -> {a.output} {report['alert_counts']} | sha256 {digest[:12]}")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
