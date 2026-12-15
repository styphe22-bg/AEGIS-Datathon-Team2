"""AEGIS application:  streamlit run app.py   (owner: Imene)"""
from __future__ import annotations

import csv
import io
import json
import math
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
from aegis import pipeline as pl  # noqa: E402
import ui  # noqa: E402
from ui import T  # noqa: E402

st.set_page_config(page_title="AEGIS", page_icon=":material/shield:", layout="wide")

ROLES = ["Production analyst", "Business reviewer", "Control owner", "Model or data specialist", "Internal reviewer or auditor"]
PAGES = ["home", "queue", "review", "run", "overview", "quality", "evidence", "controls", "blind"]
PAGE_ALIASES = {"alerts": "queue", "history": "evidence"}  # pages merged into others
ICONS = {'home': 'home', 'queue': 'inbox', 'overview': 'dashboard', 'run': 'play_circle', 'review': 'how_to_reg', 'quality': 'verified', 'evidence': 'lock', 'controls': 'menu_book', 'blind': 'target'}
PAGE_NAMES = {
    "home": ("Accueil et mode d'emploi", "Start here"), "queue": ("File de travail", "Work queue"), "overview": ("Tableau de bord", "Dashboard"),
    "run": ("Lancer une analyse", "Run an analysis"),
    "review": ("Revue humaine", "Human review"), "quality": ("Qualité des données", "Data quality"),
    "evidence": ("Preuves et audit", "Evidence and audit"),
    "controls": ("Catalogue des contrôles", "Control catalogue"), "blind": ("Évaluation (test à l'aveugle)", "Evaluation (blind test)")}
MENU = [(("Démarrer", "Start"), ["home"]),
        (("Travailler", "Work"), ["queue", "review", "run"]),
        (("Comprendre", "Understand"), ["overview", "quality"]),
        (("Prouver et contrôler", "Prove and control"), ["evidence", "controls", "blind"])]
assert sorted(p for _, ms in MENU for p in ms) == sorted(PAGES)
ROLE_NAMES = {
    "Production analyst": ("Analyste de production", "lance les analyses", "runs analyses"),
    "Business reviewer": ("Relecteur métier", "décide pour chaque alerte", "decides on each alert"),
    "Control owner": ("Responsable des contrôles", "consulte règles et seuils", "reads rules and thresholds"),
    "Model or data specialist": ("Spécialiste données et modèles", "analyse les méthodes", "studies the methods"),
    "Internal reviewer or auditor": ("Auditeur interne", "vérifie et rejoue", "verifies and replays")}


def table(df, **kw):
    st.dataframe(df, hide_index=True, width="stretch", **kw)


def role_name(r):
    return T(ROLE_NAMES[r][0], r)


def alerts_frame(alerts):
    return pd.DataFrame([{
        "rank": a["rank"], "severity": ui.sev_label(a["severity"]), "country": a.get("country_name"), "period": a["period"],
        "type": ui.type_label(a["anomaly_id"]), "status": ui.status_label(a["status"]), "value": a.get("value"),
        "explanation": a["explanation"], "score": a["score"], "threshold": str(a["threshold"]), "series": a["series_id"],
        "method": a["method"], "alert_id": a["alert_id"]} for a in alerts])


def column_labels():
    names = {"rank": ("Rang", "Rank"), "severity": ("Gravité", "Severity"), "country": ("Pays", "Country"),
             "period": ("Trimestre", "Quarter"), "type": ("Type d'anomalie", "Anomaly type"), "status": ("Décision", "Status"),
             "value": ("Valeur", "Value"), "explanation": ("Explication", "Explanation"), "score": ("Score", "Score"),
             "threshold": ("Seuil", "Threshold"), "series": ("Série", "Series"), "method": ("Méthode", "Method")}
    return {k: st.column_config.Column(T(*v)) for k, v in names.items()}


def styled(df):
    colors = {ui.sev_label(k): v for k, v in ui.SEV.items()}
    stat = {ui.status_label(k): v for k, v in ui.STATUS_COLORS.items()}

    def paint(mapping):
        return lambda v: f"background-color:{mapping[v]};color:white;font-weight:600" if v in mapping else ""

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
                                 name=str(g.country_name.iloc[0]), line={"color": ui.INDIGO if mine else "#b6c0d4", "width": 4 if mine else 1.5},
                                 opacity=1 if mine else .8))
    fig.update_xaxes(type="category", categoryorder="category ascending")
    fig.update_yaxes(title=T("indice, 100 = début de la période", "index, 100 = start of the period"))
    fig.add_vrect(x0=flagged[0], x1=flagged[-1], fillcolor=ui.ROSE, opacity=.12, line_width=0)
    return ui.plot(fig, 390)


def series_chart(run, alert):
    df = run_data(run)
    one = df[df.series_id == alert["series_id"]].drop_duplicates("period").sort_values("period")
    xs, lo, hi = expected_band(one)
    fig = go.Figure()
    if xs:
        fig.add_trace(go.Scatter(x=xs, y=hi, mode="lines", line={"width": 0}, hoverinfo="skip", showlegend=False))
        fig.add_trace(go.Scatter(x=xs, y=lo, mode="lines", line={"width": 0}, fill="tonexty", fillcolor="rgba(13,148,136,.16)",
                                 name=T("Plage attendue", "Expected range"), hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=one.period, y=one.value, mode="lines+markers", name=T("Valeurs", "Values"),
                               line={"color": ui.INDIGO, "width": 3}, fill="tozeroy", fillcolor="rgba(79,70,229,.08)"))
    flagged = alert.get("periods") or [alert["period"]]
    hit = one[one.period.isin(flagged)]
    fig.add_trace(go.Scatter(x=hit.period, y=hit.value, mode="markers", name=T("Points signalés", "Flagged points"),
                             marker={"size": 15, "color": ui.ROSE, "symbol": "diamond", "line": {"width": 2, "color": "white"}}))
    for p in flagged:
        if p not in set(one.period):
            st.caption(T(f"{p} est absent du fichier.", f"{p} is absent from the file."))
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
if "page" not in st.session_state:  # open on the work queue as soon as there is a run
    st.session_state["page"] = "queue" if pl.list_runs() else "home"
st.session_state["page"] = PAGE_ALIASES.get(st.session_state["page"], st.session_state["page"])
st.sidebar.markdown("## AEGIS")
st.sidebar.radio("Langue / Language", ["Français", "English"], horizontal=True, key="lang")
runs = pl.list_runs()
run = None
with st.sidebar.expander(T("Ma session", "My session"), expanded=True):
    role = st.selectbox(T("Votre rôle", "Your role"), ROLES, key="role", format_func=role_name)
    st.caption(T(f"Ce rôle {ROLE_NAMES[role][1]}.", f"This role {ROLE_NAMES[role][2]}."))
    user = st.text_input(T("Votre nom", "Your name"), key="user",
                         help=T("Les rôles sont déclarés, sans authentification (limite du MVP).", "Roles are declared, not authenticated (MVP limit)."))
    if runs:
        names = [p.name for p in runs]
        if st.session_state.get("run_name") not in names:
            st.session_state["run_name"] = names[0]
        chosen = st.selectbox(T("Analyse affichée", "Run shown"), names, key="run_name")
        run = pl.load_run(pl.RUNS / chosen)
        st.caption(T("Fichier : ", "Dataset: ") + str(run["source"].get("dataset_file", "?")))
for group, members in MENU:
    st.sidebar.caption(T(*group).upper())
    for p in members:
        st.sidebar.button(f":material/{ICONS[p]}: " + T(*PAGE_NAMES[p]), key=f"nav_{p}", on_click=go_to, args=(p,), width="stretch",
                          type="primary" if st.session_state["page"] == p else "secondary")
page = st.session_state["page"]

SUBTITLES = {
    "home": ("Commencez ici : à quoi sert l'application et comment l'utiliser.", "Start here: what the application does and how to use it."),
    "queue": ("Ce qu'il reste à traiter, du plus urgent au moins urgent.", "What is left to handle, most urgent first."),
    "overview": ("La situation de l'analyse choisie, en un coup d'œil.", "The selected run at a glance."),
    "run": ("Choisissez un fichier : les six étapes s'enchaînent automatiquement.", "Pick a file: the six stages run automatically."),
    "review": ("Lisez l'explication, regardez la courbe, puis décidez.", "Read the explanation, look at the chart, then decide."),
    "quality": ("Le fichier d'entrée est-il complet, unique et valide ?", "Is the input file complete, unique and valid?"),
    "evidence": ("Prouver ce qui s'est passé : empreintes, rejeu et rapport.", "Prove what happened: fingerprints, replay and report."),
    "controls": ("Les règles appliquées, leurs seuils et leurs responsables.", "The rules applied, their thresholds and owners."),
    "blind": ("Mesurer la détection avec une liste d'erreurs tenue secrète.", "Measure detection against a secret list of errors.")}
ui.hero(T(*PAGE_NAMES[page]), T(*SUBTITLES[page]))
if run is None and page not in ("home", "run", "controls"):
    ui.box(T("Aucune analyse pour l'instant", "No run yet"),
           T("Lancez les six étapes sur le fichier de test pour voir l'application en action, ou choisissez votre propre fichier.",
             "Run the six stages on the test file to see the application at work, or pick your own file."), ui.BLUE)
    c1, c2 = st.columns(2)
    if c1.button(T("Analyser le fichier de test", "Analyse the test file"), type="primary", width="stretch", key="demo_run"):
        try:
            with st.spinner(T("Analyse en cours…", "Running…")):
                out = pl.run_pipeline(ROOT / "data" / "test.csv", started_by=user or "demo")
            st.session_state.update(page="queue", run_name=out.name)
            st.rerun()
        except pl.RunStopped as e:
            st.error(str(e))
        except Exception as e:  # show the failure, never a fake success
            st.error(f"{T('Échec', 'Run failed')}: {type(e).__name__}: {e}")
    c2.button(T("Choisir un autre fichier", "Pick another file"), width="stretch", on_click=go_to, args=("run", "Production analyst"))
    st.stop()

# ------------------------------------------------------------------ pages
if page == "home":
    ui.box(T("À quoi sert AEGIS ?", "What is AEGIS for?"),
           T("Il repère les valeurs suspectes dans les données de crédit publiées par la BIS, explique pourquoi, laisse une personne décider, "
             "puis garde la preuve de tout ce qui a été fait.",
             "It spots suspicious values in BIS credit data, explains why, lets a person decide, then keeps proof of everything done."), ui.TEAL)
    st.subheader(T("Les six étapes", "The six stages"))
    ui.steps()
    st.subheader(T("Utiliser l'application en trois gestes", "Use the application in three moves"))
    c = st.columns(3)
    for col, (title, text, color, target, who, label) in zip(c, [
            (T("1. Analyser", "1. Analyse"), T("Lancez l'analyse d'un fichier.", "Run the analysis of a file."), ui.INDIGO, "run", "Production analyst", T("Lancer", "Run")),
            (T("2. Décider", "2. Decide"), T("Traitez les alertes une par une.", "Handle alerts one by one."), ui.ROSE, "review", "Business reviewer", T("Revoir", "Review")),
            (T("3. Prouver", "3. Prove"), T("Vérifiez et téléchargez le dossier.", "Check and download the pack."), ui.TEAL, "evidence", "Internal reviewer or auditor", T("Vérifier", "Verify"))]):
        ui.box(title, text, color, col)
        col.button(label, on_click=go_to, args=(target, who), width="stretch", key=f"go_{target}")
    st.subheader(T("Petit lexique", "Glossary"))
    g1, g2 = st.columns(2)
    for col, term, text, color in [
            (g1, T("Alerte", "Alert"), T("Un point à examiner. Ce n'est pas une erreur prouvée.", "A point to examine, not a proven error."), ui.INDIGO),
            (g2, T("Gravité", "Severity"), T("Élevée : à traiter en premier. Moyenne : à vérifier ensuite.", "High: handle first. Medium: check next."), ui.ROSE),
            (g1, T("Score et seuil", "Score and threshold"), T("Le score mesure l'écart. Au-delà du seuil, une alerte est créée.", "The score measures the gap. Above the threshold, an alert is raised."), ui.VIOLET),
            (g2, "SHA-256", T("Empreinte d'un fichier : si le fichier change, l'empreinte change.", "A file fingerprint: if the file changes, so does the fingerprint."), ui.TEAL)]:
        ui.box(term, text, color, col)

elif page == "queue":
    alerts = run["alerts"]
    todo = [a for a in alerts if a["status"] == "New"]
    deferred = [a for a in alerts if a["status"] == "Deferred"]
    k = st.columns(4)
    ui.card(k[0], T("À revoir", "To review"), len(todo), T("aucune décision pour l'instant", "no decision yet"), ui.INDIGO)
    ui.card(k[1], T("Gravité élevée à revoir", "High severity to review"), sum(a["severity"] == "High" for a in todo), T("à traiter en premier", "handle first"), ui.ROSE)
    ui.card(k[2], T("Reportées", "Deferred"), len(deferred), T("en attente d'une information", "waiting for information"), ui.BLUE)
    ui.card(k[3], T("Décidées", "Decided"), sum(a["status"] not in ("New", "Deferred") for a in alerts), T(f"sur {len(alerts)} alertes", f"out of {len(alerts)} alerts"), ui.TEAL)
    if not alerts:
        ui.box(T("Aucune alerte", "No alert"), T("Rien à examiner sur cette analyse.", "Nothing to examine on this run."), ui.TEAL)
    else:
        tab_todo, tab_all = st.tabs([T("À traiter", "To handle"), T("Toutes les alertes", "All alerts")])
        with tab_todo:
            include_deferred = st.checkbox(T("Inclure les alertes reportées", "Include deferred alerts"), value=True)
            pending = [a for a in alerts if a["status"] == "New" or (include_deferred and a["status"] == "Deferred")]
            if not pending:
                ui.box(T("Tout est traité", "All done"), T("Chaque alerte a reçu une décision.", "Every alert has a decision."), ui.TEAL)
                st.button(T("Voir les preuves", "See the evidence"), on_click=go_to, args=("evidence", "Internal reviewer or auditor"))
            else:
                df = alerts_frame(pending)
                cols = st.columns(3)
                for col, field, label in zip(cols, ["severity", "country", "type"], [T("Gravité", "Severity"), T("Pays", "Country"), T("Type", "Type")]):
                    picked = col.multiselect(label, sorted(df[field].dropna().unique()), key=f"q_{field}_{ui.lang()}", placeholder=T("Tous", "All"))
                    if picked:
                        df = df[df[field].isin(picked)]
                df = df.reset_index(drop=True)
                if df.empty:
                    ui.box(T("Aucune alerte ne correspond aux filtres", "No alert matches the filters"), "", ui.SLATE)
                else:
                    st.caption(T(f"{len(df)} alerte(s) à traiter. Cliquez sur une ligne pour l'ouvrir.", f"{len(df)} alert(s) to handle. Click a row to open it."))
                    shown = df[["rank", "severity", "country", "period", "type", "status", "explanation"]]
                    event = st.dataframe(styled(shown), hide_index=True, width="stretch", height=420, column_config=column_labels(),
                                         on_select="rerun", selection_mode="single-row", key="queue_table")
                    chosen_rows = event.selection.rows
                    b1, b2 = st.columns(2)
                    b1.button(T("Traiter la plus urgente", "Handle the most urgent"), type="primary", width="stretch",
                              on_click=open_review, args=(df.alert_id.iloc[0],))
                    b2.button(T("Ouvrir la ligne choisie", "Open the selected row"), width="stretch", disabled=not chosen_rows,
                              on_click=open_review, args=(df.alert_id.iloc[chosen_rows[0]] if chosen_rows else df.alert_id.iloc[0],))
        with tab_all:
            df = alerts_frame(alerts)
            cols = st.columns(4)
            for col, field, label in zip(cols, ["country", "severity", "type", "status"],
                                         [T("Pays", "Country"), T("Gravité", "Severity"), T("Type", "Type"), T("Décision", "Status")]):
                picked = col.multiselect(label, sorted(df[field].dropna().unique()), key=f"f_{field}_{ui.lang()}", placeholder=T("Tous", "All"))
                if picked:
                    df = df[df[field].isin(picked)]
            periods = sorted({a["period"] for a in alerts})
            if len(periods) > 1:
                lo, hi = st.select_slider(T("Période", "Period"), options=periods, value=(periods[0], periods[-1]))
                df = df[(df.period >= lo) & (df.period <= hi)]
            st.caption(T(f"{len(df)} alerte(s), classées par gravité puis par écart au seuil", f"{len(df)} alert(s), ranked by severity then score"))
            table(styled(df.drop(columns=["alert_id"])), height=560, column_config=column_labels())
            st.download_button(T("Télécharger la liste (CSV)", "Download the list (CSV)"), df.to_csv(index=False), "alerts.csv", "text/csv")

elif page == "overview":
    alerts, comp = run["alerts"], run["completeness"]
    reviewed = sum(a["status"] != "New" for a in alerts)
    k = st.columns(4)
    ui.card(k[0], T("Alertes à traiter", "Alerts to review"), len(alerts) - reviewed, T("en attente d'une décision", "waiting for a decision"), ui.INDIGO)
    ui.card(k[1], T("Gravité élevée", "High severity"), sum(a["severity"] == "High" for a in alerts), T("à traiter en premier", "handle first"), ui.ROSE)
    ui.card(k[2], T("Contrôles en échec", "Checks not passed"), sum(c["status"] != "pass" for c in run["checks"]), T("voir Qualité des données", "see Data quality"), ui.VIOLET)
    ui.card(k[3], T("Preuves complètes", "Evidence completeness"), f"{comp.get('percent', 0)} %", T("minimum exigé : 95 %", "minimum required: 95 %"), ui.TEAL)
    st.progress(reviewed / len(alerts) if alerts else 1.0, text=T(f"Revue : {reviewed} alerte(s) décidée(s) sur {len(alerts)}", f"Review: {reviewed} of {len(alerts)} alerts decided"))
    if alerts:
        df = alerts_frame(alerts)
        sev_map = {ui.sev_label(k_): v for k_, v in ui.SEV.items()}
        t_sev, t_geo, t_time, t_top = st.tabs([T("Gravité et types", "Severity and types"), T("Pays", "Countries"),
                                               T("Dans le temps", "Over time"), T("Plus urgentes", "Most urgent")])
        with t_sev:
            a, b = st.columns([1, 2])
            a.subheader(T("Répartition par gravité", "By severity"))
            counts = df.severity.value_counts().reset_index()
            a.plotly_chart(ui.plot(px.pie(counts, names="severity", values="count", hole=.62, color="severity", color_discrete_map=sev_map), 330), width="stretch")
            b.subheader(T("Quels types d'anomalies ?", "Which anomaly types?"))
            by_type = df.groupby(["type", "severity"]).size().reset_index(name="n")
            b.plotly_chart(ui.plot(px.bar(by_type, x="n", y="type", color="severity", orientation="h", color_discrete_map=sev_map,
                                          labels={"n": T("alertes", "alerts"), "type": ""}), 330), width="stretch")
        with t_geo:
            st.subheader(T("Où se concentrent les alertes ? (pays et type)", "Where are the alerts? (country and type)"))
            pivot = pd.crosstab(df.country, df.type)
            st.plotly_chart(ui.plot(px.imshow(pivot, text_auto=True, aspect="auto", color_continuous_scale=["#f1f5ff", "#8b5cf6", "#14213d"],
                                              labels={"x": "", "y": "", "color": T("alertes", "alerts")}), 330), width="stretch")
        with t_time:
            st.subheader(T("Quand ont-elles eu lieu ?", "When did they happen?"))
            when = df.groupby(["period", "severity"]).size().reset_index(name="n")
            fig = px.bar(when, x="period", y="n", color="severity", color_discrete_map=sev_map, labels={"n": T("alertes", "alerts"), "period": ""})
            fig.update_xaxes(categoryorder="category ascending")
            st.plotly_chart(ui.plot(fig, 280), width="stretch")
        with t_top:
            st.subheader(T("Les 10 alertes les plus urgentes", "Ten most urgent alerts"))
            top = df[["rank", "severity", "country", "period", "type", "status", "explanation"]].head(10)
            table(styled(top), column_config=column_labels())
            st.button(T("Commencer la revue", "Start the review"), type="primary", on_click=go_to, args=("review", "Business reviewer"))
    else:
        ui.box(T("Aucune alerte", "No alert"), T("Rien à examiner sur cette analyse.", "Nothing to examine on this run."), ui.TEAL)

elif page == "run":
    ui.steps()
    if role != "Production analyst":
        ui.box(T("Changez de rôle pour lancer une analyse", "Change role to start a run"),
               T("Seul l'analyste de production peut la lancer.", "Only the Production analyst can start it."), ui.VIOLET)
        st.button(T("Devenir analyste de production", "Act as Production analyst"), on_click=go_to, args=("run", "Production analyst"))
    options = {"test": T("Fichier de test (avec erreurs ajoutées)", "Test file (with injected errors)"),
               "reference": T("Fichier de référence (sans erreurs ajoutées)", "Reference file (no injected errors)"),
               "bis_reference": T("Référence BIS de l’équipe", "Team BIS reference"),
               "bis_test": T("Test BIS de l’équipe", "Team BIS test"),
               "upload": T("Mon propre fichier CSV", "My own CSV file")}
    choice = st.radio(T("Quel fichier analyser ?", "Which file?"), list(options), format_func=options.get, horizontal=True, key="choice")
    upload, meta = None, {}
    if choice == "upload":
        upload = st.file_uploader(T("Mêmes colonnes que reference.csv", "Same columns as reference.csv"), type="csv")
        c1, c2 = st.columns(2)
        url = c1.text_input(T("Adresse de la source", "Source URL"), "https://data.bis.org/bulkdownload")
        day = c2.date_input(T("Date de téléchargement", "Download date"), value=None)
        meta = {"source_url": url, "download_date": str(day) if day else "",
                "source_file_name": upload.name if upload else "", "dataset_role": "uploaded"}
    if st.button(T("Lancer les six étapes", "Run all stages"), type="primary", key="start",
                 disabled=role != "Production analyst" or (choice == "upload" and upload is None)):
        try:
            with st.spinner(T("Analyse en cours…", "Running…")):
                if upload is not None:
                    with tempfile.TemporaryDirectory() as tmp:
                        path = Path(tmp) / Path(upload.name).name
                        path.write_bytes(upload.getvalue())
                        meta["source_sha256"] = ev.sha256_file(path)
                        out = pl.run_pipeline(path, started_by=user or role, source=meta)
                elif choice in {"bis_reference", "bis_test"}:
                    dataset = choice.removeprefix("bis_")
                    path = ROOT / "data" / dataset / f"bis_{dataset}_6countries.csv"
                    out = pl.run_pipeline(path, profile_path=ROOT / "config" / "profile_bis.yaml",
                                          started_by=user or role)
                else:
                    out = pl.run_pipeline(ROOT / "data" / f"{choice}.csv", started_by=user or role)
            r = pl.load_run(out)
            ui.box(T("Analyse terminée", "Run finished"),
                   T(f"{out.name} : {len(r['alerts'])} alertes, preuves complètes à {r['completeness']['percent']} %. Choisissez-la à gauche.",
                     f"{out.name}: {len(r['alerts'])} alerts, evidence {r['completeness']['percent']} % complete. Select it on the left."), ui.TEAL)
            st.button(T("Voir le tableau de bord", "Open the dashboard"), on_click=lambda: st.session_state.update(page="overview", run_name=out.name))
        except pl.RunStopped as e:
            st.error(str(e))
        except Exception as e:  # show the failure, never a fake success
            st.error(f"{T('Échec', 'Run failed')}: {type(e).__name__}: {e}")

elif page == "review":
    alerts = run["alerts"]
    if not alerts:
        ui.box(T("Rien à revoir", "Nothing to review"), "", ui.TEAL)
        st.stop()
    done = sum(a["status"] != "New" for a in alerts)
    st.progress(done / len(alerts), text=T(f"{done} décision(s) sur {len(alerts)}", f"{done} of {len(alerts)} decided"))
    if msg := st.session_state.pop("flash", None):
        st.success(msg)
    only_new = st.checkbox(T("Afficher seulement les alertes à revoir", "Show only alerts still to review"), value=False, key="only_new")
    shown = [a for a in alerts if not only_new or a["status"] == "New"] or alerts
    ids = [a["alert_id"] for a in shown]
    by_id = {a["alert_id"]: a for a in shown}
    if "_next_alert" in st.session_state:
        st.session_state["review_alert"] = st.session_state.pop("_next_alert")
    if st.session_state.get("review_alert") not in by_id:
        st.session_state["review_alert"] = ids[0]
    n1, n2, n3 = st.columns([1, 1, 4])
    n1.button(T("← Précédente", "← Previous"), on_click=step_alert, args=(ids, -1), disabled=len(ids) < 2, width="stretch")
    n2.button(T("Suivante →", "Next →"), on_click=step_alert, args=(ids, 1), disabled=len(ids) < 2, width="stretch")
    aid = n3.selectbox(T("Choisir une alerte", "Pick an alert"), ids, key="review_alert", label_visibility="collapsed",
                       format_func=lambda i: f"#{by_id[i]['rank']} · {ui.sev_label(by_id[i]['severity'])} · "
                       f"{by_id[i]['country_name']} {by_id[i]['period']} · {ui.type_label(by_id[i]['anomaly_id'])} · {ui.status_label(by_id[i]['status'])}")
    a = by_id[aid]
    st.caption(T(f"Alerte {ids.index(aid) + 1} sur {len(ids)}", f"Alert {ids.index(aid) + 1} of {len(ids)}"))
    timer = st.session_state.setdefault("timer", {})
    timer.setdefault(aid, time.time())
    st.markdown(ui.badge(T("Gravité ", "Severity ") + ui.sev_label(a["severity"]), ui.SEV[a["severity"]])
                + ui.badge(ui.status_label(a["status"]), ui.STATUS_COLORS[a["status"]])
                + ui.badge(ui.type_label(a["anomaly_id"]), ui.NAVY)
                + ui.badge(f"Score {a['score']} / {T('seuil', 'threshold')} {a['threshold']}", ui.SLATE), unsafe_allow_html=True)
    meaning, check = ui.guidance(a["anomaly_id"])
    periods = a.get("periods") or [a["period"]]
    when = periods[0] if len(periods) == 1 else f"{periods[0]} → {periods[-1]}"
    ui.box(T("Ce qui se passe", "What happened"), f"{a.get('country_name') or a['series_id']} · {when} : {meaning}", ui.INDIGO)
    left, right = st.columns([3, 2])
    with left:
        if st.checkbox(T("Comparer aux autres pays", "Compare with other countries"), key=f"peers_{aid}", value=a["anomaly_id"] == "AN06"):
            st.plotly_chart(peer_chart(run, a), width="stretch")
        else:
            st.plotly_chart(series_chart(run, a), width="stretch")
            st.caption(T("Zone verte : plage habituelle du trimestre, selon la même règle que le contrôle des variations inhabituelles.",
                         "Green area: usual range for the quarter, using the same rule as the unusual-change check."))
        with st.expander(T("Pourquoi c'est signalé : explication technique (en anglais)", "Why it is flagged: technical explanation")):
            st.write(a["explanation"])
        with st.expander(T("Valeurs et détails du calcul", "Observations and calculation details")):
            st.dataframe(pd.DataFrame([[str(x) for x in o] for o in a["observations"]], columns=[T("trimestre ou pays", "quarter or country"), T("valeur", "value")]),
                         hide_index=True, width="stretch")
            st.json({"reason_code": a["reason_code"], "method": a["method"], "control": a.get("control"), "factors": a["factors"],
                     "explanation_status": a["explanation_status"], "catalogue_version": a["catalogue_version"]})
        history = [r for r in run["reviews"] if r["alert_id"] == aid]
        if history:
            with st.expander(T(f"Historique des décisions ({len(history)}) : rien n'est effacé", f"Decision history ({len(history)}): nothing is erased")):
                table(pd.DataFrame(history))
    with right:
        ui.box(T("À vérifier avant de décider", "Check before deciding"), check, ui.TEAL)
        st.caption(T("Une alerte est un point à examiner, pas une erreur prouvée.", "An alert is a point to examine, not a proven error."))
        st.subheader(T("Votre décision", "Your decision"))
        if role != "Business reviewer":
            ui.box(T("Changez de rôle pour décider", "Change role to decide"), T("Seul le relecteur métier enregistre une décision.", "Only the Business reviewer records a decision."), ui.VIOLET)
            st.button(T("Devenir relecteur métier", "Act as Business reviewer"), on_click=go_to, args=("review", "Business reviewer"))
        elif not user.strip():
            ui.box(T("Saisissez votre nom à gauche", "Enter your name on the left"), T("Chaque décision est signée.", "Every decision is signed."), ui.VIOLET)
        else:
            status = st.selectbox(T("Décision", "Status"), list(pl.STATUS_FIELDS), key=f"status_{aid}", format_func=ui.status_label)
            with st.form(f"review_{aid}_{status}"):
                reason = st.text_area(T("Raison (obligatoire)", "Reason (required)"), key="reason")
                extra = {}
                if status == "Confirmed anomaly":
                    extra["action"] = st.text_input(T("Action proposée (obligatoire)", "Proposed action (required)"), key="action")
                elif status == "False positive":
                    labels = {"real economic movement": "mouvement économique réel", "threshold too low": "seuil trop bas",
                              "method not suited": "méthode inadaptée", "data is correct": "donnée correcte"}
                    extra["feedback_label"] = st.selectbox(T("Motif (obligatoire)", "Feedback label (required)"), list(labels), format_func=lambda v: T(labels[v], v))
                elif status == "Deferred":
                    extra["info_needed"] = st.text_input(T("Information attendue (obligatoire)", "Information needed (required)"))
                    extra["follow_up_owner"] = st.text_input(T("Responsable du suivi (obligatoire)", "Follow-up owner (required)"))
                    extra["target_review_date"] = st.date_input(T("Date de reprise (obligatoire)", "Target review date (required)"), value=None)
                submitted = st.form_submit_button(T("Vérifier la décision", "Review the decision"), type="primary")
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
                ui.box(T("Confirmez-vous cette décision ?", "Do you confirm this decision?"),
                       f"#{a['rank']} · {a.get('country_name') or a['series_id']} · {when} → {ui.status_label(pending['status'])}. "
                       f"{T('Raison', 'Reason')} : {pending['reason']}" + (f" ({shown_extra})" if shown_extra else ""), ui.ROSE)
                st.caption(T("Elle sera signée à votre nom et ajoutée à l'historique. Rien n'est effacé : une décision ultérieure s'ajoutera à celle-ci.",
                             "It will be signed with your name and added to the history. Nothing is erased: a later decision is added to this one."))
                ok, back = st.columns(2)
                if back.button(T("Modifier", "Edit"), width="stretch", key="decision_edit"):
                    st.session_state.pop("pending")
                    st.rerun()
                if ok.button(T("Confirmer et enregistrer", "Confirm and record"), type="primary", width="stretch", key="decision_confirm"):
                    try:
                        st.session_state["_next_alert"] = ids[(ids.index(aid) + 1) % len(ids)]
                        pl.add_review(run["dir"], aid, pending["status"], user, pending["reason"], reviewer_role=role,
                                      review_seconds=pending["seconds"], **pending["extra"])
                        timer.pop(aid, None)
                        st.session_state.pop("pending")
                        st.session_state["flash"] = T("Décision enregistrée : alerte suivante affichée.", "Decision recorded: next alert shown.")
                        st.rerun()
                    except ValueError as e:
                        st.session_state.pop("_next_alert", None)
                        st.error(str(e))

elif page == "quality":
    k = st.columns(3)
    for col, key, label, color in zip(k, ["pass", "warning", "fail"], [T("Contrôles réussis", "Passed"), T("Avertissements", "Warnings"), T("Échecs", "Failed")], [ui.TEAL, ui.VIOLET, ui.ROSE]):
        ui.card(col, label, sum(c["status"] == key for c in run["checks"]), T("contrôles", "checks"), color)
    st.subheader(T("Résultat de chaque contrôle", "Result of each control"))
    checks = pd.DataFrame(run["checks"])
    colors = {"pass": ui.TEAL, "warning": ui.VIOLET, "fail": ui.ROSE}
    table(checks.style.map(lambda v: f"background-color:{colors.get(v, '')};color:white;font-weight:600", subset=["status"]))
    if run["bridge"]:
        st.subheader(T("Aucune ligne perdue : où est passée chaque ligne ?", "Every input row is accounted for"))
        b = run["bridge"]
        k = st.columns(5)
        for col, (label, key) in zip(k, [(T("Lignes reçues", "Rows received"), "rows_received"), (T("Doublons", "Duplicates"), "duplicates_excluded"),
                                          (T("Valeurs vides", "Empty values"), "empty_values_excluded"), (T("Hors limites", "Out of limits"), "out_of_limits_excluded"),
                                          (T("Lignes analysées", "Rows passed"), "rows_passed")]):
            ui.card(col, label, b[key], "", ui.INDIGO)
        (st.success if b["balanced"] else st.error)(T("Le compte est juste.", "Balanced") if b["balanced"] else T("Des lignes manquent.", "Not balanced"))
    st.subheader(T("Origine du fichier", "Source record"))
    st.json(run["source"])

elif page == "evidence":
    comp, d = run["completeness"], run["dir"]
    tab_pack, tab_history = st.tabs([T("Dossier de preuves", "Evidence pack"), T("Historique des analyses", "Run history")])
    with tab_pack:
        k = st.columns(4)
        ui.card(k[0], T("Complétude", "Completeness"), f"{comp.get('percent', 0)} %", T("minimum 95 %", "minimum 95 %"), ui.TEAL)
        ui.card(k[1], T("Éléments de preuve", "Items"), f"{comp.get('numerator', 0)}/{comp.get('denominator', 0)}", T("présents sur attendus", "present of expected"), ui.INDIGO)
        ui.card(k[2], T("Exclus", "Excluded"), comp.get("excluded_count", 0), T("chacun avec une raison", "each with a reason"), ui.VIOLET)
        ui.card(k[3], T("Version du dossier", "Evidence version"), comp.get("version", "-"), T("une par décision", "one per decision"), ui.BLUE)
        if comp.get("acceptance_blocked"):
            st.error(T("Bloqué : données, réglages, versions ou index manquants.", "Blocked: input data, settings, software versions or file index is missing."))
        elif comp.get("status") == "complete":
            st.success(T("Dossier de preuves complet.", "Evidence pack complete."))
        else:
            ui.box(T("Dossier incomplet", "Evidence pack incomplete"), T("Voir la liste ci-dessous.", "See the list below."), ui.ROSE)
        if comp.get("missing"):
            table(pd.DataFrame(comp["missing"]))
        a, b = st.columns(2)
        if a.button(T("Vérifier que rien n'a été modifié", "Verify file integrity"), key="verify"):
            v = ev.verify(d)
            if v["ok"]:
                a.success(T(f"{v['checked']} fichiers intacts.", f"{v['checked']} files match the manifest."))
            else:
                a.error(T("Des fichiers ont été modifiés.", "The run has been altered."))
                a.json({"modified": v["modified"], "missing": v["missing"]})
        can_replay = role in ("Production analyst", "Internal reviewer or auditor")
        if b.button(T("Rejouer cette analyse", "Replay this run"), disabled=not can_replay, help=T("Analyste ou auditeur", "Production analyst or auditor")):
            st.session_state["confirm_replay"] = d.name
        if st.session_state.get("confirm_replay") == d.name:
            ui.box(T("Rejouer cette analyse ?", "Replay this run?"),
                   T("Le rejeu crée une nouvelle analyse avec les mêmes fichiers et réglages, puis compare les alertes. L'analyse d'origine n'est pas modifiée.",
                     "The replay creates a new run with the same files and settings, then compares the alerts. The original run is not modified."), ui.VIOLET)
            yes, no = st.columns(2)
            if no.button(T("Annuler", "Cancel"), width="stretch", key="replay_cancel"):
                st.session_state.pop("confirm_replay")
                st.rerun()
            go_replay = yes.button(T("Confirmer le rejeu", "Confirm the replay"), type="primary", width="stretch", key="replay_confirm")
            if go_replay:
                st.session_state.pop("confirm_replay")
        else:
            go_replay = False
        if go_replay:
            cmd = (f'"{sys.executable}" "{ROOT / "run.py"}" --input "{{input}}" --config "{{config}}" '
                   '--controls "{controls}" --seed {seed} --run-id {run_id} --out "{out_dir}"')
            with st.spinner(T("Rejeu en cours…", "Replaying…")):
                p = subprocess.run([sys.executable, "-m", "aegis.replay", str(d), "--command", cmd, "--runs-root", str(pl.RUNS)],
                                   cwd=ROOT / "src", capture_output=True, text=True)
            (b.success if p.returncode == 0 else b.error)(T("Mêmes alertes obtenues.", "Same alerts reproduced.") if p.returncode == 0 else T("Résultat différent ou échec.", "Replay differs or failed."))
            b.code((p.stdout + p.stderr)[-3000:])
        manifest = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        st.subheader(T("Liste des fichiers et de leurs empreintes", "File index"))
        table(pd.DataFrame(manifest["files"]))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for f in d.rglob("*"):
                if f.is_file():
                    z.write(f, f.relative_to(d.parent))
        c1, c2 = st.columns(2)
        c1.download_button(T("Télécharger le dossier de preuves (ZIP)", "Download evidence pack (ZIP)"), buf.getvalue(), f"{d.name}.zip", "application/zip")
        report = d / "evidence" / f"report_v{comp.get('version')}.html"
        if report.exists():
            c2.download_button(T("Télécharger le rapport", "Download HTML report"), report.read_text(encoding="utf-8"), f"{d.name}_report.html", "text/html")
    with tab_history:
        rows = []
        for p in runs:
            r = pl.load_run(p)
            rows.append({"run": p.name, "started": r["run"].get("started_at"), "by": r["run"].get("started_by"),
                         "status": r["run"].get("status"), "dataset": r["source"].get("dataset_file"),
                         "alerts": len(r["alerts"]), "reviewed": sum(a["status"] != "New" for a in r["alerts"]),
                         "evidence %": r["completeness"].get("percent")})
        table(pd.DataFrame(rows))
        st.plotly_chart(ui.plot(px.bar(pd.DataFrame(rows).sort_values("run"), x="run", y=["alerts", "reviewed"], barmode="group", color_discrete_sequence=[ui.INDIGO, ui.TEAL]), 300), width="stretch")
        seconds = [rv["review_seconds"] for p in runs for rv in pl.load_run(p)["reviews"] if rv.get("review_seconds")]
        if seconds:
            st.metric(T("Temps médian par décision", "Median review time per decision"), f"{pd.Series([float(s) for s in seconds]).median():.0f} s")

elif page == "controls":
    cat = yaml.safe_load(pl.CONTROLS_PATH.read_text(encoding="utf-8"))
    st.caption(f"{cat.get('catalogue_id')} version {cat.get('catalogue_version')}, effective {cat.get('effective_date')}")
    df = pd.DataFrame(cat["controls"])
    c1, c2 = st.columns(2)
    stage = c1.multiselect(T("Étape", "Stage"), sorted(df.stage.unique()))
    search = c2.text_input(T("Rechercher", "Search"))
    if stage:
        df = df[df.stage.isin(stage)]
    if search:
        df = df[df.apply(lambda r: search.lower() in str(r.to_dict()).lower(), axis=1)]
    table(df[["control_id", "name", "stage", "type", "active", "severity", "owner", "reviewer_role", "validation_status"]])
    if len(df):
        cid = st.selectbox(T("Voir le détail d'un contrôle", "Detail"), list(df.control_id))
        st.json(next(c for c in cat["controls"] if c["control_id"] == cid))
    st.subheader(T("Réglages de détection (config/profile.yaml)", "Detection settings (config/profile.yaml)"))
    st.code(pl.PROFILE_PATH.read_text(encoding="utf-8"), language="yaml")

elif page == "blind":
    ui.box(T("Règle du jeu", "The rule"), T("La liste des erreurs est lue ici, après la détection. Le programme de détection ne la voit jamais.", "The register is read only here, after detection. The detector never sees it."), ui.VIOLET)
    f = st.file_uploader(T("Liste des erreurs (CSV : error_id, series_id, period, expected_anomaly)", "Error register (CSV)"), type="csv")
    if f:
        lines = list(csv.DictReader(io.StringIO(f.getvalue().decode("utf-8-sig"))))
        if not lines or not {"series_id", "period"} <= set(lines[0]):
            st.error(T("Il faut au moins les colonnes series_id et period.", "The register needs at least the columns series_id and period."))
            st.stop()
        res = pl.evaluate_register(run["alerts"], lines)
        k = st.columns(5)
        ui.card(k[0], T("Erreurs trouvées", "Errors found"), res["found"], "", ui.TEAL)
        ui.card(k[1], T("Erreurs manquées", "Errors missed"), res["missed"], "", ui.ROSE)
        ui.card(k[2], T("Rappel", "Recall"), f"{res['recall']:.0%}", T("part des erreurs trouvées", "share of errors found"), ui.INDIGO)
        ui.card(k[3], T("Précision", "Precision"), f"{res['precision']:.0%}", T("part des alertes dans la liste", "share of alerts in register"), ui.VIOLET)
        ui.card(k[4], T("Alertes hors liste", "Alerts outside register"), res["extra_alerts"], T("à examiner", "to examine"), ui.BLUE)
        table(pd.DataFrame([{**e, "periods": ", ".join(e["periods"]), "alerts": ", ".join(e["alerts"]),
                             "result": "found" if e["alerts"] else "missed"} for e in res["errors"]]))
        st.caption(T("Une alerte hors liste n'est pas forcément fausse : certaines sont de vrais mouvements économiques.", "Alerts outside the register are not automatically false positives."))
