"""Readable HTML report of an AEGIS evidence pack (single file, no web dependency).

Called by evidence.build_evidence; can also run alone:
  PYTHONPATH=src python -m aegis.report runs/RUN-xxx   (creates a new evidence version)
"""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from . import evidence as ev

CSS = """
body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;color:#1d2433;background:#f6f7f9}
main{max-width:1200px;margin:0 auto;padding:24px}
h1{font-size:22px;margin:0 0 4px} h2{font-size:17px;margin:28px 0 8px;border-bottom:1px solid #dde1e7;padding-bottom:4px}
.sub{color:#5b6475;font-size:13px}
.cards{display:flex;gap:12px;flex-wrap:wrap;margin-top:16px}
.card{background:#fff;border:1px solid #dde1e7;border-radius:8px;padding:12px 16px;min-width:150px}
.card b{display:block;font-size:22px}
.ok{color:#1a7f37}.ko{color:#c62828}.warn{color:#6d28d9}
table{border-collapse:collapse;width:100%;background:#fff;font-size:13px}
th,td{border:1px solid #dde1e7;padding:5px 8px;text-align:left;vertical-align:top}
th{background:#eef1f5}
code{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;word-break:break-all}
details{margin:6px 0} .pill{border-radius:10px;padding:1px 8px;font-size:12px;background:#eef1f5}
.High{background:#fde2e1}.Medium{background:#ede9fe}.Low{background:#e3f2e6}
"""


def e(v: Any) -> str:
    if v is None or v is ev.MISSING:
        return "<span class='sub'>—</span>"
    if isinstance(v, (dict, list)):
        return f"<code>{html.escape(json.dumps(v, ensure_ascii=False, default=str)[:600])}</code>"
    return html.escape(str(v))


def table(rows: list[dict], cols: list[tuple[str, str]], empty: str = "None") -> str:
    if not rows:
        return f"<p class='sub'>{html.escape(empty)}</p>"
    head = "".join(f"<th>{html.escape(t)}</th>" for _, t in cols)
    body = "".join("<tr>" + "".join(f"<td>{e(r.get(k))}</td>" for k, _ in cols) + "</tr>" for r in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _load(run_dir: Path, rel: str) -> Any:
    p = run_dir / rel
    try:
        return ev.load_file(p) if p.exists() else None
    except Exception:
        return None


def render_report(run_dir: Path | str, comp: dict, entries: list[dict], checklist: dict,
                  gaps: list[dict] | None = None) -> str:
    run_dir = Path(run_dir)
    files = {k: v.format(version=comp.get("version", 0)) for k, v in checklist["files"].items()}
    aliases = checklist.get("aliases", {})
    run = _load(run_dir, files["run"]) or {}
    source = _load(run_dir, files["source"]) or {}
    config = _load(run_dir, files["config"]) or {}
    model = _load(run_dir, files["model"]) or {}
    steps = _load(run_dir, files["steps"]) or []
    quality = _load(run_dir, files["quality"]) or {}
    alerts_raw = _load(run_dir, files["alerts"]) or []
    alerts = alerts_raw.get("alerts", []) if isinstance(alerts_raw, dict) else alerts_raw
    reviews = ev.latest_reviews(_load(run_dir, files["reviews"]) or [], aliases)
    replay = _load(run_dir, files["replay_comparison"])

    rows = []
    for a in sorted(alerts, key=lambda a: (a.get("rank") is None, a.get("rank") or 0)):
        r = reviews.get(str(a.get("alert_id")), {})
        rows.append({**a,
                     "status": r.get("status", a.get("status", "New")),
                     "reviewer": ev.get_field(r, "reviewer_id", aliases) if r else None,
                     "decided_at": ev.get_field(r, "decided_at", aliases) if r else None,
                     "decision": ev.get_field(r, "reason", aliases) if r else None,
                     "action": ev.get_field(r, "action", aliases) if r else None,
                     "business_comment": ev.get_field(r, "business_comment", aliases) if r else None})
    all_reviews = _load(run_dir, files["reviews"]) or []
    decisions = [{"alert_id": r.get("alert_id"), "status": r.get("status"),
                  "reviewer_id": ev.get_field(r, "reviewer_id", aliases), "reviewer_role": r.get("reviewer_role"),
                  "decided_at": ev.get_field(r, "decided_at", aliases), "reason": ev.get_field(r, "reason", aliases),
                  "action": ev.get_field(r, "action", aliases), "feedback_label": r.get("feedback_label"),
                  "business_comment": ev.get_field(r, "business_comment", aliases)}
                 for r in all_reviews if isinstance(r, dict)]
    reviewers = sorted({str(d["reviewer_id"]) for d in decisions if ev.is_present(d["reviewer_id"])})
    comments = ev.load_business_comments(run_dir, checklist)

    pct_cls = "ok" if comp["meets_threshold"] else "ko"
    st_cls = "ok" if comp["status"] == "complete" else "warn"
    blocked = comp["acceptance_blocked"]
    cov = comp["alert_reason_coverage"]
    outcome = comp.get("run_outcome") or {}
    ret = comp.get("retention") or {}

    by_comp: dict[str, list[int]] = {}
    for it in comp["items"]:
        c = by_comp.setdefault(it["component"], [0, 0, 0])
        c[{"complete": 0, "missing": 1, "excluded": 2}[it["status"]]] += 1
    comp_rows = [{"component": k, "complete": v[0], "missing": v[1], "excluded": v[2],
                  "pct": f"{round(100 * v[0] / (v[0] + v[1]), 1)} %" if v[0] + v[1] else "n/a"}
                 for k, v in by_comp.items()]

    replay_html = "<p class='sub'>This run is not a replay.</p>"
    if isinstance(replay, dict):
        ok = replay.get("identical")
        replay_html = (f"<p class='{'ok' if ok else 'ko'}'><b>{'Identical results' if ok else 'Differences found'}</b>"
                       f" - original run <code>{e(replay.get('original_run_id'))}</code>, "
                       f"{e(replay.get('matched'))} alerts matched, "
                       f"{len(replay.get('only_in_original', []))} missing in replay, "
                       f"{len(replay.get('only_in_replay', []))} new, "
                       f"max score difference {e(replay.get('max_score_diff'))} "
                       f"(tolerance {e(replay.get('tolerance'))}, source: {e(replay.get('tolerance_source'))}).</p>")

    outcome_html = ""
    if outcome.get("failed"):
        outcome_html = (f"<p class='ko'><b>The run did not finish: {e(outcome.get('status'))}.</b> "
                        "This evidence pack records what was produced before the stop and is marked incomplete.</p>")

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>AEGIS evidence - {e(comp.get('run_id'))}</title>
<style>{CSS}</style></head><body><main>
<h1>AEGIS evidence pack - run {e(comp.get('run_id'))}</h1>
<div class="sub">Evidence version {e(comp.get('version'))} · checklist {e(comp.get('checklist_version'))} ·
computed {e(comp.get('computed_at'))}</div>
{outcome_html}
<div class="cards">
  <div class="card">Completion<b class="{pct_cls}">{comp['percent']} %</b>{comp['numerator']} / {comp['denominator']} items, threshold {comp['threshold']} %</div>
  <div class="card">Pack status<b class="{st_cls}">{'complete' if comp['status'] == 'complete' else 'incomplete'}</b>{len(comp['missing'])} missing item(s)</div>
  <div class="card">Acceptance (section 7.2)<b class="{'ko' if blocked else 'ok'}">{'blocked' if blocked else 'possible'}</b>{len(comp['blockers'])} blocker(s)</div>
  <div class="card">Alerts with reason code and observations<b class="{'ok' if cov['percent'] == 100 else 'ko'}">{cov['percent']} %</b>{cov['with_reason_code_and_observations']} / {cov['alerts']}</div>
  <div class="card">Exclusions<b>{comp['excluded_count']}</b>each with a recorded reason</div>
  <div class="card">Retention<b>{e(ret.get('retention_years'))} years</b>until {e(ret.get('retain_until'))} ({e(ret.get('decision_status'))})</div>
</div>

<h2>Run identity</h2>
{table([{"run_id": run.get("run_id"), "status": run.get("status"), "started_at": run.get("started_at"),
         "ended_at": run.get("ended_at"), "started_by": run.get("started_by"),
         "dataset_role": run.get("dataset_role"), "replay_of": run.get("replay_of")}],
       [("run_id", "Run"), ("status", "Status"), ("started_at", "Start"), ("ended_at", "End"),
        ("started_by", "Started by"), ("dataset_role", "Dataset"), ("replay_of", "Replay of")])}

<h2>Input data</h2>
{table([source] if isinstance(source, dict) else [],
       [("source_url", "BIS source"), ("download_date", "Downloaded"), ("source_file_name", "Source file"),
        ("source_sha256", "Source SHA-256"), ("dataset_file", "Dataset used"), ("dataset_sha256", "Dataset SHA-256"),
        ("schema_version", "Schema version")], "source.json missing")}

<h2>Evidence gaps (AN08 alerts)</h2>
{table(gaps or [], [("rank", "Rank"), ("alert_id", "Alert"), ("severity", "Severity"),
                    ("acceptance_blocker", "Blocks acceptance"), ("missing_count", "Missing"),
                    ("missing_items", "Items"), ("explanation", "Explanation")], "No evidence gap")}

<h2>Blockers and missing items</h2>
{table(comp['blockers'], [("id", "Item"), ("reason", "Blocker"), ("detail", "Detail")], "No blocker")}
<details {'open' if comp['missing'] else ''}><summary>{len(comp['missing'])} missing item(s)</summary>
{table(comp['missing'], [("id", "Item"), ("component", "Component"), ("detail", "Detail")], "No missing item")}
</details>

<h2>Completion by component (Appendix B)</h2>
{table(comp_rows, [("component", "Component"), ("complete", "Complete"), ("missing", "Missing"), ("excluded", "Excluded"), ("pct", "Rate")])}
<details><summary>Exclusions and reasons ({comp['excluded_count']})</summary>
{table(comp['excluded'], [("id", "Item"), ("reason", "Reason")])}</details>

<h2>Configuration and methods</h2>
{table([config] if isinstance(config, dict) else [], [("controls_version", "Control catalogue version"), ("thresholds", "Thresholds"), ("countries", "Countries"), ("series", "Series")])}
<p></p>
{table(model.get("methods", []) if isinstance(model, dict) else [], [("method_id", "Method"), ("name", "Name"), ("version", "Version"), ("settings", "Settings"), ("training_period", "Training period"), ("random_seed", "Seed")])}

<h2>Execution log</h2>
{table(steps if isinstance(steps, list) else [], [("step", "Stage"), ("status", "Status"), ("started_at", "Start"), ("ended_at", "End"), ("row_count", "Rows"), ("warnings", "Warnings"), ("failures", "Failures")])}

<h2>Data-quality control results</h2>
{table(quality.get("checks", []) if isinstance(quality, dict) else [], [("control_id", "Control"), ("name", "Name"), ("status", "Result"), ("severity", "Severity"), ("affected_count", "Affected rows")])}

<h2>Alerts and decisions ({len(rows)})</h2>
{table(rows, [("rank", "Rank"), ("alert_id", "Alert"), ("country", "Country"), ("period", "Period"), ("value", "Value"),
              ("method", "Method"), ("score", "Score"), ("threshold", "Threshold"), ("severity", "Severity"),
              ("reason_code", "Reason code"), ("explanation", "Explanation"), ("status", "Status"),
              ("reviewer", "Reviewer"), ("decided_at", "Decided at"), ("decision", "Decision reason"),
              ("action", "Action"), ("business_comment", "Business comment")], "No alert (zero recorded)")}

<h2>Reviewer decisions ({len(decisions)}), all versions</h2>
<p class="sub">Reviewers: {e(", ".join(reviewers)) if reviewers else "none yet"}. The log is append-only: a later decision
is added after an earlier one, nothing is erased. AEGIS flags and records; it never corrects the data.</p>
<details><summary>Show every decision</summary>
{table(decisions, [("alert_id", "Alert"), ("status", "Status"), ("reviewer_id", "Reviewer"), ("reviewer_role", "Role"),
                   ("decided_at", "Decided at"), ("reason", "Reason"), ("action", "Action"),
                   ("feedback_label", "Feedback label"), ("business_comment", "Business comment")], "No decision recorded yet")}
</details>

<h2>Business comments ({len(comments)})</h2>
{table(comments, [("comment_id", "ID"), ("author_id", "Author"), ("role", "Role"), ("written_at", "Written at"),
                  ("about", "About"), ("comment", "Comment")], "No business comment yet")}

<h2>Replay</h2>
{replay_html}

<h2>Retention</h2>
{table([ret] if ret else [], [("retention_years", "Years"), ("retain_until", "Retain until"), ("policy_version", "Policy version"),
                              ("decision_status", "Decision status"), ("validated_by", "Validated by"),
                              ("validated_on", "Validated on"), ("on_expiry", "On expiry"), ("policy_source", "Source")], "No retention policy")}

<h2>File index (manifest)</h2>
{table(entries, [("path", "File"), ("format", "Format"), ("size_bytes", "Bytes"), ("sha256", "SHA-256"), ("created_at", "Created")])}
<p class="sub">SHA-256 hashes make later changes detectable; they do not prevent them.
Check: <code>PYTHONPATH=src python -m aegis.evidence verify &lt;run folder&gt;</code></p>
</main></body></html>
"""


if __name__ == "__main__":
    import sys
    c = ev.build_evidence(sys.argv[1])
    print(c["report_path"])
