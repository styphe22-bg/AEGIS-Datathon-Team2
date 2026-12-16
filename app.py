"""AEGIS application:  streamlit run app.py   (owner: Imene)"""
from __future__ import annotations

import csv
import io
import json
import math
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from html import escape
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import yaml

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from aegis import evidence as ev  # noqa: E402
from aegis import insights as ins  # noqa: E402
from aegis import pipeline as pl  # noqa: E402
import profile_sync  # noqa: E402  (Emira's check that catalogue and settings agree; path set by pipeline)
import ui  # noqa: E402
from ui import T  # noqa: E402

st.set_page_config(page_title="AEGIS", page_icon=":material/shield:", layout="wide")

ROLES = ["Production analyst", "Business reviewer", "Control owner", "Model or data specialist", "Internal reviewer or auditor"]
PAGES = ["home", "queue", "review", "run", "overview", "quality", "evidence", "settings", "controls", "blind"]
PAGE_ALIASES = {"alerts": "queue", "history": "evidence"}  # pages merged into others
ICONS = {'home': 'home', 'queue': 'inbox', 'overview': 'dashboard', 'run': 'play_circle', 'review': 'how_to_reg', 'quality': 'verified', 'evidence': 'lock', 'settings': 'tune', 'controls': 'menu_book', 'blind': 'target'}
PAGE_NAMES = {
    "home": ("Accueil et mode d'emploi", "Start here", "Acasă și mod de utilizare"), "queue": ("File de travail", "Work queue", "Coadă de lucru"),
    "overview": ("Tableau de bord", "Dashboard", "Tablou de bord"),
    "run": ("Lancer une analyse", "Run an analysis", "Lansați o analiză"),
    "review": ("Revue humaine", "Human review", "Revizuire umană"), "quality": ("Qualité des données", "Data quality", "Calitatea datelor"),
    "evidence": ("Preuves et audit", "Evidence and audit", "Probe și audit"),
    "settings": ("Réglages des seuils", "Detection settings", "Setări de detectare"),
    "controls": ("Catalogue des contrôles", "Control catalogue", "Catalog de controale"), "blind": ("Évaluation", "Evaluation", "Evaluare")}
MENU = [(("Démarrer", "Start", "Start"), ["home"]),
        (("Travailler", "Work", "Lucru"), ["run", "queue", "review"]),
        (("Comprendre", "Understand", "Înțelegere"), ["overview", "quality"]),
        (("Prouver et contrôler", "Prove and control", "Dovezi și control"), ["evidence", "settings", "controls", "blind"])]
assert sorted(p for _, ms in MENU for p in ms) == sorted(PAGES)
ROLE_NAMES = {
    "Production analyst": ("Analyste de production", "lance les analyses", "runs analyses", "Analist de producție", "lansează analizele"),
    "Business reviewer": ("Relecteur métier", "décide pour chaque alerte", "decides on each alert", "Relector de business", "decide pentru fiecare alertă"),
    "Control owner": ("Responsable des contrôles", "consulte règles et seuils", "reads rules and thresholds", "Responsabil de controale", "consultă regulile și pragurile"),
    "Model or data specialist": ("Spécialiste données et modèles", "analyse les méthodes", "studies the methods", "Specialist în date și modele", "analizează metodele"),
    "Internal reviewer or auditor": ("Auditeur interne", "vérifie et rejoue", "verifies and replays", "Auditor intern", "verifică și reia analizele")}
# Pages each role sees in the sidebar; "home" is always included so everyone can reach the instructions.
ROLE_PAGES = {
    "Production analyst": {"home", "run", "queue", "overview", "quality"},
    "Business reviewer": {"home", "queue", "review", "overview"},
    "Control owner": {"home", "settings", "controls", "quality"},
    "Model or data specialist": {"home", "overview", "quality", "blind"},
    "Internal reviewer or auditor": {"home", "evidence", "quality", "blind", "overview"},
}


def table(df, **kw):
    st.dataframe(df, hide_index=True, width="stretch", **kw)


def role_name(r):
    return T(ROLE_NAMES[r][0], r, ROLE_NAMES[r][3])


def alerts_frame(alerts):
    df = pd.DataFrame([{
        "rank": a["rank"], "severity": ui.sev_label(a["severity"]), "country": a.get("country_name"), "period": a["period"],
        "type": ui.type_label(a["anomaly_id"]), "status": ui.status_label(a["status"]), "value": a.get("value"),
        "explanation": a["explanation"], "score": a["score"], "threshold": str(a["threshold"]), "series": a["series_id"],
        "method": ins.method_label(a["method"], lang=ui.lang()), "impact": a.get("impact"), "alert_id": a["alert_id"]} for a in alerts])
    if df["impact"].isna().all():  # the detection does not provide an impact yet
        df = df.drop(columns=["impact"])
    return df


def sort_alerts(df, key):
    """Sort choice shown only when the alerts carry an impact."""
    if "impact" not in df or not df["impact"].notna().any():
        return df
    choice = st.selectbox(T("Trier par", "Sort by", 'Sortare după'), ["rank", "impact"], key=key,
                          format_func=lambda v: T("Priorité (rang)", "Priority (rank)", 'Prioritate (rang)') if v == "rank" else T("Impact (le plus élevé d'abord)", "Impact (highest first)", 'Impact (cel mai ridicat primul)'))
    if choice == "impact":
        numeric = pd.to_numeric(df["impact"], errors="coerce")
        order = numeric if numeric.notna().any() else df["impact"].astype(str)
        df = df.assign(_order=order).sort_values("_order", ascending=False, na_position="last", kind="stable").drop(columns="_order")
    return df


def column_labels():
    names = {"rank": ("Rang", "Rank", "Rang"), "severity": ("Gravité", "Severity", "Gravitate"), "country": ("Pays", "Country", "Țară"),
             "period": ("Trimestre", "Quarter", "Trimestru"), "type": ("Type d'anomalie", "Anomaly type", "Tip de anomalie"),
             "status": ("Décision", "Status", "Decizie"),
             "value": ("Valeur", "Value", "Valoare"), "explanation": ("Explication", "Explanation", "Explicație"), "score": ("Score", "Score", "Scor"),
             "threshold": ("Seuil", "Threshold", "Prag"), "series": ("Série", "Series", "Serie"), "method": ("Méthode", "Method", "Metodă"),
             "impact": ("Impact", "Impact", "Impact")}
    return {k: st.column_config.Column(T(*v)) for k, v in names.items()}


def styled(df):
    colors = {ui.sev_label(k): v for k, v in ui.SEV.items()}
    stat = {ui.status_label(k): v for k, v in ui.STATUS_COLORS.items()}

    def paint(mapping):
        return lambda v: f"background-color:{mapping[v]}26;color:{ui.RED if mapping[v] == ui.RED else ui.NAVY};font-weight:700" if v in mapping else ""

    out = df.style
    if "severity" in df:
        out = out.map(paint(colors), subset=["severity"])
    if "status" in df:
        out = out.map(paint(stat), subset=["status"])
    return out


def run_data(run):
    path = run["dir"] / "input" / run["source"]["dataset_file"]
    df = pd.read_csv(path, dtype={"period": str})
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df


def expected_band(one):
    """Usual range of each quarter, same rule as the unusual-change check (DT-01): the previous value moved by the
    usual change of the last quarters, plus or minus the alert limit. Display only; alerts come from the pipeline."""
    u = yaml.safe_load(pl.PROFILE_PATH.read_text(encoding="utf-8"))["thresholds"]["unusual_change"]
    det = pl.det
    vals = {p: v for p, v in zip(one.period, one.value) if pd.notna(v)}
    quarters = sorted(vals, key=det.q_index)
    change = {cur: math.log(vals[cur] / vals[prev]) for prev, cur in zip(quarters, quarters[1:])
              if det.q_index(cur) - det.q_index(prev) == 1 and vals[cur] > 0 and vals[prev] > 0}
    keys = sorted(change, key=det.q_index)
    xs, lo, hi = [], [], []
    for i, q in enumerate(keys):
        hist = [change[k] for k in keys[max(0, i - u["window"]):i]]
        if len(hist) < u["min_history"]:
            continue
        med, sd = det.robust(hist)
        if not sd:
            continue
        before = vals[det.q_name(det.q_index(q) - 1)]
        xs.append(q)
        lo.append(before * math.exp(med - u["threshold"] * sd))
        hi.append(before * math.exp(med + u["threshold"] * sd))
    return xs, lo, hi


def peer_chart(run, alert):
    """The same measure for every country, as an index (100 = eight quarters before the flagged quarter)."""
    df = run_data(run)
    df = df[df.measure == alert["measure"]]
    flagged = alert.get("periods") or [alert["period"]]
    first, last = pl.det.q_index(flagged[0]), pl.det.q_index(flagged[-1])
    start, end = pl.det.q_name(first - 8), pl.det.q_name(last + 4)
    fig = go.Figure()
    for sid, g in df.groupby("series_id"):
        g = g.drop_duplicates("period").sort_values("period")
        g = g[(g.period >= start) & (g.period <= end)].dropna(subset=["value"])
        if g.empty or not g.value.iloc[0]:
            continue
        mine = sid == alert["series_id"]
        fig.add_trace(go.Scatter(x=g.period, y=g.value / g.value.iloc[0] * 100, mode="lines+markers" if mine else "lines",
                                 name=str(g.country_name.iloc[0]), line={"color": ui.ROSE if mine else "#CFCFCF", "width": 4 if mine else 1.5},
                                 opacity=1 if mine else .8))
    fig.update_xaxes(type="category", categoryorder="category ascending")
    fig.update_yaxes(title=T("indice, 100 = début de la période", "index, 100 = start of the period", 'indice, 100 = începutul perioadei'))
    fig.add_vrect(x0=flagged[0], x1=flagged[-1], fillcolor=ui.ROSE, opacity=.12, line_width=0)
    return ui.plot(fig, 390)


def series_chart(run, alert):
    df = run_data(run)
    one = df[df.series_id == alert["series_id"]].drop_duplicates("period").sort_values("period")
    xs, lo, hi = expected_band(one)
    fig = go.Figure()
    if xs:
        fig.add_trace(go.Scatter(x=xs, y=hi, mode="lines", line={"width": 0}, hoverinfo="skip", showlegend=False))
        fig.add_trace(go.Scatter(x=xs, y=lo, mode="lines", line={"width": 0}, fill="tonexty", fillcolor="rgba(126,126,126,.16)",
                                 name=T("Plage attendue", "Expected range", 'Interval așteptat'), hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=one.period, y=one.value, mode="lines+markers", name=T("Valeurs", "Values", 'Valori'),
                               line={"color": ui.INDIGO, "width": 3}, fill="tozeroy", fillcolor="rgba(233,4,30,.06)"))
    flagged = alert.get("periods") or [alert["period"]]
    hit = one[one.period.isin(flagged)]
    fig.add_trace(go.Scatter(x=hit.period, y=hit.value, mode="markers", name=T("Points signalés", "Flagged points", 'Puncte semnalate'),
                             marker={"size": 15, "color": ui.ROSE, "symbol": "diamond", "line": {"width": 2, "color": "white"}}))
    for p in flagged:
        if p not in set(one.period):
            st.caption(T(f"{p} est absent du fichier.", f"{p} is absent from the file.", f"{p} lipsește din fișier."))
    if one.value.notna().any():
        ymin, ymax = one.value.min(), one.value.max()
        pad = (ymax - ymin) * .12 or 1
        fig.update_yaxes(range=[ymin - pad, ymax + pad], title=str(one.unit.iloc[0]))
    fig.update_xaxes(type="category", categoryorder="category ascending", nticks=14)
    return ui.plot(fig, 390)


def go_to(target, new_role=None):
    st.session_state["page"] = target
    if new_role:
        st.session_state["role"] = new_role


# ------------------------------------------------------------ threshold editing (Control owner)
PERIOD_RE = re.compile(r"^\d{4}-Q[1-4]$")


def threshold_log_path() -> Path:
    # derived from pl.PROFILE_PATH (not a fixed constant) so tests that monkeypatch it never touch the real repo
    return pl.PROFILE_PATH.parent.parent / "logs" / "threshold_changes.jsonl"


def threshold_history() -> list[dict]:
    log = threshold_log_path()
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()][::-1]


def bump_profile_version(v) -> str:
    """'1.1' -> '1.2'. Any other shape is left as it is (still saved, just not auto-incremented)."""
    try:
        major, minor = str(v).split(".")
        return f"{major}.{int(minor) + 1}"
    except (ValueError, AttributeError):
        return str(v)


def dump_profile_yaml(profile: dict) -> str:
    """YAML text for config/profile.yaml, with its two header comments put back (yaml.safe_dump drops comments).

    default_flow_style=None keeps leaf mappings/sequences (e.g. {window: 20, threshold: 3.5}) on one line, as in
    the hand-written file, instead of yaml.safe_dump's default of expanding every mapping onto its own block.
    """
    text = yaml.safe_dump(profile, sort_keys=False, allow_unicode=True, default_flow_style=None)
    text = text.replace("detection:\n", "\n# Detection methods (src/aegis/detect_all.py). Every method is ON; set enabled: false only to compare.\ndetection:\n", 1)
    return "# All detection settings. Change a value here, never in the code.\n" + text


def parse_threshold_input(current, raw):
    """Turn a form value back into the type `current` had. Raises ValueError with a plain-language message if it is not valid."""
    if isinstance(current, bool):
        return bool(raw)
    if isinstance(current, list):
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            raise ValueError(T("doit être un tableau JSON, par ex. [0, 400]", "must be a JSON array, e.g. [0, 400]", "trebuie să fie un tablou JSON, de ex. [0, 400]"))
        if not isinstance(value, list) or len(value) != len(current):
            raise ValueError(T(f"doit avoir {len(current)} valeur(s)", f"must have {len(current)} value(s)", f"trebuie să aibă {len(current)} valoare(valori)"))
        return value
    if isinstance(current, int) and not isinstance(current, bool):
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise ValueError(T("doit être un nombre entier", "must be a whole number", "trebuie să fie un număr întreg"))
        if value < 0:
            raise ValueError(T("doit être positif", "must be positive", "trebuie să fie pozitiv"))
        return value
    if isinstance(current, float):
        try:
            value = float(raw)
        except (TypeError, ValueError):
            raise ValueError(T("doit être un nombre", "must be a number", "trebuie să fie un număr"))
        if value < 0:
            raise ValueError(T("doit être positif", "must be positive", "trebuie să fie pozitiv"))
        return value
    text = str(raw).strip()
    if not PERIOD_RE.match(text):
        raise ValueError(T("doit être au format AAAA-Qn, par ex. 2026-Q2", "must be in AAAA-Qn format, e.g. 2026-Q2", "trebuie să fie în formatul AAAA-Qn, de ex. 2026-Q2"))
    return text


def open_review(alert_id):
    """From the work queue: open one alert in the review screen."""
    st.session_state.update(page="review", role="Business reviewer", review_alert=alert_id, only_new=False)


def step_alert(ids, delta):
    """Previous / next alert in the list currently shown in the review screen."""
    current = st.session_state.get("review_alert")
    i = ids.index(current) if current in ids else 0
    st.session_state["review_alert"] = ids[(i + delta) % len(ids)]


# ------------------------------------------------------------------ sidebar
ui.style()
NO_RUN = T("(aucune analyse sélectionnée)", "(no run selected)", '(nicio analiză selectată)')
if "page" not in st.session_state:  # start on a clean, empty screen; old runs stay in the list below, nothing pre-opens
    st.session_state["page"] = "home"
st.session_state["page"] = PAGE_ALIASES.get(st.session_state["page"], st.session_state["page"])
st.sidebar.image(str(ROOT / "assets" / "logo-societe-generale.png"), width=170)
st.sidebar.markdown("## AEGIS")
st.sidebar.radio("Langue / Language / Limbă", ["Français", "English", "Română"], horizontal=True, key="lang")
runs = pl.list_runs()
run = None
with st.sidebar.expander(T("Ma session", "My session", 'Sesiunea mea'), expanded=True):
    role = st.selectbox(T("Votre rôle", "Your role", 'Rolul dvs.'), ROLES, key="role", format_func=role_name)
    st.caption(T(f"Ce rôle {ROLE_NAMES[role][1]}.", f"This role {ROLE_NAMES[role][2]}.", f"Acest rol {ROLE_NAMES[role][4]}."))
    user = st.text_input(T("Votre nom", "Your name", 'Numele dvs.'), key="user",
                         help=T("Les rôles sont déclarés, sans authentification (limite du MVP).", "Roles are declared, not authenticated (MVP limit).", 'Rolurile sunt declarate, fără autentificare (limită a versiunii MVP).'))
    if runs:
        names = [p.name for p in runs]
        options = [NO_RUN] + names
        if st.session_state.get("_show_run") in names:  # a run just finished: show it (set before the widget exists)
            st.session_state["run_name"] = st.session_state.pop("_show_run")
        if st.session_state.get("run_name") not in options:  # new session: nothing pre-selected, never an old run by surprise
            st.session_state["run_name"] = NO_RUN
        chosen = st.selectbox(T("Analyse affichée", "Run shown", 'Analiza afișată'), options, key="run_name")
        if chosen != NO_RUN:
            run = pl.load_run(pl.RUNS / chosen)
            st.caption(T("Fichier : ", "Dataset: ", 'Fișier: ') + str(run["source"].get("dataset_file", "?")))

            def _finish_run():
                # Runs as an on_click callback, i.e. before the widgets are
                # re-instantiated on the next script run, so it is safe to
                # reset the "run_name" selectbox's state here.
                st.session_state["run_name"] = NO_RUN
                st.session_state["page"] = "home"

            st.button(
                T("Terminer : revenir à l'accueil", "Finish: back to home", 'Terminare: înapoi la pagina principală'),
                width="stretch",
                key="finish_run",
                on_click=_finish_run,
            )
for group, members in MENU:
    shown = [p for p in members if p in ROLE_PAGES.get(role, set(PAGES))]
    if not shown:
        continue
    st.sidebar.caption(T(*group).upper())
    for p in shown:
        st.sidebar.button(f":material/{ICONS[p]}: " + T(*PAGE_NAMES[p]), key=f"nav_{p}", on_click=go_to, args=(p,), width="stretch",
                          type="primary" if st.session_state["page"] == p else "secondary")
page = st.session_state["page"]

SUBTITLES = {
    "home": ("Commencez ici : à quoi sert l'application et comment l'utiliser.", "Start here: what the application does and how to use it.",
             "Începeți aici: la ce folosește aplicația și cum se utilizează."),
    "queue": ("Ce qu'il reste à traiter, du plus urgent au moins urgent.", "What is left to handle, most urgent first.",
              "Ce mai rămâne de tratat, de la cel mai urgent la cel mai puțin urgent."),
    "overview": ("La situation de l'analyse choisie, en un coup d'œil.", "The selected run at a glance.", "Situația analizei alese, dintr-o privire."),
    "run": ("Choisissez un fichier : les six étapes s'enchaînent automatiquement.", "Pick a file: the six stages run automatically.",
            "Alegeți un fișier: cele șase etape se derulează automat."),
    "review": ("Lisez l'explication, regardez la courbe, puis décidez.", "Read the explanation, look at the chart, then decide.",
               "Citiți explicația, priviți graficul, apoi decideți."),
    "quality": ("Le fichier d'entrée est-il complet, unique et valide ?", "Is the input file complete, unique and valid?",
                "Fișierul de intrare este complet, unic și valid?"),
    "evidence": ("Prouver ce qui s'est passé : empreintes, rejeu et rapport.", "Prove what happened: fingerprints, replay and report.",
                 "Dovediți ce s-a întâmplat: amprente, reluare și raport."),
    "settings": ("Les seuils qui déclenchent les alertes, leur version et leur écart avec l'analyse affichée.",
                 "The thresholds that raise alerts, their version and how they differ from the displayed run.",
                 "Pragurile care declanșează alertele, versiunea lor și diferența față de analiza afișată."),
    "controls": ("Les règles appliquées, leurs seuils et leurs responsables.", "The rules applied, their thresholds and owners.",
                 "Regulile aplicate, pragurile și responsabilii lor."),
    "blind": ("Mesurer la détection (test à l'aveugle) et le temps de relecture.", "Measure detection (blind test) and review time.",
              "Măsurați detectarea (test orb) și timpul de revizuire.")}
ui.hero(T(*PAGE_NAMES[page]), T(*SUBTITLES[page]))
if msg := st.session_state.pop("run_flash", None):
    st.success(msg)
if run is None and page not in ("home", "run", "controls", "settings"):
    ui.box(T("Aucune analyse pour l'instant", "No run yet", 'Nicio analiză deocamdată'),
           T("Lancez les six étapes sur le fichier de test pour voir l'application en action, ou choisissez votre propre fichier.",
             "Run the six stages on the test file to see the application at work, or pick your own file.", 'Lansați cele șase etape pe fișierul de test pentru a vedea aplicația în acțiune, sau alegeți propriul fișier.'), ui.BLUE)
    c1, c2 = st.columns(2)
    if c1.button(T("Analyser le fichier de test", "Analyse the test file", 'Analizați fișierul de test'), type="primary", width="stretch", key="demo_run"):
        try:
            with st.spinner(T("Analyse en cours…", "Running…", 'Analiză în curs…')):
                out = pl.run_pipeline(ROOT / "data" / "test.csv", started_by=user or "demo")
            # Use the "_show_run" sentinel (not "run_name" directly): the
            # sidebar's run selector widget is already instantiated by now,
            # so its session-state key cannot be reassigned in this script run.
            st.session_state.update(page="queue", _show_run=out.name)
            st.rerun()
        except pl.RunStopped as e:
            st.error(str(e))
        except Exception as e:  # show the failure, never a fake success
            st.error(f"{T('Échec', 'Run failed', 'Eșec')}: {type(e).__name__}: {e}")
    c2.button(T("Téléverser votre fichier", "Upload your file", 'Încărcați fișierul dvs.'), width="stretch", on_click=go_to, args=("run", "Production analyst"))
    st.stop()

# ------------------------------------------------------------------ pages
if page == "home":
    ui.box(T("À quoi sert AEGIS ?", "What is AEGIS for?", 'La ce folosește AEGIS?'),
           T("Il repère les valeurs suspectes dans les données de crédit publiées par la BIS, explique pourquoi, laisse une personne décider, "
             "puis garde la preuve de tout ce qui a été fait.",
             "It spots suspicious values in BIS credit data, explains why, lets a person decide, then keeps proof of everything done.", 'Identifică valorile suspecte din datele de credit publicate de BIS, explică de ce, lasă o persoană să decidă, apoi păstrează dovada a tot ce s-a făcut.'), ui.INDIGO)
    st.subheader(T("Les six étapes", "The six stages", 'Cele șase etape'))
    ui.steps()
    st.subheader(T("Utiliser l'application en trois gestes", "Use the application in three moves", 'Utilizați aplicația în trei pași'))
    c = st.columns(3)
    for col, (title, text, color, target, who, label) in zip(c, [
            (T("1. Analyser", "1. Analyse", '1. Analizare'), T("Lancez l'analyse d'un fichier.", "Run the analysis of a file.", 'Lansați analiza unui fișier.'), ui.INDIGO, "run", "Production analyst", T("Lancer", "Run", 'Lansare')),
            (T("2. Décider", "2. Decide", '2. Decizie'), T("Traitez les alertes une par une.", "Handle alerts one by one.", 'Tratați alertele una câte una.'), ui.ROSE, "review", "Business reviewer", T("Revoir", "Review", 'Revizuire')),
            (T("3. Prouver", "3. Prove", '3. Dovedire'), T("Vérifiez et téléchargez le dossier.", "Check and download the pack.", 'Verificați și descărcați dosarul.'), ui.INDIGO, "evidence", "Internal reviewer or auditor", T("Vérifier", "Verify", 'Verificare'))]):
        ui.box(title, text, color, col)
        col.button(label, on_click=go_to, args=(target, who), width="stretch", key=f"go_{target}")
    st.subheader(T("Où trouver quoi (trois clics au plus)", "Where to find what (three clicks at most)", 'Unde găsiți ce (cel mult trei clicuri)'))
    table(pd.DataFrame([{T("Je cherche", "I am looking for", 'Caut'): T(e[0], e[1], ins.INFO_MAP_RO[e[1]][0]), T("Page", "Page", 'Pagină'): T(*PAGE_NAMES[e[2]]),
                         T("Onglet", "Tab", 'Filă'): T(e[4], e[5], ins.INFO_MAP_RO[e[1]][1]) if e[3] is not None else "-", T("Clics", "Clicks", 'Clicuri'): ins.clicks(e)} for e in ins.INFO_MAP]))
    st.subheader(T("Petit lexique", "Glossary", 'Mic glosar'))
    g1, g2 = st.columns(2)
    for col, term, text, color in [
            (g1, T("Alerte", "Alert", 'Alertă'), T("Un point à examiner. Ce n'est pas une erreur prouvée.", "A point to examine, not a proven error.", 'Un punct de examinat. Nu este o eroare dovedită.'), ui.INDIGO),
            (g2, T("Gravité", "Severity", 'Gravitate'), T("Élevée : à traiter en premier. Moyenne : à vérifier ensuite.", "High: handle first. Medium: check next.", 'Ridicată: de tratat prima. Medie: de verificat apoi.'), ui.ROSE),
            (g1, T("Score et seuil", "Score and threshold", 'Scor și prag'), T("Le score mesure l'écart. Au-delà du seuil, une alerte est créée.", "The score measures the gap. Above the threshold, an alert is raised.", 'Scorul măsoară abaterea. Peste prag, se creează o alertă.'), ui.VIOLET),
            (g2, "SHA-256", T("Empreinte d'un fichier : si le fichier change, l'empreinte change.", "A file fingerprint: if the file changes, so does the fingerprint.", 'Amprenta unui fișier: dacă fișierul se schimbă, amprenta se schimbă și ea.'), ui.INDIGO)]:
        ui.box(term, text, color, col)

elif page == "queue":
    alerts = run["alerts"]
    todo = [a for a in alerts if a["status"] == "New"]
    deferred = [a for a in alerts if a["status"] == "Deferred"]
    k = st.columns(4)
    ui.card(k[0], T("À revoir", "To review", 'De revizuit'), len(todo), T("aucune décision pour l'instant", "no decision yet", 'nicio decizie deocamdată'), ui.INDIGO)
    ui.card(k[1], T("Gravité élevée à revoir", "High severity to review", 'Gravitate ridicată de revizuit'), sum(a["severity"] == "High" for a in todo), T("à traiter en premier", "handle first", 'de tratat primul'), ui.ROSE)
    ui.card(k[2], T("Reportées", "Deferred", 'Amânate'), len(deferred), T("en attente d'une information", "waiting for information", 'în așteptarea unei informații'), ui.BLUE)
    ui.card(k[3], T("Décidées", "Decided", 'Decise'), sum(a["status"] not in ("New", "Deferred") for a in alerts), T(f"sur {len(alerts)} alertes", f"out of {len(alerts)} alerts", f"din {len(alerts)} alerte"), ui.TEAL)
    gaps = run["completeness"].get("evidence_gap_alerts", [])
    if gaps:
        blockers = sum(bool(g.get("acceptance_blocker")) for g in gaps)
        ui.box(T(f"{len(gaps)} alerte(s) de preuves manquantes (AN08)", f"{len(gaps)} missing-evidence alert(s) (AN08)", f"{len(gaps)} alertă(e) cu dovezi lipsă (AN08)"),
               T(f"Le dossier de preuves est incomplet ; {blockers} bloque(nt) l'acceptation.", f"The evidence pack is incomplete; {blockers} block(s) acceptance.",
                 f"Dosarul de probe este incomplet; {blockers} blochează acceptarea."), ui.ROSE)
        with st.expander(T("Voir les alertes de preuves manquantes", "Show the missing-evidence alerts", 'Afișați alertele cu dovezi lipsă')):
            table(pd.DataFrame(ins.gap_rows(gaps)))
        st.button(T("Ouvrir les preuves", "Open the evidence", 'Deschideți probele'), on_click=go_to, args=("evidence", "Internal reviewer or auditor"), key="open_gaps")
    if not alerts:
        ui.box(T("Aucune alerte", "No alert", 'Nicio alertă'), T("Rien à examiner sur cette analyse.", "Nothing to examine on this run.", 'Nimic de examinat la această analiză.'), ui.TEAL)
    else:
        tab_todo, tab_all = st.tabs([T("À traiter", "To handle", 'De tratat'), T("Toutes les alertes", "All alerts", 'Toate alertele')])
        with tab_todo:
            include_deferred = st.checkbox(T("Inclure les alertes reportées", "Include deferred alerts", 'Include alertele amânate'), value=True)
            pending = [a for a in alerts if a["status"] == "New" or (include_deferred and a["status"] == "Deferred")]
            if not pending:
                ui.box(T("Tout est traité", "All done", 'Totul este tratat'), T("Chaque alerte a reçu une décision.", "Every alert has a decision.", 'Fiecare alertă a primit o decizie.'), ui.TEAL)
                st.button(T("Voir les preuves", "See the evidence", 'Vedeți probele'), on_click=go_to, args=("evidence", "Internal reviewer or auditor"))
            else:
                df = alerts_frame(pending)
                cols = st.columns(4)
                for col, field, label in zip(cols, ["severity", "country", "type", "method"], [T("Gravité", "Severity", 'Gravitate'), T("Pays", "Country", 'Țară'), T("Type", "Type", 'Tip'), T("Méthode", "Method", 'Metodă')]):
                    picked = col.multiselect(label, sorted(df[field].dropna().unique()), key=f"q_{field}_{ui.lang()}", placeholder=T("Tous", "All", 'Toate'))
                    if picked:
                        df = df[df[field].isin(picked)]
                df = sort_alerts(df, "q_sort").reset_index(drop=True)
                if df.empty:
                    ui.box(T("Aucune alerte ne correspond aux filtres", "No alert matches the filters", 'Nicio alertă nu corespunde filtrelor'), "", ui.SLATE)
                else:
                    st.caption(T(f"{len(df)} alerte(s) à traiter. Cliquez sur une ligne pour l'ouvrir.", f"{len(df)} alert(s) to handle. Click a row to open it.",
                                 f"{len(df)} alertă(e) de tratat. Faceți clic pe o linie pentru a o deschide."))
                    shown = df[[c for c in ["rank", "severity", "country", "period", "type", "method", "impact", "status", "explanation"] if c in df]]
                    event = st.dataframe(styled(shown), hide_index=True, width="stretch", height=420, column_config=column_labels(),
                                         on_select="rerun", selection_mode="single-row", key="queue_table")
                    chosen_rows = event.selection.rows
                    b1, b2 = st.columns(2)
                    b1.button(T("Traiter la plus urgente", "Handle the most urgent", 'Tratați cea mai urgentă'), type="primary", width="stretch",
                              on_click=open_review, args=(df.alert_id.iloc[0],))
                    b2.button(T("Ouvrir la ligne choisie", "Open the selected row", 'Deschideți linia selectată'), width="stretch", disabled=not chosen_rows,
                              on_click=open_review, args=(df.alert_id.iloc[chosen_rows[0]] if chosen_rows else df.alert_id.iloc[0],))
        with tab_all:
            df = alerts_frame(alerts)
            cols = st.columns(5)
            for col, field, label in zip(cols, ["country", "severity", "type", "method", "status"],
                                         [T("Pays", "Country", 'Țară'), T("Gravité", "Severity", 'Gravitate'), T("Type", "Type", 'Tip'), T("Méthode", "Method", 'Metodă'), T("Décision", "Status", 'Decizie')]):
                picked = col.multiselect(label, sorted(df[field].dropna().unique()), key=f"f_{field}_{ui.lang()}", placeholder=T("Tous", "All", 'Toate'))
                if picked:
                    df = df[df[field].isin(picked)]
            periods = sorted({a["period"] for a in alerts})
            if len(periods) > 1:
                lo, hi = st.select_slider(T("Période", "Period", 'Perioadă'), options=periods, value=(periods[0], periods[-1]))
                df = df[(df.period >= lo) & (df.period <= hi)]
            df = sort_alerts(df, "all_sort")
            st.caption(T(f"{len(df)} alerte(s), classées par gravité puis par écart au seuil", f"{len(df)} alert(s), ranked by severity then score",
                         f"{len(df)} alertă(e), clasate după gravitate apoi după abaterea de la prag"))
            table(styled(df.drop(columns=["alert_id"])), height=560, column_config=column_labels())
            st.download_button(T("Télécharger la liste (CSV)", "Download the list (CSV)", 'Descărcați lista (CSV)'), df.to_csv(index=False), "alerts.csv", "text/csv")

elif page == "overview":
    alerts, comp = run["alerts"], run["completeness"]
    reviewed = sum(a["status"] != "New" for a in alerts)
    k = st.columns(4)
    ui.card(k[0], T("Alertes à traiter", "Alerts to review", 'Alerte de tratat'), len(alerts) - reviewed, T("en attente d'une décision", "waiting for a decision", 'în așteptarea unei decizii'), ui.INDIGO)
    ui.card(k[1], T("Gravité élevée", "High severity", 'Gravitate ridicată'), sum(a["severity"] == "High" for a in alerts), T("à traiter en premier", "handle first", 'de tratat primul'), ui.ROSE)
    ui.card(k[2], T("Contrôles en échec", "Checks not passed", 'Controale eșuate'), sum(c["status"] != "pass" for c in run["checks"]), T("voir Qualité des données", "see Data quality", 'vedeți Calitatea datelor'), ui.VIOLET)
    ui.card(k[3], T("Preuves complètes", "Evidence completeness", 'Completitudinea probelor'), f"{comp.get('percent', 0)} %", T("minimum exigé : 95 %", "minimum required: 95 %", 'minimum necesar: 95 %'), ui.TEAL)
    st.progress(reviewed / len(alerts) if alerts else 1.0, text=T(f"Revue : {reviewed} alerte(s) décidée(s) sur {len(alerts)}", f"Review: {reviewed} of {len(alerts)} alerts decided",
                                                                  f"Revizuire: {reviewed} alertă(e) decisă(e) din {len(alerts)}"))
    if alerts:
        df = alerts_frame(alerts)
        sev_map = {ui.sev_label(k_): v for k_, v in ui.SEV.items()}
        t_sev, t_geo, t_time, t_top = st.tabs([T("Gravité et types", "Severity and types", 'Gravitate și tipuri'), T("Pays", "Countries", 'Țări'),
                                               T("Dans le temps", "Over time", 'În timp'), T("Plus urgentes", "Most urgent", 'Cele mai urgente')])
        with t_sev:
            a, b = st.columns([1, 2])
            a.subheader(T("Répartition par gravité", "By severity", 'Repartiție după gravitate'))
            counts = df.severity.value_counts().reset_index()
            a.plotly_chart(ui.plot(px.pie(counts, names="severity", values="count", hole=.62, color="severity", color_discrete_map=sev_map), 330), width="stretch")
            b.subheader(T("Quels types d'anomalies ?", "Which anomaly types?", 'Ce tipuri de anomalii?'))
            by_type = df.groupby(["type", "severity"]).size().reset_index(name="n")
            b.plotly_chart(ui.plot(px.bar(by_type, x="n", y="type", color="severity", orientation="h", color_discrete_map=sev_map,
                                          labels={"n": T("alertes", "alerts", 'alerte'), "type": ""}), 330), width="stretch")
        with t_geo:
            st.subheader(T("Où se concentrent les alertes ? (pays et type)", "Where are the alerts? (country and type)", 'Unde se concentrează alertele? (țară și tip)'))
            pivot = pd.crosstab(df.country, df.type)
            st.plotly_chart(ui.plot(px.imshow(pivot, text_auto=True, aspect="auto", color_continuous_scale=["#FFFFFF", "#F6B3BA", "#E9041E"],
                                              labels={"x": "", "y": "", "color": T("alertes", "alerts", 'alerte')}), 330), width="stretch")
        with t_time:
            st.subheader(T("Quand ont-elles eu lieu ?", "When did they happen?", 'Când au avut loc?'))
            when = df.groupby(["period", "severity"]).size().reset_index(name="n")
            fig = px.bar(when, x="period", y="n", color="severity", color_discrete_map=sev_map, labels={"n": T("alertes", "alerts", 'alerte'), "period": ""})
            fig.update_xaxes(categoryorder="category ascending")
            st.plotly_chart(ui.plot(fig, 280), width="stretch")
        with t_top:
            st.subheader(T("Les 10 alertes les plus urgentes", "Ten most urgent alerts", 'Cele mai urgente 10 alerte'))
            top = df[["rank", "severity", "country", "period", "type", "status", "explanation"]].head(10)
            table(styled(top), column_config=column_labels())
            st.button(T("Commencer la revue", "Start the review", 'Începeți revizuirea'), type="primary", on_click=go_to, args=("review", "Business reviewer"))
    else:
        ui.box(T("Aucune alerte", "No alert", 'Nicio alertă'), T("Rien à examiner sur cette analyse.", "Nothing to examine on this run.", 'Nimic de examinat la această analiză.'), ui.TEAL)

elif page == "run":
    steps_slot = st.empty()
    with steps_slot.container():
        ui.steps()
    if run is not None:
        ui.box(T("Une analyse existe déjà", "A run already exists", 'Există deja o analiză'),
               T(f"{run['dir'].name} : {len(run['alerts'])} alerte(s). Cette page sert à lancer une NOUVELLE analyse ; pour revoir celle-ci, "
                 "allez dans File de travail (le fichier téléversé ici est réinitialisé à chaque fois, sans que rien ne soit perdu).",
                 f"{run['dir'].name}: {len(run['alerts'])} alert(s). This page starts a NEW run; to see that one again, go to Work queue "
                 "(the file uploaded here resets every time you come back, without losing anything).",
                 f"{run['dir'].name}: {len(run['alerts'])} alertă(e). Această pagină lansează o analiză NOUĂ; pentru a revedea aceasta, "
                 "mergeți la Coadă de lucru (fișierul încărcat aici se resetează de fiecare dată, fără să se piardă nimic)."), ui.INDIGO)
    if role != "Production analyst":
        ui.box(T("Changez de rôle pour lancer une analyse", "Change role to start a run", 'Schimbați rolul pentru a lansa o analiză'),
               T("Seul l'analyste de production peut la lancer.", "Only the Production analyst can start it.", 'Doar analistul de producție o poate lansa.'), ui.VIOLET)
        st.button(T("Devenir analyste de production", "Act as Production analyst", 'Deveniți analist de producție'), on_click=go_to, args=("run", "Production analyst"))
    upload = st.file_uploader(T("Téléverser votre fichier", "Upload your file", 'Încărcați fișierul dvs.'), type="csv",
                              help=T("Mêmes colonnes que reference.csv", "Same columns as reference.csv", 'Aceleași coloane ca reference.csv'))
    st.caption(T("Format CSV, avec les mêmes colonnes que reference.csv.", "CSV format, with the same columns as reference.csv.", 'Format CSV, cu aceleași coloane ca reference.csv.'))
    c1, c2 = st.columns(2)
    url = c1.text_input(T("Adresse de la source", "Source URL", 'Adresa sursei'), "https://data.bis.org/bulkdownload")
    day = c2.date_input(T("Date de téléchargement", "Download date", 'Data descărcării'), value=None)
    meta = {"source_url": url, "download_date": str(day) if day else "",
            "source_file_name": upload.name if upload else "", "dataset_role": "uploaded"}
    if st.button(T("Lancer les six étapes", "Run all stages", 'Lansați cele șase etape'), type="primary", key="start",
                 disabled=role != "Production analyst" or upload is None):
        try:
            states = {}

            def show_progress(stage, state):
                """Redraw the six cards as the pipeline moves; a short pause lets each finished stage be seen."""
                states[stage] = state
                with steps_slot.container():
                    ui.steps(states)
                if state == "done":
                    time.sleep(0.4)

            show_progress(0, "start")  # every card dimmed until its turn
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / Path(upload.name).name
                path.write_bytes(upload.getvalue())
                meta["source_sha256"] = ev.sha256_file(path)
                out = pl.run_pipeline(path, profile_path=pl.pick_profile(path), started_by=user or role, source=meta, progress=show_progress)
            r = pl.load_run(out)
            time.sleep(1.0)  # let the six finished cards be seen, then open the new run
            st.session_state.update(page="queue", _show_run=out.name, run_flash=T(
                f"Nouvelle analyse {out.name} : {len(r['alerts'])} alertes, preuves complètes à {r['completeness']['percent']} %.",
                f"New run {out.name}: {len(r['alerts'])} alerts, evidence {r['completeness']['percent']} % complete.",
                f"Analiză nouă {out.name}: {len(r['alerts'])} alerte, probe complete în proporție de {r['completeness']['percent']} %."))
            st.rerun()
        except pl.RunStopped as e:
            st.error(str(e))
        except Exception as e:  # show the failure, never a fake success
            st.error(f"{T('Échec', 'Run failed', 'Eșec')}: {type(e).__name__}: {e}")

elif page == "review":
    alerts = run["alerts"]
    if not alerts:
        ui.box(T("Rien à revoir", "Nothing to review", 'Nimic de revizuit'), "", ui.TEAL)
        st.stop()
    done = sum(a["status"] != "New" for a in alerts)
    st.progress(done / len(alerts), text=T(f"{done} décision(s) sur {len(alerts)}", f"{done} of {len(alerts)} decided", f"{done} decizie(i) din {len(alerts)}"))
    if msg := st.session_state.pop("flash", None):
        st.success(msg)
    only_new = st.checkbox(T("Afficher seulement les alertes à revoir", "Show only alerts still to review", 'Afișează doar alertele de revizuit'), value=False, key="only_new")
    shown = [a for a in alerts if not only_new or a["status"] == "New"] or alerts
    ids = [a["alert_id"] for a in shown]
    by_id = {a["alert_id"]: a for a in shown}
    if "_next_alert" in st.session_state:
        st.session_state["review_alert"] = st.session_state.pop("_next_alert")
    if st.session_state.get("review_alert") not in by_id:
        st.session_state["review_alert"] = ids[0]
    n1, n2, n3 = st.columns([1, 1, 4])
    n1.button(T("← Précédente", "← Previous", '← Anterioară'), on_click=step_alert, args=(ids, -1), disabled=len(ids) < 2, width="stretch")
    n2.button(T("Suivante →", "Next →", 'Următoarea →'), on_click=step_alert, args=(ids, 1), disabled=len(ids) < 2, width="stretch")
    aid = n3.selectbox(T("Choisir une alerte", "Pick an alert", 'Alegeți o alertă'), ids, key="review_alert", label_visibility="collapsed",
                       format_func=lambda i: f"#{by_id[i]['rank']} · {ui.sev_label(by_id[i]['severity'])} · "
                       f"{by_id[i]['country_name']} {by_id[i]['period']} · {ui.type_label(by_id[i]['anomaly_id'])} · {ui.status_label(by_id[i]['status'])}")
    a = by_id[aid]
    st.caption(T(f"Alerte {ids.index(aid) + 1} sur {len(ids)}", f"Alert {ids.index(aid) + 1} of {len(ids)}", f"Alertă {ids.index(aid) + 1} din {len(ids)}"))
    timer = st.session_state.setdefault("timer", {})
    timer.setdefault(aid, time.time())
    st.markdown(ui.badge(T("Gravité ", "Severity ", 'Gravitate ') + ui.sev_label(a["severity"]), ui.SEV[a["severity"]])
                + ui.badge(ui.status_label(a["status"]), ui.STATUS_COLORS[a["status"]])
                + ui.badge(ui.type_label(a["anomaly_id"]), ui.NAVY)
                + ui.badge(f"Score {a['score']} / {T('seuil', 'threshold', 'prag')} {a['threshold']}", ui.SLATE), unsafe_allow_html=True)
    meaning, check = ui.guidance(a["anomaly_id"])
    periods = a.get("periods") or [a["period"]]
    when = periods[0] if len(periods) == 1 else f"{periods[0]} → {periods[-1]}"
    ui.box(T("Ce qui se passe", "What happened", 'Ce s-a întâmplat'), f"{a.get('country_name') or a['series_id']} · {when} : {meaning}", ui.INDIGO)
    left, right = st.columns([3, 2])
    with left:
        if st.checkbox(T("Comparer aux autres pays", "Compare with other countries", 'Comparați cu alte țări'), key=f"peers_{aid}", value=a["anomaly_id"] == "AN06"):
            st.plotly_chart(peer_chart(run, a), width="stretch")
        else:
            st.plotly_chart(series_chart(run, a), width="stretch")
            st.caption(T("Zone verte : plage habituelle du trimestre, selon la même règle que le contrôle des variations inhabituelles.",
                         "Green area: usual range for the quarter, using the same rule as the unusual-change check.", 'Zonă verde: intervalul obișnuit al trimestrului, conform aceleiași reguli ca verificarea variațiilor neobișnuite.'))
        with st.expander(T("Pourquoi c'est signalé : explication technique (en anglais)", "Why it is flagged: technical explanation", 'De ce este semnalat: explicație tehnică (în engleză)')):
            st.write(a["explanation"])
        with st.expander(T("Valeurs et détails du calcul", "Observations and calculation details", 'Valori și detalii de calcul')):
            st.dataframe(pd.DataFrame([[str(x) for x in o] for o in a["observations"]], columns=[T("trimestre ou pays", "quarter or country", 'trimestru sau țară'), T("valeur", "value", 'valoare')]),
                         hide_index=True, width="stretch")
            ui.kv_table({"reason_code": a["reason_code"], "method": ins.method_label(a["method"], lang=ui.lang()), "control": a.get("control"),
                        "explanation_status": a["explanation_status"], "catalogue_version": a["catalogue_version"]}, labels={
                "reason_code": T("Code d'anomalie", "Anomaly code", 'Cod anomalie'), "method": T("Méthode", "Method", 'Metodă'), "control": T("Contrôle", "Control", 'Control'),
                "explanation_status": T("État de l'explication", "Explanation status", 'Starea explicației'), "catalogue_version": T("Version du catalogue", "Catalogue version", 'Versiunea catalogului')})
            st.caption(T("Détails du calcul (champs techniques)", "Calculation details (technical fields)", 'Detalii de calcul (câmpuri tehnice)'))
            ui.kv_table(a["factors"])
        history = [r for r in run["reviews"] if r["alert_id"] == aid]
        if history:
            with st.expander(T(f"Historique des décisions ({len(history)}) : rien n'est effacé", f"Decision history ({len(history)}): nothing is erased",
                               f"Istoricul deciziilor ({len(history)}): nimic nu este șters")):
                table(pd.DataFrame(history))
    with right:
        ui.box(T("À vérifier avant de décider", "Check before deciding", 'De verificat înainte de a decide'), check, ui.TEAL)
        st.caption(T("Une alerte est un point à examiner, pas une erreur prouvée.", "An alert is a point to examine, not a proven error.", 'O alertă este un punct de examinat, nu o eroare dovedită.'))
        st.subheader(T("Votre décision", "Your decision", 'Decizia dvs.'))
        if role != "Business reviewer":
            ui.box(T("Changez de rôle pour décider", "Change role to decide", 'Schimbați rolul pentru a decide'), T("Seul le relecteur métier enregistre une décision.", "Only the Business reviewer records a decision.", 'Doar relectorul de business înregistrează o decizie.'), ui.VIOLET)
            st.button(T("Devenir relecteur métier", "Act as Business reviewer", 'Deveniți relector de business'), on_click=go_to, args=("review", "Business reviewer"))
        elif not user.strip():
            ui.box(T("Saisissez votre nom à gauche", "Enter your name on the left", 'Introduceți-vă numele în stânga'), T("Chaque décision est signée.", "Every decision is signed.", 'Fiecare decizie este semnată.'), ui.VIOLET)
        else:
            status = st.selectbox(T("Décision", "Status", 'Decizie'), list(pl.STATUS_FIELDS), key=f"status_{aid}", format_func=ui.status_label)
            with st.form(f"review_{aid}_{status}"):
                reason = st.text_area(T("Raison (obligatoire)", "Reason (required)", 'Motiv (obligatoriu)'), key="reason")
                extra = {}
                if status == "Confirmed anomaly":
                    extra["action"] = st.text_input(T("Action proposée (obligatoire)", "Proposed action (required)", 'Acțiune propusă (obligatoriu)'), key="action")
                elif status == "False positive":
                    labels = {"real economic movement": "mouvement économique réel", "threshold too low": "seuil trop bas",
                              "method not suited": "méthode inadaptée", "data is correct": "donnée correcte"}
                    labels_ro = {"real economic movement": "mișcare economică reală", "threshold too low": "prag prea scăzut",
                                 "method not suited": "metodă neadecvată", "data is correct": "date corecte"}
                    extra["feedback_label"] = st.selectbox(T("Motif (obligatoire)", "Feedback label (required)", 'Motiv (obligatoriu)'), list(labels),
                                                           format_func=lambda v: T(labels[v], v, labels_ro[v]))
                elif status == "Deferred":
                    extra["info_needed"] = st.text_input(T("Information attendue (obligatoire)", "Information needed (required)", 'Informație așteptată (obligatoriu)'))
                    extra["follow_up_owner"] = st.text_input(T("Responsable du suivi (obligatoire)", "Follow-up owner (required)", 'Responsabil de urmărire (obligatoriu)'))
                    extra["target_review_date"] = st.date_input(T("Date de reprise (obligatoire)", "Target review date (required)", 'Data de reluare (obligatoriu)'), value=None)
                submitted = st.form_submit_button(T("Vérifier la décision", "Review the decision", 'Verificați decizia'), type="primary")
            if submitted:
                try:
                    pl.check_review_fields(status, user, reason, **extra)
                    st.session_state["pending"] = {"aid": aid, "status": status, "reason": reason, "extra": extra,
                                                   "seconds": round(time.time() - timer[aid], 1)}
                except ValueError as e:
                    st.session_state.pop("pending", None)
                    st.error(str(e))
            pending = st.session_state.get("pending")
            if pending and pending["aid"] != aid:  # the reviewer moved to another alert: drop the unconfirmed decision
                st.session_state.pop("pending")
                pending = None
            if pending:
                shown_extra = " · ".join(f"{k}: {v}" for k, v in pending["extra"].items() if v)
                ui.box(T("Confirmez-vous cette décision ?", "Do you confirm this decision?", 'Confirmați această decizie?'),
                       f"#{a['rank']} · {a.get('country_name') or a['series_id']} · {when} → {ui.status_label(pending['status'])}. "
                       f"{T('Raison', 'Reason', 'Motiv')} : {pending['reason']}" + (f" ({shown_extra})" if shown_extra else ""), ui.ROSE)
                st.caption(T("Elle sera signée à votre nom et ajoutée à l'historique. Rien n'est effacé : une décision ultérieure s'ajoutera à celle-ci.",
                             "It will be signed with your name and added to the history. Nothing is erased: a later decision is added to this one.", 'Va fi semnată cu numele dumneavoastră și adăugată la istoric. Nimic nu este șters: o decizie ulterioară se adaugă la aceasta.'))
                ok, back = st.columns(2)
                if back.button(T("Modifier", "Edit", 'Modificați'), width="stretch", key="decision_edit"):
                    st.session_state.pop("pending")
                    st.rerun()
                if ok.button(T("Confirmer et enregistrer", "Confirm and record", 'Confirmați și înregistrați'), type="primary", width="stretch", key="decision_confirm"):
                    try:
                        st.session_state["_next_alert"] = ids[(ids.index(aid) + 1) % len(ids)]
                        pl.add_review(run["dir"], aid, pending["status"], user, pending["reason"], reviewer_role=role,
                                      review_seconds=pending["seconds"], **pending["extra"])
                        timer.pop(aid, None)
                        st.session_state.pop("pending")
                        st.session_state["flash"] = T("Décision enregistrée : alerte suivante affichée.", "Decision recorded: next alert shown.", 'Decizie înregistrată: următoarea alertă este afișată.')
                        st.rerun()
                    except ValueError as e:
                        st.session_state.pop("_next_alert", None)
                        st.error(str(e))

elif page == "quality":
    k = st.columns(3)
    for col, key, label, color in zip(k, ["pass", "warning", "fail"], [T("Contrôles réussis", "Passed", 'Reușite'), T("Avertissements", "Warnings", 'Avertismente'), T("Échecs", "Failed", 'Eșecuri')], [ui.TEAL, ui.VIOLET, ui.ROSE]):
        ui.card(col, label, sum(c["status"] == key for c in run["checks"]), T("contrôles", "checks", 'controale'), color)
    st.subheader(T("Résultat de chaque contrôle", "Result of each control", 'Rezultatul fiecărui control'))
    checks = pd.DataFrame(run["checks"])
    colors = {"pass": ui.TEAL, "warning": ui.VIOLET, "fail": ui.ROSE}
    table(checks.style.map(lambda v: f"background-color:{colors.get(v, '#fff')}22;color:{colors.get(v, ui.NAVY)};font-weight:700" if v in colors else "",
                           subset=["status"]))
    if run["bridge"]:
        st.subheader(T("Aucune ligne perdue : où est passée chaque ligne ?", "Every input row is accounted for", 'Nicio linie pierdută: fiecare linie primită este contabilizată'))
        b = run["bridge"]
        k = st.columns(5)
        for col, (label, key) in zip(k, [(T("Lignes reçues", "Rows received", 'Linii primite'), "rows_received"), (T("Doublons", "Duplicates", 'Duplicate'), "duplicates_excluded"),
                                          (T("Valeurs vides", "Empty values", 'Valori goale'), "empty_values_excluded"), (T("Hors limites", "Out of limits", 'În afara limitelor'), "out_of_limits_excluded"),
                                          (T("Lignes analysées", "Rows passed", 'Linii analizate'), "rows_passed")]):
            ui.card(col, label, b[key], "", ui.INDIGO)
        (st.success if b["balanced"] else st.error)(T("Le compte est juste.", "Balanced", 'Totalul este corect.') if b["balanced"] else T("Des lignes manquent.", "Not balanced", 'Lipsesc linii.'))
    st.subheader(T("Origine du fichier", "Source record", 'Origine fișier'))
    src = run["source"]
    ui.kv_table({k: v for k, v in src.items() if k != "structure_checks"}, labels={
        "source_url": (T("Adresse de la source", "Source address", 'Adresa sursei')), "download_date": T("Date de téléchargement", "Download date", 'Data descărcării'),
        "source_file_name": T("Nom du fichier source", "Source file name", 'Numele fișierului sursă'), "source_sha256": T("Empreinte SHA-256 (source)", "SHA-256 (source)", 'Amprentă SHA-256 (sursă)'),
        "dataset_file": T("Fichier analysé", "File analysed", 'Fișier analizat'), "dataset_sha256": T("Empreinte SHA-256 (fichier)", "SHA-256 (file)", 'Amprentă SHA-256 (fișier)'),
        "dataset_role": T("Rôle du jeu de données", "Dataset role", 'Rolul setului de date'), "schema_version": T("Version du schéma", "Schema version", 'Versiunea schemei')})
    st.caption(T("Le résultat de chaque contrôle (LD-01 à LD-05) est dans le tableau ci-dessus.",
                 "The result of each control (LD-01 to LD-05) is in the table above.", 'Rezultatul fiecărui control (LD-01 până la LD-05) se află în tabelul de mai sus.'))

elif page == "evidence":
    comp, d = run["completeness"], run["dir"]
    tab_pack, tab_log, tab_history = st.tabs([T("Dossier de preuves", "Evidence pack", 'Dosar de probe'), T("Journal d'exécution", "Execution log", 'Jurnal de execuție'), T("Historique des analyses", "Run history", 'Istoricul analizelor')])
    with tab_pack:
        k = st.columns(4)
        ui.card(k[0], T("Complétude", "Completeness", 'Completitudine'), f"{comp.get('percent', 0)} %", T("minimum 95 %", "minimum 95 %", 'minimum 95 %'), ui.TEAL)
        ui.card(k[1], T("Éléments de preuve", "Items", 'Elemente de probă'), f"{comp.get('numerator', 0)}/{comp.get('denominator', 0)}", T("présents sur attendus", "present of expected", 'prezente din așteptate'), ui.INDIGO)
        ui.card(k[2], T("Exclus", "Excluded", 'Excluse'), comp.get("excluded_count", 0), T("chacun avec une raison", "each with a reason", 'fiecare cu un motiv'), ui.VIOLET)
        ui.card(k[3], T("Version du dossier", "Evidence version", 'Versiunea dosarului'), comp.get("version", "-"), T("une par décision", "one per decision", 'una per decizie'), ui.BLUE)
        if comp.get("acceptance_blocked"):
            st.error(T("Bloqué : données, réglages, versions ou index manquants.", "Blocked: input data, settings, software versions or file index is missing.", 'Blocat: lipsesc date, setări, versiuni ale programelor sau indexul fișierelor.'))
        elif comp.get("status") == "complete":
            st.success(T("Dossier de preuves complet.", "Evidence pack complete.", 'Dosar de probe complet.'))
        else:
            ui.box(T("Dossier incomplet", "Evidence pack incomplete", 'Dosar incomplet'), T("Voir la liste ci-dessous.", "See the list below.", 'Vedeți lista de mai jos.'), ui.ROSE)
        if comp.get("evidence_gap_alerts"):
            st.subheader(T("Alertes de preuves manquantes (AN08)", "Missing-evidence alerts (AN08)", 'Alerte cu dovezi lipsă (AN08)'))
            table(pd.DataFrame(ins.gap_rows(comp["evidence_gap_alerts"])))
        if comp.get("missing"):
            table(pd.DataFrame(comp["missing"]))
        a, b = st.columns(2)
        if a.button(T("Vérifier que rien n'a été modifié", "Verify file integrity", 'Verificați integritatea fișierelor'), key="verify"):
            v = ev.verify(d)
            if v["ok"]:
                a.success(T(f"{v['checked']} fichiers intacts.", f"{v['checked']} files match the manifest.", f"{v['checked']} fișiere intacte."))
            else:
                a.error(T("Des fichiers ont été modifiés.", "The run has been altered.", 'Fișierele au fost modificate.'))
                a.json({"modified": v["modified"], "missing": v["missing"]})
        can_replay = role in ("Production analyst", "Internal reviewer or auditor")
        if b.button(T("Rejouer cette analyse", "Replay this run", 'Reluați această analiză'), disabled=not can_replay, help=T("Analyste ou auditeur", "Production analyst or auditor", 'Analist sau auditor')):
            st.session_state["confirm_replay"] = d.name
        if st.session_state.get("confirm_replay") == d.name:
            ui.box(T("Rejouer cette analyse ?", "Replay this run?", 'Reluați această analiză?'),
                   T("Le rejeu crée une nouvelle analyse avec les mêmes fichiers et réglages, puis compare les alertes. L'analyse d'origine n'est pas modifiée.",
                     "The replay creates a new run with the same files and settings, then compares the alerts. The original run is not modified.", 'Reluarea creează o nouă analiză cu aceleași fișiere și setări, apoi compară alertele. Analiza inițială nu este modificată.'), ui.VIOLET)
            yes, no = st.columns(2)
            if no.button(T("Annuler", "Cancel", 'Anulează'), width="stretch", key="replay_cancel"):
                st.session_state.pop("confirm_replay")
                st.rerun()
            go_replay = yes.button(T("Confirmer le rejeu", "Confirm the replay", 'Confirmați reluarea'), type="primary", width="stretch", key="replay_confirm")
            if go_replay:
                st.session_state.pop("confirm_replay")
        else:
            go_replay = False
        if go_replay:
            cmd = (f'"{sys.executable}" "{ROOT / "run.py"}" --input "{{input}}" --config "{{config}}" '
                   '--controls "{controls}" --seed {seed} --run-id {run_id} --out "{out_dir}"')
            with st.spinner(T("Rejeu en cours…", "Replaying…", 'Reluare în curs…')):
                p = subprocess.run([sys.executable, "-m", "aegis.replay", str(d), "--command", cmd, "--runs-root", str(pl.RUNS)],
                                   cwd=ROOT / "src", capture_output=True, text=True)
            (b.success if p.returncode == 0 else b.error)(T("Mêmes alertes obtenues.", "Same alerts reproduced.", 'Aceleași alerte obținute.') if p.returncode == 0 else T("Résultat différent ou échec.", "Replay differs or failed.", 'Rezultat diferit sau eșec.'))
            b.code((p.stdout + p.stderr)[-3000:])
        manifest = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        st.subheader(T("Liste des fichiers et de leurs empreintes", "File index", 'Lista fișierelor și a amprentelor lor'))
        table(pd.DataFrame(manifest["files"]))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for f in d.rglob("*"):
                if f.is_file():
                    z.write(f, f.relative_to(d.parent))
        c1, c2 = st.columns(2)
        c1.download_button(T("Télécharger le dossier de preuves (ZIP)", "Download evidence pack (ZIP)", 'Descărcați dosarul de probe (ZIP)'), buf.getvalue(), f"{d.name}.zip", "application/zip")
        report = d / "evidence" / f"report_v{comp.get('version')}.html"
        if report.exists():
            c2.download_button(T("Télécharger le rapport", "Download HTML report", 'Descărcați raportul HTML'), report.read_text(encoding="utf-8"), f"{d.name}_report.html", "text/html")
    with tab_log:
        steps = ins.read_steps(d)
        issues = ins.log_issues(steps)
        if not issues:
            ui.box(T("Rien à signaler", "Nothing to report", 'Nimic de semnalat'), T("Les étapes se sont déroulées sans avertissement ni échec.", "Every stage ran without a warning or a failure.", 'Etapele s-au derulat fără avertismente sau eșecuri.'), ui.TEAL)
        else:
            k = st.columns(2)
            ui.card(k[0], T("Échecs", "Failures", 'Eșecuri'), sum(x["kind"] == "failure" for x in issues), T("à examiner", "to examine", 'de examinat'), ui.ROSE)
            ui.card(k[1], T("Avertissements", "Warnings", 'Avertismente'), sum(x["kind"] == "warning" for x in issues), T("à lire", "to read", 'de citit'), ui.VIOLET)
            table(pd.DataFrame(issues).rename(columns={"step": T("étape", "stage", 'etapă'), "kind": T("type", "kind", 'tip'), "message": T("message", "message", 'mesaj'), "at": T("heure", "time", 'oră')}))
        with st.expander(T("Voir toutes les étapes", "Show every stage", 'Afișați toate etapele')):
            table(pd.DataFrame([{"step": x["step"], "status": x["status"], "rows": x.get("row_count"), "started": x.get("started_at"), "ended": x.get("ended_at")} for x in steps]))
    with tab_history:
        hist = ins.history_frame([pl.load_run(p) for p in runs])
        f1, f2, f3 = st.columns(3)
        statuses = f1.multiselect(T("Statut", "Status", 'Stare'), sorted(hist.status.unique()), key="h_status", placeholder=T("Tous", "All", 'Toate'))
        datasets = f2.multiselect(T("Fichier", "File", 'Fișier'), sorted(hist.dataset.unique()), key="h_dataset", placeholder=T("Tous", "All", 'Toate'))
        authors = f3.multiselect(T("Auteur", "Author", 'Autor'), sorted(hist.by.unique()), key="h_by", placeholder=T("Tous", "All", 'Toate'))
        g1, g2, g3 = st.columns(3)
        since = g1.date_input(T("Depuis le", "From", 'Din'), value=None, key="h_since")
        until = g2.date_input(T("Jusqu'au", "Until", 'Până la'), value=None, key="h_until")
        text = g3.text_input(T("Chercher une analyse", "Search a run", 'Căutați o analiză'), key="h_text")
        view = ins.filter_history(hist, statuses=statuses, datasets=datasets, authors=authors, since=since, until=until, text=text)
        st.caption(T(f"{len(view)} analyse(s) sur {len(hist)}", f"{len(view)} run(s) of {len(hist)}", f"{len(view)} analiză(e) din {len(hist)}"))
        if view.empty:
            ui.box(T("Aucune analyse ne correspond aux filtres", "No run matches the filters", 'Nicio analiză nu corespunde filtrelor'), "", ui.SLATE)
        else:
            table(view)
            st.plotly_chart(ui.plot(px.bar(view.sort_values("run"), x="run", y=["alerts", "reviewed"], barmode="group", color_discrete_sequence=[ui.ROSE, ui.BLUE]), 300), width="stretch")

elif page == "settings":
    profile = yaml.safe_load(pl.PROFILE_PATH.read_text(encoding="utf-8"))
    catalogue = yaml.safe_load(pl.CONTROLS_PATH.read_text(encoding="utf-8"))
    bis_profile_path = pl.PROFILE_PATH.with_name("profile_bis.yaml")
    bis_profile = yaml.safe_load(bis_profile_path.read_text(encoding="utf-8"))
    gaps = profile_sync.mismatches(catalogue, bis_profile)
    unusual = profile["thresholds"]["unusual_change"]
    k = st.columns(4)
    ui.card(k[0], T("Version des réglages", "Settings version", 'Versiunea setărilor'), profile.get("profile_version", "-"), str(profile.get("profile_id", "")), ui.INDIGO)
    ui.card(k[1], T("Dernier trimestre attendu", "Last expected quarter", 'Ultimul trimestru așteptat'), profile["expected_last_period"],
            T(f"depuis {profile['expected_first_period']}", f"since {profile['expected_first_period']}", f"din {profile['expected_first_period']}"), ui.BLUE)
    ui.card(k[2], T("Seuil d'alerte principal", "Main alert threshold", 'Pragul principal de alertă'), unusual["threshold"], T("score robuste, contrôle DT-01", "robust score, control DT-01", 'scor robust, control DT-01'), ui.VIOLET)
    ui.card(k[3], T("Catalogue et profil BIS", "Catalogue and BIS profile", 'Catalog și profil BIS'), T("alignés", "in sync", 'aliniate') if not gaps else T(f"{len(gaps)} écart(s)", f"{len(gaps)} gap(s)", f"{len(gaps)} abatere(i)"),
            T("même valeurs dans les deux fichiers", "same values in both files", 'aceleași valori în ambele fișiere'), ui.TEAL if not gaps else ui.ROSE)
    for g in gaps:
        st.warning(g)
    st.subheader(T("Seuils et paramètres en vigueur", "Thresholds and parameters in force", 'Praguri și parametri în vigoare'))
    table(pd.DataFrame(ins.settings_rows(profile, lang=ui.lang())).drop(columns=["path"]),
          column_config={"setting": st.column_config.Column(T("Paramètre", "Setting", 'Parametru')), "value": st.column_config.Column(T("Valeur", "Value", 'Valoare')),
                         "control": st.column_config.Column(T("Contrôle", "Control", 'Control'))})

    st.subheader(T("Modifier les seuils", "Change the thresholds", "Modificați pragurile"))
    if role != "Control owner":
        ui.box(T("Changez de rôle pour modifier les seuils", "Change role to edit the thresholds", "Schimbați rolul pentru a modifica pragurile"),
               T("Seul le responsable des contrôles modifie les réglages.", "Only the Control owner edits the settings.", "Doar responsabilul de controale modifică setările."), ui.VIOLET)
        st.button(T("Devenir responsable des contrôles", "Act as Control owner", "Deveniți responsabil de controale"), on_click=go_to, args=("settings", "Control owner"))
    elif not user.strip():
        ui.box(T("Saisissez votre nom à gauche", "Enter your name on the left", 'Introduceți-vă numele în stânga'),
               T("Chaque modification est signée.", "Every change is signed.", "Fiecare modificare este semnată."), ui.VIOLET)
    else:
        flat = ins.flatten(profile)
        with st.form("edit_thresholds"):
            raw_inputs = {}
            for path, info in ins.SETTING_INFO.items():
                current = flat.get(path)
                if path not in flat:
                    continue
                label = f"{T(info[0], info[1], info[2])} ({info[3]})"
                if isinstance(current, bool):
                    raw_inputs[path] = st.checkbox(label, value=current, key=f"th_{path}")
                elif isinstance(current, list):
                    raw_inputs[path] = st.text_input(label, value=json.dumps(current), key=f"th_{path}",
                                                      help=T("Tableau JSON, par ex. [0, 400] ou [0, null]", "JSON array, e.g. [0, 400] or [0, null]",
                                                             "Tablou JSON, de ex. [0, 400] sau [0, null]"))
                elif isinstance(current, (int, float)):
                    raw_inputs[path] = st.number_input(label, value=current, key=f"th_{path}")
                else:
                    raw_inputs[path] = st.text_input(label, value=str(current), key=f"th_{path}")
            reason = st.text_area(T("Raison de la modification (obligatoire)", "Reason for the change (required)", "Motivul modificării (obligatoriu)"), key="threshold_reason")
            submitted = st.form_submit_button(T("Enregistrer les réglages", "Save the settings", "Salvați setările"), type="primary")
        if submitted:
            if not reason.strip():
                st.error(T("La raison est obligatoire.", "The reason is required.", "Motivul este obligatoriu."))
            else:
                errors, changes, new_profile = {}, [], json.loads(json.dumps(profile))  # plain deep copy
                for path, raw in raw_inputs.items():
                    try:
                        value = parse_threshold_input(flat[path], raw)
                    except ValueError as e:
                        errors[path] = str(e)
                        continue
                    if value != flat[path]:
                        changes.append({"path": path, "label": T(*ins.SETTING_INFO[path][:3]), "old": flat[path], "new": value})
                        ins.set_path(new_profile, path, value)
                if errors:
                    for path, msg in errors.items():
                        st.error(f"{T(*ins.SETTING_INFO[path][:3])} : {msg}")
                elif not changes:
                    st.info(T("Aucun changement à enregistrer.", "No change to save.", "Nicio modificare de salvat."))
                else:
                    old_version = profile.get("profile_version", "-")
                    new_profile["profile_version"] = bump_profile_version(old_version)
                    pl.PROFILE_PATH.write_text(dump_profile_yaml(new_profile), encoding="utf-8")
                    log = threshold_log_path()
                    log.parent.mkdir(parents=True, exist_ok=True)
                    with log.open("a", encoding="utf-8") as f:
                        f.write(json.dumps({"timestamp": ev.now_iso(), "by": user.strip(), "reason": reason.strip(),
                                            "profile_version_from": old_version, "profile_version_to": new_profile["profile_version"],
                                            "changes": [{"path": c["path"], "old": c["old"], "new": c["new"]} for c in changes]}, ensure_ascii=False) + "\n")
                    st.session_state["run_flash"] = T(
                        f"Réglages enregistrés (version {new_profile['profile_version']}) : {len(changes)} paramètre(s) modifié(s).",
                        f"Settings saved (version {new_profile['profile_version']}): {len(changes)} parameter(s) changed.",
                        f"Setări salvate (versiunea {new_profile['profile_version']}): {len(changes)} parametru(e) modificat(e).")
                    st.rerun()
    history = threshold_history()
    if history:
        with st.expander(T(f"Historique des modifications ({len(history)})", f"Change history ({len(history)})", f"Istoricul modificărilor ({len(history)})")):
            rows = [{"when": h["timestamp"], "by": h["by"], "reason": h["reason"], "version": f"{h['profile_version_from']} → {h['profile_version_to']}",
                     "changes": "; ".join(f"{c['path']}: {c['old']} → {c['new']}" for c in h["changes"])} for h in history]
            table(pd.DataFrame(rows))

    st.subheader(T("Comparaison avec l'analyse affichée", "Comparison with the displayed run", 'Comparație cu analiza afișată'))
    used_file = run["dir"] / "config" / "config.yaml" if run else None
    if used_file is None or not used_file.exists():
        st.caption(T("Aucune analyse à comparer.", "No run to compare.", 'Nicio analiză de comparat.'))
    else:
        diff = ins.settings_diff(yaml.safe_load(used_file.read_text(encoding="utf-8")), profile)
        if not diff:
            st.success(T(f"{run['dir'].name} a utilisé exactement les réglages actuels.", f"{run['dir'].name} used exactly the current settings.",
                         f"{run['dir'].name} a folosit exact setările actuale."))
        else:
            ui.box(T("Réglages différents", "Different settings", 'Setări diferite'), T("Cette analyse a utilisé d'autres valeurs que celles en vigueur : ses alertes ne se comparent pas directement.",
                                                                    "This run used other values than the ones in force: its alerts are not directly comparable.", 'Această analiză a folosit alte valori decât cele în vigoare: alertele ei nu se compară direct.'), ui.VIOLET)
            table(pd.DataFrame(diff).rename(columns={"path": T("paramètre", "setting", 'parametru'), "used": T("utilisé", "used", 'utilizat'), "current": T("actuel", "current", 'actual')}))
    ui.box(T("Comment modifier un seuil", "How to change a threshold", 'Cum se modifică un prag'),
           T("Le responsable des contrôles peut modifier les seuils ci-dessus directement dans l'application : la version des réglages augmente automatiquement et chaque "
             "modification est enregistrée avec la date, l'auteur et la raison. Les réglages de détection par apprentissage automatique (bloc detection de config/profile.yaml) "
             "se changent uniquement dans le fichier, jamais dans le code ; pensez alors à aligner le catalogue (python emira_explain_controls/profile_sync.py) et à relancer l'analyse.",
             "The Control owner can change the thresholds above directly in the application: the settings version increases automatically and every change is recorded with its "
             "date, author and reason. The machine-learning detection settings (the detection block of config/profile.yaml) are changed only in the file, never in the code; in "
             "that case remember to align the catalogue (python emira_explain_controls/profile_sync.py) and rerun the analysis.",
             "Responsabilul de controale poate modifica pragurile de mai sus direct în aplicație: versiunea setărilor crește automat, iar fiecare modificare este înregistrată cu "
             "data, autorul și motivul. Setările de detectare prin învățare automată (blocul detection din config/profile.yaml) se modifică doar în fișier, niciodată în cod; în "
             "acest caz, aliniați catalogul (python emira_explain_controls/profile_sync.py) și relansați analiza."), ui.INDIGO)
    with st.expander(T("Voir le fichier de réglages (YAML)", "Show the settings file (YAML)", 'Afișați fișierul de setări (YAML)')):
        st.code(pl.PROFILE_PATH.read_text(encoding="utf-8"), language="yaml")

elif page == "controls":
    cat = yaml.safe_load(pl.CONTROLS_PATH.read_text(encoding="utf-8"))
    st.caption(f"{cat.get('catalogue_id')} version {cat.get('catalogue_version')}, effective {cat.get('effective_date')}")
    df = pd.DataFrame(cat["controls"])
    c1, c2 = st.columns(2)
    stage = c1.multiselect(T("Étape", "Stage", 'Etapă'), sorted(df.stage.unique()))
    search = c2.text_input(T("Rechercher", "Search", 'Căutare'))
    if stage:
        df = df[df.stage.isin(stage)]
    if search:
        df = df[df.apply(lambda r: search.lower() in str(r.to_dict()).lower(), axis=1)]
    table(df[["control_id", "name", "stage", "type", "active", "severity", "owner", "reviewer_role", "validation_status"]])
    if len(df):
        cid = st.selectbox(T("Voir le détail d'un contrôle", "Detail", 'Vedeți detaliul unui control'), list(df.control_id))
        ui.kv_table(next(c for c in cat["controls"] if c["control_id"] == cid))
    st.subheader(T("Réglages de détection (config/profile.yaml)", "Detection settings (config/profile.yaml)", 'Setări de detectare (config/profile.yaml)'))
    detection_profile = yaml.safe_load(pl.PROFILE_PATH.read_text(encoding="utf-8"))
    table(pd.DataFrame(ins.settings_rows(detection_profile, lang=ui.lang())).drop(columns=["path"]),
          column_config={"setting": st.column_config.Column(T("Paramètre", "Setting", 'Parametru')), "value": st.column_config.Column(T("Valeur", "Value", 'Valoare')),
                         "control": st.column_config.Column(T("Contrôle", "Control", 'Control'))})

elif page == "blind":
    tab_blind, tab_time = st.tabs([T("Test à l'aveugle", "Blind test", 'Test orb'), T("Temps de relecture", "Review time", 'Timp de revizuire')])
    with tab_blind:
        ui.box(T("Règle du jeu", "The rule", 'Regula jocului'), T("La liste des erreurs est lue ici, après la détection. Le programme de détection ne la voit jamais.", "The register is read only here, after detection. The detector never sees it.", 'Registrul de erori este citit aici, după detectare. Programul de detectare nu îl vede niciodată.'), ui.VIOLET)
        f = st.file_uploader(T("Liste des erreurs (CSV : error_id, series_id, period, expected_anomaly)", "Error register (CSV)", 'Registru de erori (CSV: error_id, series_id, period, expected_anomaly)'), type="csv")
        if f:
            lines = list(csv.DictReader(io.StringIO(f.getvalue().decode("utf-8-sig"))))
            if not lines or not {"series_id", "period"} <= set(lines[0]):
                st.error(T("Il faut au moins les colonnes series_id et period.", "The register needs at least the columns series_id and period.", 'Sunt necesare cel puțin coloanele series_id și period.'))
            else:
                res = pl.evaluate_register(run["alerts"], lines)
                k = st.columns(5)
                ui.card(k[0], T("Erreurs trouvées", "Errors found", 'Erori găsite'), res["found"], "", ui.TEAL)
                ui.card(k[1], T("Erreurs manquées", "Errors missed", 'Erori ratate'), res["missed"], "", ui.ROSE)
                ui.card(k[2], T("Rappel", "Recall", 'Rapel'), f"{res['recall']:.0%}", T("part des erreurs trouvées", "share of errors found", 'proporția erorilor găsite'), ui.INDIGO)
                ui.card(k[3], T("Précision", "Precision", 'Precizie'), f"{res['precision']:.0%}", T("part des alertes dans la liste", "share of alerts in register", 'proporția alertelor din registru'), ui.VIOLET)
                ui.card(k[4], T("Alertes hors liste", "Alerts outside register", 'Alerte în afara registrului'), res["extra_alerts"], T("à examiner", "to examine", 'de examinat'), ui.BLUE)
                table(pd.DataFrame([{**e, "periods": ", ".join(e["periods"]), "alerts": ", ".join(e["alerts"]),
                                     "result": "found" if e["alerts"] else "missed"} for e in res["errors"]]))
                st.caption(T("Une alerte hors liste n'est pas forcément fausse : certaines sont de vrais mouvements économiques.", "Alerts outside the register are not automatically false positives.", 'O alertă în afara registrului nu este neapărat falsă: unele sunt mișcări economice reale.'))
    with tab_time:
        scope = st.radio(T("Périmètre", "Scope", 'Domeniu'), ["run", "all"], horizontal=True, key="time_scope",
                         format_func=lambda v: T("Cette analyse", "This run", 'Această analiză') if v == "run" else T("Toutes les analyses", "All runs", 'Toate analizele'))
        target = st.number_input(T("Objectif par décision (secondes)", "Target per decision (seconds)", 'Obiectiv per decizie (secunde)'), min_value=5, max_value=3600, value=60, step=5, key="time_target")
        if scope == "run":
            reviews, scoped_alerts = run["reviews"], run["alerts"]
        else:
            loaded = [pl.load_run(p) for p in runs]
            reviews, scoped_alerts = [r for x in loaded for r in x["reviews"]], [a for x in loaded for a in x["alerts"]]
        times = ins.review_times(reviews, scoped_alerts)
        if times.empty:
            ui.box(T("Aucune décision chronométrée", "No timed decision", 'Nicio decizie cronometrată'),
                   T("Le temps est mesuré entre l'ouverture d'une alerte et la décision. Relisez quelques alertes pour alimenter ce test.", "Time is measured from opening an alert to the decision. Review a few alerts to feed this test.", 'Timpul este măsurat între deschiderea unei alerte și decizie. Analizați câteva alerte pentru a alimenta acest test.'), ui.BLUE)
            st.button(T("Commencer la revue", "Start the review", 'Începeți revizuirea'), type="primary", on_click=go_to, args=("review", "Business reviewer"), key="time_start")
        else:
            sm = ins.time_summary(times, target)
            k = st.columns(4)
            ui.card(k[0], T("Décisions chronométrées", "Timed decisions", 'Decizii cronometrate'), sm["count"], "", ui.INDIGO)
            ui.card(k[1], T("Temps médian", "Median time", 'Timp median'), f"{sm['median']:.0f} s", T(f"moyenne {sm['mean']:.0f} s", f"mean {sm['mean']:.0f} s", f"medie {sm['mean']:.0f} s"), ui.TEAL)
            ui.card(k[2], T("9 décisions sur 10 en moins de", "9 in 10 decisions under", '9 decizii din 10 în mai puțin de'), f"{sm['p90']:.0f} s",
                    T(f"le plus long : {sm['max']:.0f} s", f"longest: {sm['max']:.0f} s", f"cel mai lung: {sm['max']:.0f} s"), ui.VIOLET)
            ui.card(k[3], T("Dans l'objectif", "Within target", 'În limita obiectivului'), f"{sm['within_target_pct']:.0f} %", T(f"objectif : {target} s", f"target: {target} s", f"obiectiv: {target} s"), ui.BLUE)
            fig = px.histogram(times, x="seconds", nbins=20, labels={"seconds": T("secondes par décision", "seconds per decision", 'secunde per decizie'), "count": T("décisions", "decisions", 'decizii')}, color_discrete_sequence=[ui.ROSE])
            fig.add_vline(x=target, line_dash="dash", line_color=ui.ROSE)
            st.plotly_chart(ui.plot(fig, 300), width="stretch")
            names = {"status": T("Décision", "Decision", 'Decizie'), "reviewer": T("Relecteur", "Reviewer", 'Relector'), "anomaly_id": T("Type d'anomalie", "Anomaly type", 'Tip de anomalie')}
            c1, c2, c3 = st.columns(3)
            for col, field in zip((c1, c2, c3), ("status", "reviewer", "anomaly_id")):
                grouped = times.groupby(field)["seconds"].agg(["count", "median"]).reset_index()
                if field == "status":
                    grouped[field] = grouped[field].map(ui.status_label)
                elif field == "anomaly_id":
                    grouped[field] = grouped[field].map(ui.type_label)
                col.subheader(names[field])
                col.dataframe(grouped.rename(columns={field: names[field], "count": T("nombre", "count", 'număr'), "median": T("médiane (s)", "median (s)", 'mediană (s)')}).round(0),
                              hide_index=True, width="stretch")
