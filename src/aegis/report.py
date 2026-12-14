"""Rapport HTML lisible du paquet de preuves AEGIS (un seul fichier, sans dépendance web).

Appelé par evidence.build_evidence ; peut aussi être lancé seul :
  PYTHONPATH=src python -m aegis.report runs/RUN-xxx   (nouvelle version de preuves)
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
.ok{color:#1a7f37}.ko{color:#c62828}.warn{color:#9a6700}
table{border-collapse:collapse;width:100%;background:#fff;font-size:13px}
th,td{border:1px solid #dde1e7;padding:5px 8px;text-align:left;vertical-align:top}
th{background:#eef1f5}
code{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px;word-break:break-all}
details{margin:6px 0} .pill{border-radius:10px;padding:1px 8px;font-size:12px;background:#eef1f5}
.High{background:#fde2e1}.Medium{background:#fff1c2}.Low{background:#e3f2e6}
"""


def e(v: Any) -> str:
    if v is None or v is ev.MISSING:
        return "<span class='sub'>—</span>"
    if isinstance(v, (dict, list)):
        return f"<code>{html.escape(json.dumps(v, ensure_ascii=False, default=str)[:600])}</code>"
    return html.escape(str(v))


def table(rows: list[dict], cols: list[tuple[str, str]], empty: str = "Aucun") -> str:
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
                     "decision": ev.get_field(r, "reason", aliases) if r else None})

    pct_cls = "ok" if comp["meets_threshold"] else "ko"
    st_cls = "ok" if comp["status"] == "complete" else "warn"
    blocked = comp["acceptance_blocked"]
    cov = comp["alert_reason_coverage"]

    by_comp: dict[str, list[int]] = {}
    for it in comp["items"]:
        c = by_comp.setdefault(it["component"], [0, 0, 0])
        c[{"complete": 0, "missing": 1, "excluded": 2}[it["status"]]] += 1
    comp_rows = [{"component": k, "complete": v[0], "missing": v[1], "excluded": v[2],
                  "pct": f"{round(100 * v[0] / (v[0] + v[1]), 1)} %" if v[0] + v[1] else "n/a"}
                 for k, v in by_comp.items()]

    replay_html = "<p class='sub'>Ce run n'est pas un rejeu.</p>"
    if isinstance(replay, dict):
        ok = replay.get("identical")
        replay_html = (f"<p class='{'ok' if ok else 'ko'}'><b>{'Résultats identiques' if ok else 'Écarts détectés'}</b>"
                       f" — run d'origine <code>{e(replay.get('original_run_id'))}</code>, "
                       f"{e(replay.get('matched'))} alertes retrouvées, "
                       f"{len(replay.get('only_in_original', []))} disparues, "
                       f"{len(replay.get('only_in_replay', []))} nouvelles, "
                       f"écart de score max {e(replay.get('max_score_diff'))} "
                       f"(tolérance {e(replay.get('tolerance'))}).</p>")

    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"><title>Preuves AEGIS — {e(comp.get('run_id'))}</title>
<style>{CSS}</style></head><body><main>
<h1>Paquet de preuves AEGIS — run {e(comp.get('run_id'))}</h1>
<div class="sub">Version de preuves {e(comp.get('version'))} · checklist {e(comp.get('checklist_version'))} ·
calculé le {e(comp.get('computed_at'))}</div>

<div class="cards">
  <div class="card">Complétude<b class="{pct_cls}">{comp['percent']} %</b>{comp['numerator']} / {comp['denominator']} éléments, seuil {comp['threshold']} %</div>
  <div class="card">Statut du paquet<b class="{st_cls}">{'complet' if comp['status'] == 'complete' else 'incomplet'}</b>{len(comp['missing'])} élément(s) manquant(s)</div>
  <div class="card">Acceptation (§7.2)<b class="{'ko' if blocked else 'ok'}">{'bloquée' if blocked else 'possible'}</b>{len(comp['blockers'])} bloquant(s)</div>
  <div class="card">Alertes avec code motif et observations<b class="{'ok' if cov['percent'] == 100 else 'ko'}">{cov['percent']} %</b>{cov['with_reason_code_and_observations']} / {cov['alerts']}</div>
  <div class="card">Exclusions<b>{comp['excluded_count']}</b>avec raison enregistrée</div>
</div>

<h2>Identité du run</h2>
{table([{"run_id": run.get("run_id"), "started_at": run.get("started_at"), "ended_at": run.get("ended_at"),
         "started_by": run.get("started_by"), "dataset_role": run.get("dataset_role"),
         "replay_of": run.get("replay_of")}],
       [("run_id", "Run"), ("started_at", "Début"), ("ended_at", "Fin"), ("started_by", "Lancé par"),
        ("dataset_role", "Jeu"), ("replay_of", "Rejeu de")])}

<h2>Données d'entrée</h2>
{table([source] if isinstance(source, dict) else [],
       [("source_url", "Source BIS"), ("download_date", "Téléchargé le"), ("source_file_name", "Fichier source"),
        ("source_sha256", "SHA-256 source"), ("dataset_file", "Jeu utilisé"), ("dataset_sha256", "SHA-256 jeu"),
        ("schema_version", "Version du schéma")], "Fichier source.json absent")}

<h2>Bloquants et éléments manquants</h2>
{table(comp['blockers'], [("id", "Élément"), ("reason", "Bloquant"), ("detail", "Détail")], "Aucun bloquant")}
<details {'open' if comp['missing'] else ''}><summary>{len(comp['missing'])} élément(s) manquant(s)</summary>
{table(comp['missing'], [("id", "Élément"), ("component", "Composante"), ("detail", "Détail")], "Aucun élément manquant")}
</details>
<h3>Alertes d'écart de preuve (AN08)</h3>
{table(gaps or [], [("alert_id", "Alerte"), ("severity", "Sévérité"), ("missing_count", "Manquants"), ("explanation", "Explication")], "Aucune alerte d'écart")}

<h2>Complétude par composante (annexe B)</h2>
{table(comp_rows, [("component", "Composante"), ("complete", "Complets"), ("missing", "Manquants"), ("excluded", "Exclus"), ("pct", "Taux")])}
<details><summary>Exclusions et raisons ({comp['excluded_count']})</summary>
{table(comp['excluded'], [("id", "Élément"), ("reason", "Raison")])}</details>

<h2>Configuration et méthodes</h2>
{table([config] if isinstance(config, dict) else [], [("controls_version", "Version du catalogue"), ("thresholds", "Seuils"), ("countries", "Pays"), ("series", "Séries")])}
<p></p>
{table(model.get("methods", []) if isinstance(model, dict) else [], [("method_id", "Méthode"), ("name", "Nom"), ("version", "Version"), ("settings", "Réglages"), ("training_period", "Période d'apprentissage"), ("random_seed", "Graine")])}

<h2>Journal d'exécution</h2>
{table(steps if isinstance(steps, list) else [], [("step", "Étape"), ("status", "Statut"), ("started_at", "Début"), ("ended_at", "Fin"), ("row_count", "Lignes"), ("warnings", "Avertissements"), ("failures", "Échecs")])}

<h2>Résultats des contrôles qualité</h2>
{table(quality.get("checks", []) if isinstance(quality, dict) else [], [("control_id", "Contrôle"), ("name", "Nom"), ("status", "Résultat"), ("severity", "Sévérité"), ("affected_count", "Lignes concernées")])}

<h2>Alertes et décisions ({len(rows)})</h2>
{table(rows, [("rank", "Rang"), ("alert_id", "Alerte"), ("country", "Pays"), ("period", "Période"), ("value", "Valeur"),
              ("method", "Méthode"), ("score", "Score"), ("threshold", "Seuil"), ("severity", "Sévérité"),
              ("reason_code", "Code motif"), ("explanation", "Explication"), ("status", "Statut"),
              ("reviewer", "Relecteur"), ("decision", "Motif de décision")], "Aucune alerte (zéro enregistré)")}

<h2>Rejeu</h2>
{replay_html}

<h2>Index des fichiers (manifeste)</h2>
{table(entries, [("path", "Fichier"), ("format", "Format"), ("size_bytes", "Octets"), ("sha256", "SHA-256"), ("created_at", "Créé le")])}
<p class="sub">Les empreintes SHA-256 permettent de détecter toute modification ultérieure ; elles ne l'empêchent pas.
Vérification : <code>PYTHONPATH=src python -m aegis.evidence verify &lt;dossier du run&gt;</code></p>
</main></body></html>
"""


if __name__ == "__main__":
    import sys
    c = ev.build_evidence(sys.argv[1])
    print(c["report_path"])
