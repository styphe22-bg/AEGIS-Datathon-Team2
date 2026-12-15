"""Stage 5 controls: RV-02 (deferred follow-up) and RV-03 (accepted-proposal sampling).

Both read the decisions recorded in a run's reviews.jsonl. Nothing is decided here: the module
reports, names the alerts concerned and leaves the action to the control owner.

Parameters come from the catalogue (controls.yaml), never from this code.

CLI:  python review_controls.py <run_dir> [--controls controls.yaml] [--today 2026-12-16]
                                [-o review_controls_result.json]
Exit codes: 0 both controls pass, 1 at least one fails, 2 input or configuration error.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from validators import ConfigError, load_catalogue  # noqa: E402

MODULE_VERSION = "1.0"
DEFERRED = "Deferred"
# A decision that records this status accepts, unchanged, what the application proposed:
# every alert reaches the reviewer as a potential anomaly.
PROPOSED_STATUS = "Confirmed anomaly"


# ---------------------------------------------------------------- reading the decisions
def load_reviews(run_dir: Path | str) -> list[dict]:
    """Every decision line of a run, oldest first. Missing file means no decision yet."""
    p = Path(run_dir) / "reviews.jsonl"
    if not p.exists():
        return []
    out = []
    for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"reviews.jsonl line {n} is not valid JSON: {exc}") from exc
    return out


def latest_decisions(reviews: list[dict]) -> dict[str, dict]:
    """Last decision per alert. Earlier lines are kept in the file and never overwritten."""
    out: dict[str, dict] = {}
    for r in reviews:
        aid = r.get("alert_id")
        if aid:
            out[aid] = r
    return out


def _date(value) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _check(cid, name, failed, severity, n, detail):
    return {"control_id": cid, "name": name, "status": "fail" if failed else "pass",
            "severity": severity, "affected_count": n, "detail": detail}


# ---------------------------------------------------------------- RV-02
def rv02(reviews: list[dict], params: dict, today: dt.date | None = None) -> dict:
    """Deferred alerts whose target review date has passed: reminder, then escalation."""
    today = today or dt.date.today()
    reminder_after = int(params.get("reminder_after_days", 0))
    escalate_after = int(params.get("escalate_after_days", 5))
    overdue, undated = [], []
    for aid, r in sorted(latest_decisions(reviews).items()):
        if r.get("status") != DEFERRED:
            continue
        target = _date(r.get("target_review_date"))
        if target is None:
            undated.append({"alert_id": aid, "reason": "no target review date recorded",
                            "follow_up_owner": r.get("follow_up_owner", "")})
            continue
        days = (today - target).days
        if days > reminder_after:
            overdue.append({"alert_id": aid, "target_review_date": target.isoformat(),
                            "days_overdue": days, "follow_up_owner": r.get("follow_up_owner", ""),
                            "action": "escalate to the control owner" if days >= escalate_after else "remind the follow-up owner",
                            "level": 1 if days >= escalate_after else 0})
    late = overdue + undated
    detail = (f"{len(overdue)} deferred alert(s) past their target date, "
              f"{sum(1 for o in overdue if o['level'] == 1)} to escalate"
              + (f", {len(undated)} with no target date" if undated else "")) if late else "no deferred alert is overdue"
    res = _check("RV-02", "Deferred follow-up", bool(late), "Medium", len(late), detail)
    res.update(evaluated_on=today.isoformat(), overdue=overdue, missing_target_date=undated,
               parameters={"reminder_after_days": reminder_after, "escalate_after_days": escalate_after})
    return res


# ---------------------------------------------------------------- RV-03
def rv03(alerts: list[dict], reviews: list[dict], params: dict, seed: int = 42) -> dict:
    """Share of decisions that accept the proposed status unchanged (automation bias).

    Above the limit, a reproducible sample is drawn for a second review. The sample depends only
    on the alert identifiers and the seed, so a replay of the run draws the same one.
    """
    limit = float(params.get("max_accepted_unchanged_pct", 80))
    sample_pct = float(params.get("sample_pct", 10))
    min_sample = int(params.get("min_sample", 1))
    known = {a.get("alert_id") for a in alerts} if alerts else None
    decided = {aid: r for aid, r in latest_decisions(reviews).items()
               if known is None or aid in known}
    accepted = sorted(aid for aid, r in decided.items() if r.get("status") == PROPOSED_STATUS)
    n = len(decided)
    pct = round(100 * len(accepted) / n, 2) if n else 0.0
    over = n > 0 and pct > limit
    sample = []
    if over and accepted:
        size = max(min_sample, round(len(accepted) * sample_pct / 100))
        sample = sorted(random.Random(seed).sample(accepted, min(size, len(accepted))))
    detail = (f"{len(accepted)}/{n} decision(s) accept the proposed status unchanged ({pct} %), "
              f"limit {limit} %" + (f"; {len(sample)} sampled for second review" if sample else "")) if n \
        else "no decision recorded yet"
    res = _check("RV-03", "Accepted-proposal sampling", over, "Medium", len(sample), detail)
    res.update(decisions=n, accepted_unchanged=len(accepted), accepted_unchanged_pct=pct,
               sample_for_second_review=sample, seed=seed,
               parameters={"max_accepted_unchanged_pct": limit, "sample_pct": sample_pct, "min_sample": min_sample})
    return res


# ---------------------------------------------------------------- both
def evaluate(run_dir: Path | str, catalogue: dict, today: dt.date | None = None, seed: int = 42) -> dict:
    """Run RV-02 and RV-03 on a finished run directory."""
    run_dir = Path(run_dir)
    by_id = {c["control_id"]: c for c in catalogue["controls"]}
    reviews = load_reviews(run_dir)
    alerts_file = run_dir / "alerts.json"
    alerts = []
    if alerts_file.exists():
        data = json.loads(alerts_file.read_text(encoding="utf-8"))
        alerts = data.get("alerts", data) if isinstance(data, dict) else data
    a = rv02(reviews, (by_id.get("RV-02") or {}).get("parameters") or {}, today)
    b = rv03(alerts, reviews, (by_id.get("RV-03") or {}).get("parameters") or {}, seed)
    return {"run_id": (json.loads((run_dir / "run.json").read_text(encoding="utf-8")).get("run_id")
                       if (run_dir / "run.json").exists() else run_dir.name),
            "catalogue_version": catalogue["catalogue_version"], "module_version": MODULE_VERSION,
            "decisions_read": len(reviews), "checks": [a, b],
            "result": "PASS" if a["status"] == "pass" and b["status"] == "pass" else "FAIL"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="RV-02 and RV-03 on a run directory")
    ap.add_argument("run_dir")
    ap.add_argument("--controls", default=str(HERE / "controls.yaml"))
    ap.add_argument("--today", default=None, help="YYYY-MM-DD, for testing; default: today")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("-o", "--out", default=None)
    a = ap.parse_args(argv)
    try:
        catalogue, _ = load_catalogue(a.controls)
        res = evaluate(a.run_dir, catalogue, _date(a.today) if a.today else None, a.seed)
    except (ConfigError, FileNotFoundError, ValueError) as exc:
        print(f"input or configuration error: {exc}", file=sys.stderr)
        return 2
    for c in res["checks"]:
        print(f"{c['control_id']} {c['status'].upper()}: {c['detail']}")
    if a.out:
        Path(a.out).write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if res["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
