"""Calculations behind the app screens (no Streamlit here, so they can be tested alone).

Method labels, execution log, review-time statistics, detection settings and run history filters.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pandas as pd

# Detection methods: id -> (French name, English name, Romanian name). An unknown id is shown as it is.
METHOD_NAMES = {
    "M1_RULES": ("Règles fixes", "Fixed rules", "Reguli fixe"),
    "M2_CROSS_SERIES": ("Cohérence crédit et ratio", "Credit and ratio consistency", "Coerență credit și raport"),
    "M3_MEDIAN_MAD": ("Variation contre l'historique", "Change against own history", "Variație față de istoricul propriu"),
    "M4_PEER": ("Comparaison aux autres pays", "Comparison with peer countries", "Comparație cu alte țări"),
    "M5_CUSUM": ("CUSUM (changement durable)", "CUSUM (lasting shift)", "CUSUM (schimbare persistentă)"),
    "M6_ISOLATION_FOREST": ("Isolation Forest (apprentissage automatique)", "Isolation Forest (machine learning)", "Isolation Forest (învățare automată)"),
    "M7_ROLLING_AVERAGE": ("Écart à la moyenne glissante", "Gap to rolling average", "Abatere de la media mobilă"),
    "M8_POINT_CHANGE": ("Variation en points (séries à valeurs négatives)", "Change in points (series with negative values)",
                        "Variație în puncte (serii cu valori negative)"),
}


def method_label(code, french: bool = True, lang: str | None = None) -> str:
    names = METHOD_NAMES.get(code)
    if not names:
        return str(code or "-")
    if lang == "Română":
        return names[2]
    if lang == "English":
        return names[1]
    return names[0] if french else names[1]


# ------------------------------------------------------------------ execution log
def read_steps(run_dir: Path) -> list[dict]:
    path = Path(run_dir) / "logs" / "steps.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def log_issues(steps: list[dict]) -> list[dict]:
    """Only what needs attention: one row per warning or failure. Empty when everything went well."""
    rows = []
    for s in steps:
        for kind, key in (("failure", "failures"), ("warning", "warnings")):
            rows += [{"step": s["step"], "kind": kind, "message": m, "at": s.get("ended_at", "")} for m in s.get(key, [])]
        if s.get("status") == "failed" and not s.get("failures"):
            rows.append({"step": s["step"], "kind": "failure", "message": "step failed", "at": s.get("ended_at", "")})
    return rows


# ------------------------------------------------------------------ review time
def review_times(reviews: list[dict], alerts: list[dict] | None = None) -> pd.DataFrame:
    """One row per timed decision. Decisions without a usable duration are left out."""
    by_alert = {a["alert_id"]: a for a in (alerts or [])}
    rows = []
    for r in reviews:
        try:
            seconds = float(r.get("review_seconds"))
        except (TypeError, ValueError):
            continue
        if seconds != seconds or seconds < 0:  # NaN or negative
            continue
        a = by_alert.get(r.get("alert_id"), {})
        rows.append({"alert_id": r.get("alert_id"), "reviewer": r.get("reviewer_id", ""), "status": r.get("status", ""),
                     "anomaly_id": a.get("anomaly_id", ""), "seconds": seconds})
    return pd.DataFrame(rows, columns=["alert_id", "reviewer", "status", "anomaly_id", "seconds"])


def time_summary(times: pd.DataFrame, target_seconds: float) -> dict:
    if times.empty:
        return {"count": 0, "median": 0.0, "mean": 0.0, "p90": 0.0, "min": 0.0, "max": 0.0, "within_target_pct": 0.0}
    s = times["seconds"]
    return {"count": int(len(s)), "median": float(s.median()), "mean": float(s.mean()), "p90": float(s.quantile(.9)),
            "min": float(s.min()), "max": float(s.max()), "within_target_pct": float((s <= target_seconds).mean() * 100)}


# ------------------------------------------------------------------ detection settings
# path in config/profile.yaml -> (French meaning, English meaning, Romanian meaning, control)
SETTING_INFO = {
    "expected_first_period": ("Premier trimestre attendu", "First expected quarter", "Primul trimestru așteptat", "DQ-01"),
    "expected_last_period": ("Dernier trimestre attendu", "Last expected quarter", "Ultimul trimestru așteptat", "DQ-01, DQ-04"),
    "expected_rows": ("Nombre de lignes attendu", "Expected number of rows", "Numărul de linii așteptat", "LD-04"),
    "row_tolerance_pct": ("Écart toléré sur le nombre de lignes (%)", "Row count tolerance (%)", "Abatere tolerată a numărului de linii (%)", "LD-04"),
    "max_data_age_days": ("Âge maximal du fichier (jours)", "Maximum file age (days)", "Vechimea maximă a fișierului (zile)", "LD-05"),
    "thresholds.value_limits.credit": ("Limites du crédit [min, max]", "Credit limits [min, max]", "Limite de credit [min, max]", "DQ-03"),
    "thresholds.value_limits.ratio": ("Limites du ratio [min, max]", "Ratio limits [min, max]", "Limite de raport [min, max]", "DQ-03"),
    "thresholds.cross_series.tolerance_pct": ("Tolérance crédit/ratio (variation du PIB implicite, %)", "Credit/ratio tolerance (implied GDP change, %)",
                                              "Toleranță credit/raport (variația PIB-ului implicit, %)", "DT-03"),
    "thresholds.unusual_change.window": ("Fenêtre d'historique (trimestres)", "History window (quarters)", "Fereastră de istoric (trimestre)", "DT-01"),
    "thresholds.unusual_change.min_history": ("Historique minimal (variations)", "Minimum history (changes)", "Istoric minim (variații)", "DT-01"),
    "thresholds.unusual_change.threshold": ("Seuil d'alerte (score robuste)", "Alert threshold (robust score)", "Prag de alertă (scor robust)", "DT-01"),
    "thresholds.unusual_change.high_from": ("Gravité élevée à partir de (score)", "High severity from (score)", "Gravitate ridicată de la (scor)", "DT-01"),
    "thresholds.unusual_change.shift_min": ("Décalage durable : durée minimale (trimestres)", "Persistent shift: minimum length (quarters)",
                                            "Decalaj persistent: durată minimă (trimestre)", "DT-01"),
    "thresholds.unusual_change.shift_max": ("Décalage durable : durée maximale (trimestres)", "Persistent shift: maximum length (quarters)",
                                            "Decalaj persistent: durată maximă (trimestre)", "DT-01"),
    "thresholds.stale.min_repeats": ("Répétitions minimales d'une valeur figée", "Minimum repeats of a stale value", "Repetări minime ale unei valori înghețate", "DT-02"),
    "thresholds.peer.threshold": ("Seuil d'écart avec les autres pays (score robuste)", "Peer divergence threshold (robust score)",
                                  "Prag de abatere față de alte țări (scor robust)", "DT-04"),
    "thresholds.peer.min_group": ("Nombre minimal de pays comparés", "Minimum number of peer countries", "Număr minim de țări comparate", "DT-04"),
    "thresholds.peer.min_spread": ("Dispersion minimale entre pays", "Minimum spread between countries", "Dispersie minimă între țări", "DT-04"),
}


def flatten(data, prefix: str = "") -> dict:
    """Nested settings -> {'thresholds.peer.threshold': 3.5, ...}. A list is kept as one value."""
    out = {}
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, dict):
            out.update(flatten(value, path))
        else:
            out[path] = value
    return out


def set_path(data: dict, path: str, value) -> None:
    """Inverse of flatten(): write `value` at dotted `path` back into nested dicts. Every intermediate key must already exist."""
    *parents, last = path.split(".")
    node = data
    for key in parents:
        node = node[key]
    node[last] = value


def settings_rows(profile: dict, french: bool = True, lang: str | None = None) -> list[dict]:
    flat = flatten(profile)
    idx = 2 if lang == "Română" else (1 if lang == "English" else (0 if french else 1))
    return [{"setting": SETTING_INFO[p][idx], "value": json.dumps(flat[p], ensure_ascii=False) if isinstance(flat[p], list) else str(flat[p]),
             "control": SETTING_INFO[p][3], "path": p} for p in SETTING_INFO if p in flat]


def settings_diff(used: dict, current: dict) -> list[dict]:
    """Differences between the settings a run recorded and the profile now in force.

    Only keys of the current profile are compared: the run copy also holds the catalogue version, countries and series.
    """
    now, then = flatten(current), flatten(used)
    return [{"path": p, "used": then.get(p, "(absent)"), "current": now[p]} for p in now if then.get(p, "(absent)") != now[p]]


# ------------------------------------------------------------------ run history
def history_frame(runs: list[dict]) -> pd.DataFrame:
    """`runs` = [load_run(...) results]. One row per run."""
    rows = []
    for r in runs:
        started = r["run"].get("started_at") or ""
        rows.append({"run": Path(r["dir"]).name, "started": started, "by": r["run"].get("started_by") or "",
                     "status": r["run"].get("status") or "", "dataset": r["source"].get("dataset_file") or "",
                     "alerts": len(r["alerts"]), "reviewed": sum(a["status"] != "New" for a in r["alerts"]),
                     "evidence %": r["completeness"].get("percent")})
    return pd.DataFrame(rows, columns=["run", "started", "by", "status", "dataset", "alerts", "reviewed", "evidence %"])


def filter_history(df: pd.DataFrame, *, statuses=(), datasets=(), authors=(), since: dt.date | None = None,
                   until: dt.date | None = None, text: str = "") -> pd.DataFrame:
    out = df
    if statuses:
        out = out[out["status"].isin(statuses)]
    if datasets:
        out = out[out["dataset"].isin(datasets)]
    if authors:
        out = out[out["by"].isin(authors)]
    day = out["started"].str[:10]
    if since:
        out = out[day.loc[out.index] >= since.isoformat()]
    if until:
        out = out[day.loc[out.index] <= until.isoformat()]
    if text:
        out = out[out["run"].str.contains(text, case=False, regex=False)]
    return out


# ------------------------------------------------------------------ evidence-gap alerts (AN08)
def gap_rows(gaps: list[dict]) -> list[dict]:
    return [{"rank": g.get("rank"), "component": g.get("component"), "blocker": bool(g.get("acceptance_blocker")),
             "missing": g.get("missing_count", len(g.get("missing_items", []))), "items": ", ".join(g.get("missing_items", [])),
             "explanation": g.get("explanation", "")} for g in gaps]


# ------------------------------------------------------------------ where to find what
# (question FR, question EN, page, tab index or None, tab label FR, tab label EN, extra clicks)
INFO_MAP = [
    ("Quelles alertes dois-je traiter ?", "Which alerts must I handle?", "queue", 0, "À traiter", "To handle", 0),
    ("Toutes les alertes, filtrées par méthode", "All alerts, filtered by method", "queue", 1, "Toutes les alertes", "All alerts", 0),
    ("Décider sur une alerte", "Decide on an alert", "review", None, "", "", 0),
    ("Lancer une analyse", "Run an analysis", "run", None, "", "", 0),
    ("Le fichier est-il complet et valide ?", "Is the file complete and valid?", "quality", None, "", "", 0),
    ("Répartition des alertes par gravité", "Alerts by severity", "overview", 0, "Gravité et types", "Severity and types", 0),
    ("Preuves manquantes (alertes AN08)", "Missing evidence (AN08 alerts)", "evidence", 0, "Dossier de preuves", "Evidence pack", 0),
    ("Vérifier ou rejouer une analyse", "Verify or replay a run", "evidence", 0, "Dossier de preuves", "Evidence pack", 1),
    ("Journal d'exécution", "Execution log", "evidence", 1, "Journal d'exécution", "Execution log", 0),
    ("Historique des analyses", "Run history", "evidence", 2, "Historique des analyses", "Run history", 0),
    ("Seuils de détection et version des réglages", "Detection thresholds and settings version", "settings", None, "", "", 0),
    ("Règles et responsables des contrôles", "Control rules and owners", "controls", None, "", "", 0),
    ("Test à l'aveugle", "Blind test", "blind", 0, "Test à l'aveugle", "Blind test", 0),
    ("Temps de relecture", "Review time", "blind", 1, "Temps de relecture", "Review time", 0),
]
# Romanian text for INFO_MAP, keyed by the English question (unique per row) so INFO_MAP itself
# (and the clicks()/tests reading it by position) never has to change shape.
INFO_MAP_RO = {
    "Which alerts must I handle?": ("Ce alerte trebuie să tratez?", "De revizuit"),
    "All alerts, filtered by method": ("Toate alertele, filtrate după metodă", "Toate alertele"),
    "Decide on an alert": ("Decideți asupra unei alerte", ""),
    "Run an analysis": ("Lansați o analiză", ""),
    "Is the file complete and valid?": ("Fișierul este complet și valid?", ""),
    "Alerts by severity": ("Repartiția alertelor după gravitate", "Gravitate și tipuri"),
    "Missing evidence (AN08 alerts)": ("Dovezi lipsă (alerte AN08)", "Dosar de probe"),
    "Verify or replay a run": ("Verificați sau reluați o analiză", "Dosar de probe"),
    "Execution log": ("Jurnal de execuție", "Jurnal de execuție"),
    "Run history": ("Istoricul analizelor", "Istoricul analizelor"),
    "Detection thresholds and settings version": ("Praguri de detectare și versiunea setărilor", ""),
    "Control rules and owners": ("Reguli și responsabili ai controalelor", ""),
    "Blind test": ("Test orb", "Test orb"),
    "Review time": ("Timp de revizuire", "Timp de revizuire"),
}


def clicks(entry) -> int:
    """Menu click, plus one if the information sits on a tab other than the first, plus any extra click."""
    _, _, _, tab, _, _, extra = entry
    return 1 + (1 if tab else 0) + extra
