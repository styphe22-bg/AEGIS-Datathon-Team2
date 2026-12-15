"""Check that the control catalogue and the detection settings say the same thing.

The code reads its thresholds from config/profile_bis.yaml, not from controls.yaml. Changing a threshold in the catalogue alone
would therefore change nothing in the alerts. This module lists every parameter shared by both files and reports any gap.

CLI:  python profile_sync.py [controls.yaml] [../config/profile_bis.yaml]  (exit 0 = in sync, 1 = gaps)
"""
import sys
from pathlib import Path

import yaml

# control_id -> {catalogue parameter: path in config/profile_bis.yaml}
SYNCED = {
    "LD-04": {"expected_rows": "expected_rows", "row_tolerance_pct": "row_tolerance_pct"},
    "LD-05": {"max_data_age_days": "max_data_age_days"},
    "DQ-01": {"expected_first_period": "expected_first_period", "expected_last_period": "expected_last_period"},
    "DQ-02": {},
    "DQ-03": {"value_limits": "thresholds.value_limits"},
    "DQ-04": {"expected_last_period": "expected_last_period"},
    "DT-01": {k: f"thresholds.unusual_change.{k}" for k in
              ("window", "min_history", "threshold", "high_from", "shift_min", "shift_max")},
    "DT-02": {"min_repeats": "thresholds.stale.min_repeats"},
    "DT-03": {"tolerance": "thresholds.identity.tolerance"},
    "DQ-06": {"expected_last_period": "expected_last_period"},
    "DT-04": {k: f"thresholds.peer.{k}" for k in ("threshold", "min_group", "min_spread")},
}

# Controls whose settings live in the detection profile (config/profile_v2.yaml)
SYNCED_DETECTION = {
    "DT-05": {k: f"detection.rolling_average.{k}" for k in
              ("window", "min_history", "threshold_pct", "high_from_pct", "min_abs_mean", "tolerance_abs")},
    "DT-06": {k: f"detection.cusum.{k}" for k in
              ("window", "min_history", "k", "h", "min_duration", "high_from_duration", "max_duration")},
    "DT-07": {k: f"detection.ml.{k}" for k in ("n_estimators", "random_state", "threshold", "high_from")},
}


def _get(data, path):
    for part in path.split("."):
        data = data[part]
    return data


def mismatches(catalogue: dict, profile: dict, synced: dict | None = None) -> list[str]:
    """Human-readable list of differences; empty when both files agree."""
    by_id = {c["control_id"]: c for c in catalogue["controls"]}
    out = []
    for cid, mapping in (SYNCED if synced is None else synced).items():
        params = (by_id.get(cid) or {}).get("parameters") or {}
        for name, path in mapping.items():
            try:
                want = _get(profile, path)
            except (KeyError, TypeError):
                out.append(f"{cid}.{name}: profile has no '{path}'")
                continue
            if name not in params:
                out.append(f"{cid}.{name}: missing in the catalogue (profile says {want!r})")
            elif params[name] != want:
                out.append(f"{cid}.{name}: catalogue {params[name]!r} but profile {want!r}")
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    here = Path(__file__).resolve().parent
    cat_path = Path(argv[0]) if argv else here / "controls.yaml"
    prof_path = Path(argv[1]) if len(argv) > 1 else here.parent / "config" / "profile_bis.yaml"
    cat = yaml.safe_load(cat_path.read_text(encoding="utf-8"))
    prof = yaml.safe_load(prof_path.read_text(encoding="utf-8"))
    gaps = [(prof_path.name, g) for g in mismatches(cat, prof)]
    checked = sum(len(m) for m in SYNCED.values())
    det_path = here.parent / "config" / "profile_v2.yaml"
    if det_path.exists():
        det = yaml.safe_load(det_path.read_text(encoding="utf-8"))
        gaps += [(det_path.name, g) for g in mismatches(cat, det, SYNCED_DETECTION)]
        checked += sum(len(m) for m in SYNCED_DETECTION.values())
    for name, g in gaps:
        print(f"DIFFERENT ({name}): {g}")
    print(f"{'IN SYNC' if not gaps else 'NOT IN SYNC'}: {checked} shared parameters checked")
    return 1 if gaps else 0


if __name__ == "__main__":
    sys.exit(main())
