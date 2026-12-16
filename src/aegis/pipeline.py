"""The six AEGIS stages for one run. Each run gets its own folder; nothing is overwritten.

Stages 1-4 and 6 run here; stage 5 (human review) is appended later with add_review().
Folder layout follows docs/evidence.md (Basma).
"""
from __future__ import annotations

import csv
import datetime as dt
import getpass
import io
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

from . import detect as det
from . import detect_all
from . import evidence as ev

ROOT = Path(__file__).resolve().parents[2]
EXPLAIN_DIR = ROOT / "emira_explain_controls"
if str(EXPLAIN_DIR) not in sys.path:
    sys.path.insert(0, str(EXPLAIN_DIR))
import explain as ex  # noqa: E402  (Emira's stage 4)
from validators import load_catalogue  # noqa: E402

PROFILE_PATH = ROOT / "config" / "profile.yaml"
CONTROLS_PATH = EXPLAIN_DIR / "controls.yaml"
PROFILE_CHOICES = [PROFILE_PATH, PROFILE_PATH.with_name("profile_bis.yaml")]
BIS_MEASURES = {"gap", "trend", "total_credit_ratio"}


def pick_profile(csv_path: str | Path) -> Path:
    """Select the BIS profile when the CSV uses a BIS-specific measure."""
    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        measures = {row.get("measure") for row in csv.DictReader(f)}
    return PROFILE_CHOICES[1] if measures & BIS_MEASURES else PROFILE_CHOICES[0]


RUNS = ROOT / "runs"
COLUMNS = ["series_id", "dataset", "bis_series_key", "country", "country_name", "measure", "unit", "period", "value"]
STATUS_FIELDS = {
    "Confirmed anomaly": ["action"],
    "Expected movement": [],
    "False positive": ["feedback_label"],
    "Deferred": ["info_needed", "follow_up_owner", "target_review_date"],
}
APP_VERSION = "1.0"


class RunStopped(Exception):
    pass


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def source_for(input_path: Path) -> dict:
    """Source record: next to the file (replay) or in data/sources.json."""
    sibling = input_path.parent / "source.json"
    if sibling.exists():
        return json.loads(sibling.read_text(encoding="utf-8"))
    registry = ROOT / "data" / "sources.json"
    if registry.exists():
        return json.loads(registry.read_text(encoding="utf-8")).get(input_path.name, {})
    return {}


def code_version() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=5)
        if out.returncode == 0:
            return f"app-{APP_VERSION}+git-{out.stdout.strip()}"
    except OSError:
        pass
    return f"app-{APP_VERSION}"


def new_run_id(runs_root: Path) -> str:
    base = dt.datetime.now().strftime("RUN-%Y%m%d-%H%M%S")
    run_id, n = base, 2
    while (runs_root / run_id).exists():
        run_id, n = f"{base}-{n}", n + 1
    return run_id


def _load_checks(rows, fieldnames, profile, source, file_hash):
    checks = []

    def add(cid, name, status, severity, n, detail):
        checks.append({"control_id": cid, "name": name, "status": status, "severity": severity,
                       "affected_count": n, "detail": detail})

    missing = [c for c in COLUMNS if c not in (fieldnames or [])]
    add("LD-01", "Structure", "fail" if missing else "pass", "High", len(missing), f"missing columns: {missing or 'none'}")
    if missing:
        return checks, True
    bad = 0
    for r in rows:
        try:
            ok = bool(det.PERIOD_RE.match(r["period"] or "")) and (r["value"] == "" or float(r["value"]) == float(r["value"]))
        except (TypeError, ValueError):
            ok = False
        bad += not ok
    add("LD-02", "Types and periods", "fail" if bad or not rows else "pass", "High", bad, f"{bad} badly formed row(s)")
    expected = source.get("dataset_sha256")
    add("LD-03", "File fingerprint", "pass" if expected == file_hash else ("fail" if expected else "warning"), "High", 0,
        "matches the recorded SHA-256" if expected == file_hash else
        ("differs from the recorded SHA-256" if expected else "no SHA-256 recorded for this file yet"))
    gap = abs(len(rows) - profile["expected_rows"]) / profile["expected_rows"] * 100
    add("LD-04", "Row count", "warning" if gap > profile["row_tolerance_pct"] else "pass", "Medium", 0,
        f"{len(rows)} rows, {profile['expected_rows']} expected")
    if source.get("download_date"):
        age = (dt.date.today() - dt.date.fromisoformat(source["download_date"])).days
        add("LD-05", "Data age", "fail" if age > profile["max_data_age_days"] else "pass", "High", 0, f"downloaded {age} day(s) ago")
    else:
        add("LD-05", "Data age", "warning", "High", 0, "download date not recorded")
    stop = any(c["status"] == "fail" for c in checks)
    return checks, stop


def run_pipeline(input_path, profile_path=PROFILE_PATH, controls_path=CONTROLS_PATH, *, seed=42,
                 run_id=None, out_dir=None, runs_root=None, started_by=None, source=None, progress=None) -> Path:
    """`progress(stage_number, state)` is called as the run advances (stage 1 to 6; state "running", "done", "failed" or
    "waiting" for the human review). It only lets a screen follow the run: it changes nothing in the run itself."""
    input_path = Path(input_path)
    profile = yaml.safe_load(Path(profile_path).read_text(encoding="utf-8"))
    catalogue, _ = load_catalogue(controls_path)
    runs_root = Path(out_dir).parent if out_dir else Path(runs_root or RUNS)
    run_id = run_id or new_run_id(runs_root)
    out = Path(out_dir) if out_dir else runs_root / run_id
    out.mkdir(parents=True, exist_ok=False)
    for sub in ("input", "config", "logs", "quality"):
        (out / sub).mkdir()
    ev.capture_environment(out)
    started, steps = now(), []

    def notify(stage_number, state):
        if progress:
            progress(stage_number, state)

    def step(name, start, n, status="success", warnings=(), failures=()):
        steps.append({"step": name, "status": status, "started_at": start, "ended_at": now(),
                      "row_count": n, "warnings": list(warnings), "failures": list(failures)})

    def write_log_and_identity(status):
        with open(out / "logs" / "steps.jsonl", "w", encoding="utf-8") as f:
            f.writelines(json.dumps(s) + "\n" for s in steps)
        ev.write_json(out / "run.json", {
            "run_id": run_id, "started_at": started, "ended_at": now(), "status": status,
            "started_by": started_by or getpass.getuser(), "dataset_role": src.get("dataset_role", "uploaded"),
            "random_seed": seed,
            "command": "python run.py --input {input} --config {config} --controls {controls} "
                       "--seed {seed} --run-id {run_id} --out {out_dir}",
        })

    # 1. Load
    notify(1, "running")
    t = now()
    raw = input_path.read_bytes()
    (out / "input" / input_path.name).write_bytes(raw)
    file_hash = ev.sha256_file(input_path)
    src = dict(source if source is not None else source_for(input_path))
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    rows = list(reader)
    checks, stop = _load_checks(rows, reader.fieldnames, profile, src, file_hash)
    warnings = [c["detail"] for c in checks if c["status"] == "warning"]
    failures = [f"{c['control_id']}: {c['detail']}" for c in checks if c["status"] == "fail"]
    ev.write_json(out / "input" / "source.json", {
        "source_url": src.get("source_url", ""), "download_date": src.get("download_date", ""),
        "source_file_name": src.get("source_file_name", ""), "source_sha256": src.get("source_sha256", ""),
        "dataset_file": input_path.name, "dataset_sha256": file_hash,
        "dataset_role": src.get("dataset_role", "uploaded"), "schema_version": src.get("schema_version", "reference.csv v1"),
        "structure_checks": {c["control_id"]: c["status"] for c in checks},
    })
    step("load", t, len(rows), "failed" if stop else "success", warnings, failures)
    notify(1, "failed" if stop else "done")
    if stop:
        ev.write_json(out / "quality" / "checks.json", {"checks": checks})
        write_log_and_identity("stopped at load")
        _close_evidence(out)  # stage 6 still runs: file index + pack marked incomplete
        raise RunStopped(f"{run_id} stopped at load: " + "; ".join(failures))

    stage = "quality"
    try:
        # 2. Quality
        notify(2, "running")
        t = now()
        dq_checks, dq_alerts, clean, meta, bridge = det.quality(rows, profile)
        checks += dq_checks
        step("quality", t, bridge["rows_passed"], failures=[c["detail"] for c in dq_checks if c["status"] == "fail"])
        notify(2, "done")

        # 3. Detect
        stage = "detect"
        notify(3, "running")
        t = now()
        alerts, detection_report = detect_all.detect_all(dq_alerts, clean, meta, profile, run_id)
        step("detect", t, len(alerts), warnings=detection_report["warnings"])
        notify(3, "done")

        # 4. Explain (Emira)
        stage = "explain"
        notify(4, "running")
        t = now()
        explained = ex.explain_all(alerts, catalogue)
        raw_alerts = json.dumps(alerts, sort_keys=True).encode()
        ex01 = ex.ex01(explained, run_id=run_id, input_sha256=ev.hashlib.sha256(raw_alerts).hexdigest(),
                       catalogue=catalogue, catalogue_sha256=ev.sha256_file(controls_path))
        checks.append({"control_id": "EX-01", "name": "Explanation complete", "status": "pass" if ex01["result"] == "PASS" else "fail",
                       "severity": "High", "affected_count": ex01["incomplete"],
                       "detail": f"{ex01['complete']}/{ex01['alerts']} explanations complete"})
        step("explain", t, len(explained))
        notify(4, "done")

        ev.write_json(out / "alerts.json", {"run_id": run_id, "alerts": explained})
        ev.write_json(out / "quality" / "checks.json", {"checks": checks, "bridge": bridge})
        ev.write_json(out / "quality" / "detection_methods.json", detection_report)
        ev.write_json(out / "quality" / "ex01_result.json", ex01)
        (out / "reviews.jsonl").write_text("", encoding="utf-8")
    except Exception as exc:  # unexpected failure after loading: keep the evidence, then stop
        notify({"quality": 2, "detect": 3, "explain": 4}.get(stage, 2), "failed")
        step(stage, now(), 0, "failed", failures=[f"{type(exc).__name__}: {exc}"])
        ev.write_json(out / "quality" / "checks.json", {"checks": checks})
        write_log_and_identity(f"failed at {stage}")
        _close_evidence(out)
        raise RunStopped(f"{run_id} failed at {stage}: {exc}") from exc
    step("review", now(), 0, "awaiting review")
    notify(5, "waiting")

    countries = sorted({m["country"] for m in meta.values()})
    (out / "config" / "config.yaml").write_text(yaml.safe_dump(dict(
        profile, controls_version=catalogue["catalogue_version"], countries=countries, series=sorted(meta)),
        sort_keys=False), encoding="utf-8")
    (out / "config" / "controls.yaml").write_bytes(Path(controls_path).read_bytes())
    th = profile["thresholds"]
    period = f"{profile['expected_first_period']} to {profile['expected_last_period']}"
    ev.write_json(out / "model.json", {"code_version": code_version(), "random_seed": seed, "methods": [
        {"method_id": mid, "name": name, "version": "1.0", "settings": settings, "training_period": train, "uses_random": False}
        for mid, name, settings, train in [
            ("M1_RULES", "Fixed rules (completeness, duplicates, limits, stale)", {**th["value_limits"], **th["stale"]}, "not trained (rules)"),
            ("M2_CROSS_SERIES", "Credit and ratio consistency", th["cross_series"], "not trained (rule)"),
            ("M3_MEDIAN_MAD", "Robust z-score against own history", th["unusual_change"], f"rolling window within {period}"),
            ("M4_PEER", "Robust z-score against peer countries", th["peer"], f"rolling window within {period}")]]})
    write_log_and_identity("awaiting review")

    # 6. Evidence (Basma)
    notify(6, "running")
    ev.build_evidence(out)
    notify(6, "done")
    return out


def _close_evidence(out: Path) -> None:
    """Stage 6 for a run that did not finish. Never hides the original error."""
    try:
        ev.build_evidence(out)
    except Exception as exc:
        print(f"evidence pack could not be built for {out.name}: {exc}", file=sys.stderr)


# ------------------------------------------------------------------ reading
def load_run(run_dir: Path) -> dict:
    run_dir = Path(run_dir)

    def js(rel, default):
        p = run_dir / rel
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default

    reviews = []
    p = run_dir / "reviews.jsonl"
    if p.exists():
        reviews = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    latest = {r["alert_id"]: r for r in reviews}
    alerts = js("alerts.json", {}).get("alerts", [])
    for a in alerts:
        a["status"] = latest.get(a["alert_id"], {}).get("status", a.get("status", "New"))
    versions = sorted((run_dir / "evidence").glob("completeness_v*.json"), key=lambda f: int(f.stem.split("_v")[1]))
    checks = js("quality/checks.json", {})
    return {"dir": run_dir, "run": js("run.json", {}), "source": js("input/source.json", {}), "alerts": alerts,
            "checks": checks.get("checks", []), "bridge": checks.get("bridge", {}), "reviews": reviews,
            "completeness": json.loads(versions[-1].read_text(encoding="utf-8")) if versions else {}}


def list_runs(runs_root: Path | None = None) -> list[Path]:
    runs_root = runs_root or RUNS
    if not Path(runs_root).exists():
        return []
    return sorted((p for p in Path(runs_root).iterdir() if (p / "run.json").exists()), reverse=True)


# ------------------------------------------------------------------ stage 5
def check_review_fields(status: str, reviewer_id: str, reason: str, **fields) -> None:
    """Raise ValueError when a decision lacks a required field (used before confirming and before writing)."""
    if status not in STATUS_FIELDS:
        raise ValueError(f"unknown status: {status}")
    required = {"reviewer_id": reviewer_id, "reason": reason, **{k: fields.get(k) for k in STATUS_FIELDS[status]}}
    missing = [k for k, v in required.items() if not str(v or "").strip()]
    if missing:
        raise ValueError("missing required field(s): " + ", ".join(missing))


def add_review(run_dir: Path, alert_id: str, status: str, reviewer_id: str, reason: str, **fields) -> dict:
    """Append one human decision (never edits earlier lines) and build a new evidence version."""
    run_dir = Path(run_dir)
    check_review_fields(status, reviewer_id, reason, **fields)
    if alert_id not in {a["alert_id"] for a in load_run(run_dir)["alerts"]}:
        raise ValueError(f"unknown alert: {alert_id}")
    record = {"alert_id": alert_id, "status": status, "reviewer_id": reviewer_id.strip(), "decided_at": now(),
              "reason": reason.strip(), **{k: str(v) for k, v in fields.items() if v not in (None, "")}}
    with open(run_dir / "reviews.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    ev.build_evidence(run_dir)
    return record


# ------------------------------------------------------------------ blind test
# Some registers (including older ones) use AN03 as a catch-all for "the value moved unexpectedly",
# predating the combined detection (src/aegis/detect_all.py). That value can now be caught by a more
# specific method: peer divergence (AN06), a repeated/stale value (AN05), a lasting CUSUM shift (AN09),
# a rolling-average gap (AN10) or the machine-learning detector (ML01). A register asking for a plain
# AN03 therefore also accepts these codes; AN01, AN02 and VAL (missing, duplicate, out of limits) stay
# exact since those situations are never ambiguous.
AN03_EQUIVALENTS = {"AN03", "AN04", "AN05", "AN06", "AN07", "AN09", "AN10", "ML01"}


def evaluate_register(alerts: list, register_rows: list) -> dict:
    """Match frozen alerts with an error register (series_id, period, expected_anomaly).

    A register line is found if an alert on the same series covers the period and, when a code is
    given, has that code (a plain AN03 also accepts AN03_EQUIVALENTS, see above). Lines sharing an
    error_id count as one error. The detector never reads this file.
    """
    errors, matched_alerts = {}, set()
    for i, line in enumerate(register_rows):
        eid = line.get("error_id") or f"line-{i + 1}"
        e = errors.setdefault(eid, {"error_id": eid, "series_id": line["series_id"], "periods": [],
                                    "expected": (line.get("expected_anomaly") or "").strip(), "alerts": []})
        e["periods"].append(line["period"])
        codes = re.findall(r"AN0\d|VAL", e["expected"])
        if not codes and e["expected"].lower().startswith("validity"):
            codes = ["VAL"]
        accepted = AN03_EQUIVALENTS if codes == ["AN03"] else codes
        for a in alerts:
            covered = a.get("periods") or [a["period"]]
            if a["series_id"] == line["series_id"] and line["period"] in covered and (not accepted or a.get("anomaly_id") in accepted):
                matched_alerts.add(a["alert_id"])
                if a["alert_id"] not in e["alerts"]:
                    e["alerts"].append(a["alert_id"])
    found = sum(1 for e in errors.values() if e["alerts"])
    return {"errors": list(errors.values()), "found": found, "missed": len(errors) - found,
            "recall": found / len(errors) if errors else 0.0,
            "precision": len(matched_alerts) / len(alerts) if alerts else 0.0,
            "matched_alerts": len(matched_alerts), "extra_alerts": len(alerts) - len(matched_alerts)}
