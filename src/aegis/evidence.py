#!/usr/bin/env python3
"""Module de preuves AEGIS (étape 6 de la chaîne).

Fonctions principales :
  build_evidence(run_dir)  -> crée le paquet de preuves versionné d'un run
                              (manifeste SHA-256, complétude, alertes d'écart,
                              résumé, rapport HTML)
  verify(run_dir)          -> recalcule les SHA-256 et les compare au manifeste
  evaluate(run_dir, ...)   -> calcule la complétude contre checklist.yaml

Ligne de commande (depuis la racine du dépôt) :
  PYTHONPATH=src python -m aegis.evidence build  runs/RUN-xxx
  PYTHONPATH=src python -m aegis.evidence verify runs/RUN-xxx
  PYTHONPATH=src python -m aegis.evidence env    runs/RUN-xxx

Règles suivies (brief, annexe B.2) : rien n'est écrasé dans le run. Chaque
construction crée une nouvelle version dans evidence/ (manifest_vN.json,
completeness_vN.json, ...). Seul manifest.json à la racine pointe vers la
dernière version, les précédentes restent dans evidence/.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import platform
import re
import sys
from pathlib import Path
from typing import Any

import yaml

import os

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]  # src/aegis -> racine du dépôt
# Surcharge possible par variable d'environnement (ex. autre version de checklist).
DEFAULT_CHECKLIST = Path(os.environ.get("AEGIS_EVIDENCE_CHECKLIST",
                                        REPO_ROOT / "config" / "evidence_checklist.yaml"))
DEFAULT_POLICY = Path(os.environ.get("AEGIS_EVIDENCE_POLICY",
                                     REPO_ROOT / "config" / "evidence_policy.yaml"))
# Used only if config/evidence_policy.yaml is missing; the value lives in the config file.
FALLBACK_POLICY = {"policy_version": "fallback", "retention_years": 5, "decision_status": "proposed"}
# run.json "status" values that mean the run did not finish (pipeline.py writes e.g. "stopped at load").
FAILED_RUN_PREFIXES = ("stopped", "failed", "error", "aborted")
EVIDENCE_DIR = "evidence"
MANIFEST_NAME = "manifest.json"
MISSING = object()

FORMATS = {
    ".json": "JSON", ".jsonl": "JSON Lines", ".csv": "CSV", ".yaml": "YAML",
    ".yml": "YAML", ".html": "HTML", ".md": "Markdown", ".txt": "Text",
    ".py": "Python", ".parquet": "Parquet", ".xlsx": "Excel", ".log": "Log",
    ".pdf": "PDF",
}


# --------------------------------------------------------------------- outils

def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def sha256_file(path: Path | str, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def load_file(path: Path) -> Any:
    """Lit JSON, JSON Lines, YAML ou CSV. Lève une exception si illisible."""
    suffix = path.suffix.lower()
    text = path.read_text(encoding="utf-8")
    if suffix == ".json":
        return json.loads(text)
    if suffix == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    if suffix in (".yaml", ".yml"):
        return yaml.safe_load(text)
    if suffix == ".csv":
        return list(csv.DictReader(text.splitlines()))
    return text


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str) + "\n",
                    encoding="utf-8")


def get_path(data: Any, path: str | None) -> Any:
    if not path:
        return data
    cur = data
    for key in path.split("."):
        if isinstance(cur, dict) and key in cur:
            cur = cur[key]
        else:
            return MISSING
    return cur


def get_field(record: Any, field: str, aliases: dict) -> Any:
    if not isinstance(record, dict):
        return MISSING
    for name in [field, *aliases.get(field, [])]:
        if name in record:
            return record[name]
    return MISSING


def is_present(value: Any, allow_empty: bool = False) -> bool:
    """Un zéro est une valeur (annexe B.1) ; None, '' et MISSING n'en sont pas."""
    if value is MISSING or value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict, tuple)):
        return allow_empty or len(value) > 0
    if isinstance(value, float) and value != value:  # NaN
        return False
    return True


def load_policy(path: Path | str | None = None) -> dict:
    """Evidence retention policy (brief Appendix B.2: configurable, never fixed in the code)."""
    p = Path(path or DEFAULT_POLICY)
    if not p.exists():
        return dict(FALLBACK_POLICY, source="fallback: config/evidence_policy.yaml not found")
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    data.setdefault("retention_years", FALLBACK_POLICY["retention_years"])
    data["source"] = p.name
    return data


def retention_for(created_at: str, policy: dict) -> dict:
    """Retention block written in every manifest: how long, until when, and on whose decision."""
    created = dt.datetime.fromisoformat(created_at)
    years = int(policy["retention_years"])
    try:
        until = created.replace(year=created.year + years)
    except ValueError:  # 29 February
        until = created.replace(year=created.year + years, day=28)
    return {
        "policy_version": policy.get("policy_version"),
        "policy_source": policy.get("source"),
        "retention_years": years,
        "retain_until": until.date().isoformat(),
        "decision_status": policy.get("decision_status"),
        "validated_by": policy.get("validated_by"),
        "validated_on": policy.get("validated_on"),
        "on_expiry": policy.get("on_expiry", "review before deletion; nothing is deleted automatically"),
    }


def list_expired_runs(runs_root: Path | str, today: dt.date | None = None) -> list[dict]:
    """Runs whose retention period has ended. Lists only: deletion stays a human decision."""
    today = today or dt.date.today()
    out = []
    for m in sorted(Path(runs_root).glob(f"*/{MANIFEST_NAME}")):
        until = (json.loads(m.read_text(encoding="utf-8")).get("retention") or {}).get("retain_until")
        if until and dt.date.fromisoformat(until) < today:
            out.append({"run_dir": str(m.parent), "retain_until": until})
    return out


def run_outcome(run: Any) -> dict:
    status = run.get("status") if isinstance(run, dict) else None
    failed = isinstance(status, str) and status.strip().lower().startswith(FAILED_RUN_PREFIXES)
    return {"status": status, "failed": failed}


def load_checklist(path: Path | str | None = None) -> dict:
    with open(path or DEFAULT_CHECKLIST, encoding="utf-8") as f:
        return yaml.safe_load(f)


def normalize_status(value: Any, checklist: dict) -> str | None:
    if not isinstance(value, str):
        return None
    v = re.sub(r"[_\-]+", " ", value.strip().lower())
    for canonical, variants in checklist.get("statuses", {}).items():
        if v == canonical or v in variants:
            return canonical
    return None


def word_count(text: Any) -> int:
    return len(str(text).split())


# ------------------------------------------------------------ environnement

def capture_environment(run_dir: Path | str, packages: list[str] | None = None,
                        overwrite: bool = False) -> Path:
    """Enregistre Python, l'OS et les versions de tous les paquets installés.

    À appeler au DÉBUT du run par run.py. S'il manque à l'étape preuves, il est
    créé à ce moment-là et le fichier l'indique (captured_at_stage).
    """
    from importlib import metadata

    run_dir = Path(run_dir)
    out = run_dir / "environment.json"
    if out.exists() and not overwrite:
        return out
    dists = {}
    for d in metadata.distributions():
        name = d.metadata.get("Name")
        if name:
            dists[name.lower()] = d.version
    if packages:
        dists = {k: v for k, v in dists.items() if k in {p.lower() for p in packages}}
    write_json(out, {
        "captured_at": now_iso(),
        "python": sys.version.split()[0],
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "packages": dict(sorted(dists.items())),
    })
    return out


def ensure_replay_instructions(run_dir: Path, run: dict | None) -> Path:
    out = run_dir / "replay_instructions.md"
    if out.exists():
        return out
    run = run or {}
    cmd = run.get("command") or "python run.py --input <data> --config <config> --run-id <new id>"
    out.write_text(
        "# Replay this run\n\n"
        f"Original run: `{run.get('run_id', run_dir.name)}`\n\n"
        "1. Install the versions listed in `environment.json` (Python and packages).\n"
        "2. Check integrity: `PYTHONPATH=src python -m aegis.evidence verify <run folder>`.\n"
        "3. Run again with the same data, configuration and seed:\n\n"
        f"```\n{cmd}\n```\n\n"
        "4. Compare: `PYTHONPATH=src python -m aegis.replay <run folder> --command \"...\"`; the result "
        "is written to `replay_comparison.json` in the new run.\n",
        encoding="utf-8")
    return out


# ------------------------------------------------------------------ manifeste

def _is_manifest_file(rel: str) -> bool:
    return rel == MANIFEST_NAME or re.fullmatch(rf"{EVIDENCE_DIR}/manifest_v\d+\.json", rel) is not None


def manifest_entries(run_dir: Path | str) -> list[dict]:
    """Une entrée par fichier du run : emplacement, format, taille, SHA-256, date."""
    run_dir = Path(run_dir)
    entries = []
    for p in sorted(run_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(run_dir).as_posix()
        if _is_manifest_file(rel) or any(part.startswith(".") or part == "__pycache__"
                                         for part in p.relative_to(run_dir).parts):
            continue
        stat = p.stat()
        entries.append({
            "path": rel,
            "format": FORMATS.get(p.suffix.lower(), p.suffix.lstrip(".").upper() or "unknown"),
            "size_bytes": stat.st_size,
            "sha256": sha256_file(p),
            # HYPOTHÈSE : date de dernière écriture (la date de création n'est
            # pas fiable sous Linux). Les fichiers n'étant jamais réécrits,
            # elle correspond à la création.
            "created_at": dt.datetime.fromtimestamp(stat.st_mtime, dt.timezone.utc)
                          .isoformat(timespec="seconds"),
        })
    return entries


def next_version(run_dir: Path) -> int:
    nums = [int(m.group(1)) for p in (run_dir / EVIDENCE_DIR).glob("manifest_v*.json")
            if (m := re.fullmatch(r"manifest_v(\d+)\.json", p.name))]
    return max(nums, default=0) + 1


# ----------------------------------------------------------------- complétude

class _Ctx:
    def __init__(self, run_dir: Path, checklist: dict, version: int):
        self.run_dir = run_dir
        self.checklist = checklist
        self.version = version
        self.aliases = checklist.get("aliases", {})
        self._cache: dict[str, tuple[Any, str | None]] = {}

    def rel(self, key: str) -> str:
        return self.checklist["files"][key].format(version=self.version)

    def load(self, key: str) -> tuple[Any, str | None]:
        """Renvoie (données, erreur)."""
        if key not in self._cache:
            p = self.run_dir / self.rel(key)
            if not p.exists():
                self._cache[key] = (MISSING, f"file missing: {self.rel(key)}")
            elif p.stat().st_size == 0:
                self._cache[key] = (MISSING, f"file empty: {self.rel(key)}")
            else:
                try:
                    self._cache[key] = (load_file(p), None)
                except Exception as e:  # illisible = pas utilisable
                    self._cache[key] = (MISSING, f"file unreadable: {self.rel(key)} ({e})")
        return self._cache[key]

    def records(self, key: str, path: str | None) -> tuple[list, str | None]:
        data, err = self.load(key)
        if err:
            return [], err
        recs = get_path(data, path) if isinstance(data, dict) else data
        if recs is MISSING and isinstance(data, list):
            recs = data
        if not isinstance(recs, list):
            return [], f"list '{path}' missing in {self.rel(key)}"
        return recs, None


def _item(iid, comp, status, detail="", blocker=False, blocker_reason="", record=None, field=None):
    d = {"id": iid, "component": comp, "status": status, "detail": detail}
    if record is not None:
        d["record"] = record
    if field is not None:
        d["field"] = field
    if blocker:
        d["blocker"] = True
        d["blocker_reason"] = blocker_reason
    return d


def _check_field(ctx: _Ctx, item: dict) -> dict:
    iid, comp = item["id"], item["component"]
    bl, blr = item.get("blocker", False), item.get("blocker_reason", "")
    data, err = ctx.load(item["file"])
    if err:
        return _item(iid, comp, "missing", err, bl, blr)
    value = get_path(data, item["path"])
    if not is_present(value, item.get("allow_empty", False)):
        return _item(iid, comp, "missing", f"field '{item['path']}' empty or missing in {ctx.rel(item['file'])}", bl, blr)
    check = item.get("check") or {}
    base = (ctx.run_dir / ctx.rel(item["file"])).parent
    if check.get("file_ref"):
        target = base / str(value)
        if not target.is_file() or target.stat().st_size == 0:
            return _item(iid, comp, "missing", f"referenced file not found or empty: {value}", bl, blr)
    if "sha256_of" in check:
        ref = get_path(data, check["sha256_of"])
        target = base / str(ref) if is_present(ref) else None
        if target is None or not target.is_file():
            return _item(iid, comp, "missing", "file to check not found", bl, blr)
        actual = sha256_file(target)
        if actual != str(value).lower():
            return _item(iid, comp, "missing",
                         f"SHA-256 mismatch: recorded {value}, computed {actual}", bl, blr)
    return _item(iid, comp, "complete")


def _check_file(ctx: _Ctx, item: dict) -> dict:
    data, err = ctx.load(item["file"])
    if err:
        return _item(item["id"], item["component"], "missing", err,
                     item.get("blocker", False), item.get("blocker_reason", ""))
    return _item(item["id"], item["component"], "complete", ctx.rel(item["file"]))


def _applies(ctx: _Ctx, item: dict) -> bool:
    conds = item.get("applies_if_any")
    if not conds:
        return True
    for c in conds:
        data, err = ctx.load(c["file"])
        if not err and is_present(get_path(data, c["path"])):
            return True
    return False


def _check_per_record(ctx: _Ctx, item: dict) -> list[dict]:
    iid, comp = item["id"], item["component"]
    recs, err = ctx.records(item["file"], item.get("records_path"))
    out = []
    if err:
        return [_item(f"{iid}.records", comp, "missing", err)]
    id_field = item.get("record_id", "id")
    by_id: dict[str, dict] = {}
    for i, r in enumerate(recs):
        rid = get_field(r, id_field, ctx.aliases)
        key = str(rid) if is_present(rid) else f"#{i + 1}"
        by_id.setdefault(key, r)  # premier enregistrement si doublon
        if not is_present(rid):
            out.append(_item(f"{iid}.{id_field}[{key}]", comp, "missing",
                             f"identifier '{id_field}' missing", record=key, field=id_field))
    expected = item.get("expected_ids")
    keys = list(expected) if expected else list(by_id)
    if "min_records" in item:
        n = len(recs)
        ok = n >= item["min_records"]
        out.append(_item(f"{iid}.count", comp, "complete" if ok else "missing",
                         f"{n} record(s), minimum {item['min_records']}"))
    for key in keys:
        rec = by_id.get(key)
        for f in item["fields"]:
            name = f["field"]
            fid = f"{iid}.{name}[{key}]"
            if rec is None:
                out.append(_item(fid, comp, "missing", f"record '{key}' missing", record=key, field=name))
                continue
            if "only_if" in f and not all(get_field(rec, k, ctx.aliases) == v for k, v in f["only_if"].items()):
                out.append(_item(fid, comp, "excluded", f.get("exclude_reason", ""), record=key, field=name))
                continue
            if "exclude_if" in f and any(get_field(rec, k, ctx.aliases) in v for k, v in f["exclude_if"].items()):
                out.append(_item(fid, comp, "excluded", f.get("exclude_reason", ""), record=key, field=name))
                continue
            val = get_field(rec, name, ctx.aliases)
            if not is_present(val, f.get("allow_empty", False)):
                out.append(_item(fid, comp, "missing", f"field '{name}' empty or missing", record=key, field=name))
            elif "max_words" in f and word_count(val) > f["max_words"]:
                out.append(_item(fid, comp, "missing",
                                 f"{word_count(val)} words, maximum {f['max_words']}", record=key, field=name))
            else:
                out.append(_item(fid, comp, "complete", record=key, field=name))
    return out


def latest_reviews(reviews: list[dict], aliases: dict) -> dict[str, dict]:
    """Le journal est en ajout seul : la dernière ligne d'une alerte fait foi."""
    latest = {}
    for r in reviews or []:
        aid = get_field(r, "alert_id", aliases)
        if is_present(aid):
            latest[str(aid)] = r
    return latest


def _check_reviews(ctx: _Ctx, item: dict) -> list[dict]:
    iid, comp = item["id"], item["component"]
    alerts, err = ctx.records(item["alerts_file"], "alerts")
    if err:
        return [_item(f"{iid}.alerts", comp, "missing", err)]
    rv_data, rv_err = ctx.load(item["reviews_file"])
    reviews = rv_data if isinstance(rv_data, list) else []
    latest = latest_reviews(reviews, ctx.aliases)
    out = []
    for i, a in enumerate(alerts):
        aid = str(get_field(a, "alert_id", ctx.aliases)) if is_present(get_field(a, "alert_id", ctx.aliases)) else f"#{i + 1}"
        rv = latest.get(aid)
        raw_status = get_field(rv, "status", ctx.aliases) if rv else get_field(a, "status", ctx.aliases)
        status = normalize_status(raw_status if raw_status is not MISSING else "new", ctx.checklist)
        fields = list(item["common"])
        if status is None:
            out.append(_item(f"{iid}.status[{aid}]", comp, "missing",
                             f"unknown status: {raw_status!r}", record=aid, field="status"))
            continue
        if status == "new":
            for name in fields + sorted({f for fs in item["by_status"].values() for f in fs}):
                out.append(_item(f"{iid}.{name}[{aid}]", comp, "excluded",
                                 item.get("new_exclude_reason", ""), record=aid, field=name))
            continue
        fields += item["by_status"].get(status, [])
        for name in fields:
            val = get_field(rv, name, ctx.aliases) if rv else MISSING
            ok = is_present(val)
            detail = "" if ok else (f"field '{name}' missing from the review ({status})" if rv
                                    else f"status '{status}' has no line in {ctx.rel(item['reviews_file'])}")
            out.append(_item(f"{iid}.{name}[{aid}]", comp, "complete" if ok else "missing",
                             detail, record=aid, field=name))
    return out


def _check_manifest(ctx: _Ctx, item: dict, entries: list[dict] | None) -> list[dict]:
    iid, comp = item["id"], item["component"]
    bl, blr = item.get("blocker", False), item.get("blocker_reason", "")
    if not entries:
        return [_item(iid, comp, "missing", "file index empty or missing", bl, blr)]
    out = [_item(iid, comp, "complete", f"{len(entries)} files indexed")]
    for field, label in [("path", "locations"), ("format", "formats"),
                         ("sha256", "SHA-256"), ("created_at", "creation dates")]:
        bad = [e.get("path", "?") for e in entries if not is_present(e.get(field))]
        out.append(_item(f"INDEX.{field}", comp, "missing" if bad else "complete",
                         f"missing for: {', '.join(bad)}" if bad else label))
    # L'état de complétude est écrit dans le manifeste par build_evidence.
    out.append(_item("INDEX.completion_status", comp, "complete", "written to the manifest"))
    return out


def evaluate(run_dir: Path | str, checklist: dict | None = None, version: int = 1,
             entries: list[dict] | None = None) -> dict:
    """Calcule la complétude (annexe B.1) et les bloquants (§7.2)."""
    run_dir = Path(run_dir)
    checklist = checklist or load_checklist()
    ctx = _Ctx(run_dir, checklist, version)
    items: list[dict] = []
    for it in checklist["items"]:
        kind = it.get("kind", "field")
        if not _applies(ctx, it):
            items.append(_item(it["id"], it["component"], "excluded", it.get("exclude_reason", "")))
        elif kind == "field":
            items.append(_check_field(ctx, it))
        elif kind == "file":
            items.append(_check_file(ctx, it))
        elif kind == "per_record":
            items.extend(_check_per_record(ctx, it))
        elif kind == "reviews":
            items.extend(_check_reviews(ctx, it))
        elif kind == "manifest":
            items.extend(_check_manifest(ctx, it, entries))
        else:
            raise ValueError(f"unknown item kind: {kind}")

    # A run that stopped or failed can never give a complete pack, even if its files look complete.
    outcome = run_outcome(ctx.load("run")[0])
    if outcome["failed"]:
        items.append(_item("RUN.outcome", "Run identity", "missing",
                           f"run did not finish: {outcome['status']}"))

    applicable = [i for i in items if i["status"] != "excluded"]
    done = [i for i in applicable if i["status"] == "complete"]
    missing = [i for i in applicable if i["status"] == "missing"]
    blockers = [i for i in missing if i.get("blocker")]
    pct = round(100 * len(done) / len(applicable), 2) if applicable else 0.0

    # §7.2 : 100 % des alertes avec code motif et observations
    alerts, _ = ctx.records("alerts", "alerts")
    n_alerts = len(alerts)
    with_rc = sum(1 for a in alerts if is_present(get_field(a, "reason_code", ctx.aliases))
                  and is_present(get_field(a, "observations", ctx.aliases)))
    threshold = checklist.get("completion_threshold", 95)

    return {
        "checklist_version": checklist.get("checklist_version"),
        "computed_at": now_iso(),
        "run_outcome": outcome,
        "numerator": len(done),
        "denominator": len(applicable),
        "excluded_count": len(items) - len(applicable),
        "percent": pct,
        "threshold": threshold,
        "meets_threshold": pct >= threshold,
        # Annexe B.1 : incomplet dès qu'un élément manque, même au-dessus de 95 %
        "status": "complete" if not missing else "incomplete",
        "acceptance_blocked": bool(blockers),
        "blockers": [{"id": b["id"], "reason": b.get("blocker_reason", ""), "detail": b["detail"]} for b in blockers],
        "alert_reason_coverage": {
            "alerts": n_alerts,
            "with_reason_code_and_observations": with_rc,
            "percent": round(100 * with_rc / n_alerts, 2) if n_alerts else 100.0,
            "required_percent": 100,
        },
        "missing": [{k: i[k] for k in ("id", "component", "detail")} for i in missing],
        "excluded": [{"id": i["id"], "reason": i["detail"]} for i in items if i["status"] == "excluded"],
        "items": items,
    }


# ------------------------------------------------------- alertes AN08 et résumé

def evidence_gap_alerts(run_id: str, completeness: dict) -> list[dict]:
    """One AN08 alert (EVIDENCE_GAP, severity High per brief Appendix A.1) per incomplete component.

    Groups that contain an acceptance blocker (brief section 7.2) are flagged and ranked first.
    """
    groups: dict[str, list[dict]] = {}
    for m in completeness["missing"]:
        groups.setdefault(m["component"], []).append(m)
    blocker_ids = {b["id"] for b in completeness.get("blockers", [])}
    alerts = []
    for comp, ms in sorted(groups.items()):
        slug = re.sub(r"[^A-Z0-9]+", "_", comp.upper()).strip("_")
        blocking = [m["id"] for m in ms if m["id"] in blocker_ids]
        alerts.append({
            "acceptance_blocker": bool(blocking),
            "blocking_items": blocking,
            "alert_id": f"{run_id}-AN08-{slug}",
            "anomaly_type": "AN08",
            "reason_code": "EVIDENCE_GAP",
            "severity": "High",
            "component": comp,
            "missing_count": len(ms),
            "missing_items": [m["id"] for m in ms],
            "explanation": (f"{len(ms)} evidence item(s) missing in component '{comp}'. "
                            "The evidence pack stays incomplete until they are added in a new version."),
            "status": "New",
        })
    alerts.sort(key=lambda g: (not g["acceptance_blocker"], -g["missing_count"], g["component"]))
    for i, g in enumerate(alerts, 1):
        g["rank"] = i
    return alerts


def summary_metrics(run_dir: Path, checklist: dict) -> dict:
    ctx = _Ctx(run_dir, checklist, 0)
    alerts, _ = ctx.records("alerts", "alerts")
    rv, _ = ctx.load("reviews")
    latest = latest_reviews(rv if isinstance(rv, list) else [], ctx.aliases)
    by_sev: dict[str, int] = {}
    by_status: dict[str, int] = {}
    by_reason: dict[str, int] = {}
    by_method: dict[str, int] = {}
    for a in alerts:
        aid = str(get_field(a, "alert_id", ctx.aliases))
        st = get_field(latest[aid], "status", ctx.aliases) if aid in latest else get_field(a, "status", ctx.aliases)
        st = normalize_status(st if st is not MISSING else "new", checklist) or str(st)
        for d, k in ((by_sev, a.get("severity")), (by_status, st),
                     (by_reason, a.get("reason_code")), (by_method, a.get("method"))):
            d[str(k)] = d.get(str(k), 0) + 1
    data, _ = ctx.load("source")
    rows = None
    if isinstance(data, dict) and is_present(data.get("dataset_file")):
        p = (run_dir / ctx.rel("source")).parent / data["dataset_file"]
        if p.suffix == ".csv" and p.exists():
            with open(p, encoding="utf-8") as f:
                rows = max(sum(1 for _ in f) - 1, 0)
    # Les zéros sont écrits explicitement (annexe B.1).
    return {
        "computed_at": now_iso(),
        "input_rows": rows,
        "alert_count": len(alerts),
        "reviewed_count": sum(v for k, v in by_status.items() if k != "new"),
        "alerts_by_severity": by_sev,
        "alerts_by_status": {s: by_status.get(s, 0) for s in checklist.get("statuses", {})} | by_status,
        "alerts_by_reason_code": by_reason,
        "alerts_by_method": by_method,
        # Who reviewed and what business context was added (requested by SG GSC, Q&A of 15/12).
        "reviewers": sorted({str(get_field(r, "reviewer_id", ctx.aliases)) for r in (rv if isinstance(rv, list) else [])
                             if is_present(get_field(r, "reviewer_id", ctx.aliases))}),
        "decisions_recorded": len(rv) if isinstance(rv, list) else 0,
        "decisions_with_business_comment": sum(
            1 for r in (rv if isinstance(rv, list) else []) if is_present(get_field(r, "business_comment", ctx.aliases))),
        "business_comments_count": len(load_business_comments(run_dir, checklist)),
    }


# ---------------------------------------------------------- business comments

def load_business_comments(run_dir: Path | str, checklist: dict | None = None) -> list[dict]:
    checklist = checklist or load_checklist()
    p = Path(run_dir) / checklist["files"].get("business_comments", "business_comments.jsonl")
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def add_business_comment(run_dir: Path | str, author_id: str, comment: str, role: str | None = None,
                         about: str | None = None) -> dict:
    """Append a signed business comment to the run and build a new evidence version.

    A comment explains context for SG GSC (for example why a movement is expected). It never
    changes the data or a reviewer decision: the tool flags, people decide, nothing is corrected.
    `about` may name an alert ID or a topic. The file is append-only; nothing is erased.
    """
    run_dir = Path(run_dir)
    if not str(author_id or "").strip():
        raise ValueError("missing required field: author_id")
    if not str(comment or "").strip():
        raise ValueError("missing required field: comment")
    checklist = load_checklist()
    p = run_dir / checklist["files"].get("business_comments", "business_comments.jsonl")
    existing = load_business_comments(run_dir, checklist)
    record = {"comment_id": f"BC-{len(existing) + 1:03d}", "author_id": author_id.strip(), "role": role,
              "written_at": now_iso(), "about": about, "comment": comment.strip()}
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    build_evidence(run_dir)
    return record


# --------------------------------------------------------------- construction

def build_evidence(run_dir: Path | str, checklist_path: Path | str | None = None,
                   make_report: bool = True) -> dict:
    """Étape 6 : crée une nouvelle version du paquet de preuves du run.

    Renvoie le dictionnaire de complétude (avec 'version' et 'manifest_path').
    """
    run_dir = Path(run_dir)
    if not run_dir.is_dir():
        raise FileNotFoundError(run_dir)
    checklist = load_checklist(checklist_path)
    ctx = _Ctx(run_dir, checklist, 0)
    run, _ = ctx.load("run")
    run = run if isinstance(run, dict) else {}
    run_id = run.get("run_id") or run_dir.name
    version = next_version(run_dir)
    ev = run_dir / EVIDENCE_DIR
    ev.mkdir(exist_ok=True)

    warnings = []
    if not (run_dir / checklist["files"]["environment"]).exists():
        capture_environment(run_dir)
        warnings.append("environment.json missing: versions captured at the evidence stage, not at run start")
    ensure_replay_instructions(run_dir, run)
    write_json(run_dir / checklist["files"]["summary"].format(version=version),
               summary_metrics(run_dir, checklist))

    report_rel = checklist["files"]["report"].format(version=version)
    if make_report:
        from .report import render_report
        (run_dir / report_rel).write_text("<!-- draft -->", encoding="utf-8")

    comp = evaluate(run_dir, checklist, version, entries=manifest_entries(run_dir))
    comp.update({"run_id": run_id, "version": version, "warnings": warnings})

    gaps = evidence_gap_alerts(run_id, comp)
    created_at = now_iso()
    comp["retention"] = retention_for(created_at, load_policy())
    # AN08 alerts also inside completeness, so the app can show them with their severity.
    comp["evidence_gap_alerts"] = gaps
    write_json(ev / f"completeness_v{version}.json", comp)
    write_json(ev / f"evidence_gap_alerts_v{version}.json", gaps)
    if make_report:
        (run_dir / report_rel).write_text(
            render_report(run_dir, comp, manifest_entries(run_dir), checklist, gaps), encoding="utf-8")

    manifest = {
        "run_id": run_id,
        "manifest_version": version,
        "created_at": created_at,
        "hash_algorithm": "SHA-256",
        "checklist_version": checklist.get("checklist_version"),
        "completion": {
            "status": comp["status"],
            "percent": comp["percent"],
            "numerator": comp["numerator"],
            "denominator": comp["denominator"],
            "acceptance_blocked": comp["acceptance_blocked"],
            "missing_count": len(comp["missing"]),
            "run_outcome": comp["run_outcome"]["status"],
        },
        "retention": comp["retention"],
        "note": "manifest*.json files are not listed (a file cannot contain its own hash).",
        "files": manifest_entries(run_dir),
    }
    write_json(ev / f"manifest_v{version}.json", manifest)
    write_json(run_dir / MANIFEST_NAME, manifest)  # pointeur vers la dernière version
    comp["manifest_path"] = str(ev / f"manifest_v{version}.json")
    comp["report_path"] = str(run_dir / report_rel) if make_report else None
    return comp


def verify(run_dir: Path | str, manifest_path: Path | str | None = None) -> dict:
    """Recalcule chaque SHA-256 et le compare au manifeste."""
    run_dir = Path(run_dir)
    mpath = Path(manifest_path) if manifest_path else run_dir / MANIFEST_NAME
    if not mpath.exists():
        return {"ok": False, "error": f"manifest missing: {mpath}", "modified": [], "missing": [], "extra": []}
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    listed = {e["path"]: e for e in manifest.get("files", [])}
    modified, missing = [], []
    for rel, e in listed.items():
        p = run_dir / rel
        if not p.exists():
            missing.append(rel)
        elif sha256_file(p) != e["sha256"]:
            modified.append({"path": rel, "expected": e["sha256"], "actual": sha256_file(p)})
    current = {e["path"] for e in manifest_entries(run_dir)}
    extra = sorted(current - set(listed))
    return {
        "ok": not modified and not missing,
        "manifest": str(mpath),
        "manifest_version": manifest.get("manifest_version"),
        "checked": len(listed),
        "modified": modified,
        "missing": missing,
        # Fichiers ajoutés après le manifeste (ex. une version de preuves plus récente) :
        # signalés mais ils ne rendent pas la vérification fausse.
        "extra": extra,
        "verified_at": now_iso(),
    }


# ----------------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="AEGIS evidence module")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build the evidence pack of a run")
    b.add_argument("run_dir")
    b.add_argument("--checklist", default=None)
    b.add_argument("--no-report", action="store_true")
    v = sub.add_parser("verify", help="check SHA-256 hashes against the manifest")
    v.add_argument("run_dir")
    v.add_argument("--manifest", default=None)
    e = sub.add_parser("env", help="record software versions")
    e.add_argument("run_dir")
    a = ap.parse_args(argv)

    if a.cmd == "build":
        c = build_evidence(a.run_dir, a.checklist, make_report=not a.no_report)
        print(f"Run {c['run_id']} - evidence v{c['version']}: {c['percent']} % "
              f"({c['numerator']}/{c['denominator']}), status {c['status']}"
              + (", ACCEPTANCE BLOCKED" if c["acceptance_blocked"] else ""))
        for m in c["missing"][:30]:
            print(f"  missing  {m['id']}  {m['detail']}")
        if len(c["missing"]) > 30:
            print(f"  ... {len(c['missing']) - 30} more, see completeness_v{c['version']}.json")
        for w in c["warnings"]:
            print(f"  warning  {w}")
        return 0 if c["status"] == "complete" else 1
    if a.cmd == "verify":
        r = verify(a.run_dir, a.manifest)
        print(json.dumps(r, indent=2, ensure_ascii=False))
        return 0 if r["ok"] else 1
    if a.cmd == "env":
        print(capture_environment(a.run_dir, overwrite=False))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
