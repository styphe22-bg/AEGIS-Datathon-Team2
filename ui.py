"""Look of the AEGIS application: palette (no orange or yellow), cards, banners and plain-language help."""
from __future__ import annotations

from html import escape

import streamlit as st

NAVY, INDIGO, VIOLET, BLUE, TEAL, ROSE, SLATE = "#14213d", "#4f46e5", "#8b5cf6", "#0ea5e9", "#0d9488", "#d6246e", "#64748b"
SEV = {"High": ROSE, "Medium": VIOLET, "Low": BLUE}
STATUS_COLORS = {"New": INDIGO, "Confirmed anomaly": ROSE, "Expected movement": TEAL, "False positive": SLATE, "Deferred": BLUE}
PALETTE = [INDIGO, TEAL, ROSE, BLUE, VIOLET, "#1e3a8a", "#10b981", "#a21caf"]


def lang() -> str:
    return st.session_state.get("lang", "Français")


def T(fr: str, en: str) -> str:
    return fr if lang() == "Français" else en


def sev_label(s):
    return T({"High": "Élevée", "Medium": "Moyenne", "Low": "Faible"}.get(s, s), s)


def status_label(s):
    return T({"New": "À revoir", "Confirmed anomaly": "Anomalie confirmée", "Expected movement": "Mouvement attendu",
              "False positive": "Fausse alerte", "Deferred": "Reportée"}.get(s, s), s)


def type_label(code):
    names = {"AN01": ("Période manquante", "Missing period"), "AN02": ("Doublon", "Duplicate"),
             "AN03": ("Pic ou chute ponctuelle", "Point spike or drop"), "AN04": ("Changement durable", "Persistent shift"),
             "AN05": ("Valeur figée", "Stale series"), "AN06": ("Écart avec les autres pays", "Peer divergence"),
             "AN07": ("Crédit et ratio incohérents", "Cross-series inconsistency"), "AN08": ("Preuve manquante", "Evidence gap"),
             "VAL": ("Valeur hors limites", "Value outside limits")}
    return T(*names.get(code, (code, code)))


def guidance(code):
    """(what it means, what the reviewer should check) in plain words."""
    g = {
        "AN01": (("Un trimestre attendu n'est pas dans le fichier, ou sa valeur est vide.", "An expected quarter is absent or empty."),
                 ("La source a-t-elle publié ce trimestre ? Faut-il recharger le fichier ?", "Did the source publish it? Should the file be reloaded?")),
        "AN02": (("La même série et le même trimestre apparaissent deux fois.", "The same series and quarter appear twice."),
                 ("Le fichier a-t-il été chargé deux fois ? Les deux valeurs sont-elles identiques ?", "Was the file loaded twice? Are both values the same?")),
        "AN03": (("La valeur bouge bien plus que d'habitude sur un trimestre.", "The value moves far more than usual in one quarter."),
                 ("Y a-t-il un événement économique connu ? La valeur est-elle la même à la source ?", "Is there a known economic event? Does the source show the same value?")),
        "AN04": (("Le niveau se décale et reste décalé plusieurs trimestres.", "The level shifts and stays shifted for several quarters."),
                 ("Changement de méthode, reclassement ou erreur de chargement ?", "Method change, reclassification or loading error?")),
        "AN05": (("La valeur est répétée à l'identique alors qu'elle évolue normalement.", "The value repeats unchanged although it normally moves."),
                 ("La source a-t-elle été mise à jour ?", "Was the source refreshed?")),
        "AN06": (("Ce pays évolue différemment des autres au même trimestre.", "This country moves unlike the others in the same quarter."),
                 ("Une raison propre à ce pays explique-t-elle l'écart ?", "Is there a country-specific reason?")),
        "AN07": (("Le crédit et le ratio crédit/PIB ne racontent pas la même histoire.", "Credit and the credit-to-GDP ratio do not agree."),
                 ("Laquelle des deux séries a changé ?", "Which of the two series changed?")),
        "VAL": (("La valeur sort des limites possibles.", "The value is outside the possible limits."),
                ("Vérifier la valeur et l'unité à la source.", "Check the value and unit at the source.")),
    }.get(code)
    if not g:
        return T("Point à examiner.", "Point to examine."), ""
    return T(*g[0]), T(*g[1])


def style():
    st.markdown(f"""<style>
.block-container{{padding-top:4rem;max-width:1400px}}
.hero{{background:linear-gradient(115deg,{NAVY} 0%,{INDIGO} 55%,{TEAL} 100%);color:#fff;border-radius:14px;padding:12px 22px;margin-bottom:14px;display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 18px;box-shadow:0 6px 18px rgba(20,33,61,.18)}}
.hero h1{{color:#fff;font-size:1.4rem;margin:0;padding:0}} .hero p{{margin:0;opacity:.95;font-size:.95rem}}
.card{{border-radius:16px;padding:16px 18px;color:#fff;min-height:128px;box-shadow:0 8px 20px rgba(20,33,61,.16);margin-bottom:10px}}
.card .l{{font-size:.82rem;text-transform:uppercase;letter-spacing:.04em;opacity:.92}} .card .v{{font-size:2.1rem;font-weight:700;line-height:1.2}} .card .h{{font-size:.84rem;opacity:.92}}
.box{{border-left:6px solid;border-radius:12px;padding:12px 16px;margin:6px 0 12px;background:#f8faff;color:{NAVY}}}
.badge{{display:inline-block;padding:3px 12px;border-radius:999px;color:#fff;font-size:.82rem;font-weight:600;margin-right:6px}}
.step{{border-radius:14px;padding:12px;background:#fff;border:2px solid;min-height:150px;color:{NAVY};margin-bottom:8px}}
.step b{{display:block;margin:6px 0 4px}} .step small{{color:{SLATE}}}
.step.todo{{opacity:.5}} .step.done{{background:#f0fdfa}} .step.failed{{background:#fff1f2}} .step.waiting{{background:#f5f3ff}}
.step.running{{animation:aegis-pulse 1.2s ease-in-out infinite}}
.step .stat{{display:block;margin-top:6px;font-size:.82rem;font-weight:700}}
@keyframes aegis-pulse{{0%,100%{{box-shadow:0 0 0 0 rgba(79,70,229,.40)}}50%{{box-shadow:0 0 0 7px rgba(79,70,229,.10)}}}}
[data-testid="stSidebar"] [data-testid="stBaseButton-primary"]{{background:{INDIGO};border-color:#818cf8;color:#fff;justify-content:flex-start}}
[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"]{{background:transparent;border-color:rgba(241,245,255,.22);color:#f1f5ff;justify-content:flex-start}}
[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"]:hover{{border-color:#2dd4bf;color:#2dd4bf}}
.num{{display:inline-flex;width:30px;height:30px;border-radius:50%;align-items:center;justify-content:center;color:#fff;font-weight:700}}
</style>""", unsafe_allow_html=True)


def hero(title, subtitle):
    st.markdown(f'<div class="hero"><h1>{escape(title)}</h1><p>{escape(subtitle)}</p></div>', unsafe_allow_html=True)


def card(col, label, value, help_text, color):
    col.markdown(f'<div class="card" style="background:linear-gradient(140deg,{color},{NAVY})"><div class="l">{escape(str(label))}</div>'
                 f'<div class="v">{escape(str(value))}</div><div class="h">{escape(str(help_text))}</div></div>', unsafe_allow_html=True)


def box(title, text, color=INDIGO, where=st):
    where.markdown(f'<div class="box" style="border-color:{color}"><b style="color:{color}">{escape(title)}</b><br>{escape(text)}</div>',
                   unsafe_allow_html=True)


def badge(text, color):
    return f'<span class="badge" style="background:{color}">{escape(str(text))}</span>'


STATE_COLORS = {"running": INDIGO, "done": TEAL, "failed": ROSE, "waiting": VIOLET}


def steps(states=None, where=st):
    """The six stages as cards. With `states` ({1: "done", 2: "running", ...}) each card shows where the run is:
    stages not started yet are dimmed, the one in progress pulses, finished ones are ticked."""
    items = [
        (T("Chargement", "Load"), T("Lire le fichier et noter son empreinte.", "Read the file and record its fingerprint."), INDIGO),
        (T("Qualité", "Quality"), T("Trous, doublons, valeurs impossibles.", "Gaps, duplicates, impossible values."), BLUE),
        (T("Détection", "Detect"), T("Repérer les mouvements inhabituels.", "Spot unusual movements."), VIOLET),
        (T("Explication", "Explain"), T("Dire pourquoi, en 80 mots maximum.", "Say why, in 80 words or less."), "#a21caf"),
        (T("Revue humaine", "Human review"), T("Une personne décide et justifie.", "A person decides and gives a reason."), ROSE),
        (T("Preuves", "Evidence"), T("Tout est conservé et vérifiable.", "Everything is kept and verifiable."), TEAL),
    ]
    labels = {"running": T("En cours…", "In progress…"), "done": T("Terminé", "Done"), "failed": T("Échec", "Failed"),
              "waiting": T("À vous : décider sur les alertes", "Your turn: decide on the alerts")}
    for i, (col, (name, text, color)) in enumerate(zip(where.columns(6), items), 1):
        state = (states or {}).get(i, "todo") if states is not None else ""
        mark = "✓" if state == "done" else ("!" if state == "failed" else str(i))
        status = (f'<span class="stat" style="color:{STATE_COLORS[state]}">{escape(labels[state])}</span>' if state in labels else "")
        col.markdown(f'<div class="step {state}" style="border-color:{color}"><span class="num" style="background:{color}">{mark}</span>'
                     f'<b>{escape(name)}</b><small>{escape(text)}</small>{status}</div>', unsafe_allow_html=True)


def plot(fig, height=360):
    fig.update_layout(height=height, margin={"l": 0, "r": 0, "t": 12, "b": 0}, colorway=PALETTE,
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="#f8faff", font={"color": NAVY}, legend_title_text="")
    return fig
