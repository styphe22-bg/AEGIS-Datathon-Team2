"""Look of the AEGIS application: palette (no orange or yellow), cards, banners and plain-language help."""
from __future__ import annotations

from html import escape

import streamlit as st

# Société Générale look: white and light grey surfaces, red as the brand accent, anthracite and greys for
# structure. A few meanings stay on their usual intuitive colour even though they are not red/black: green
# for success/done/passed, violet for a warning or a secondary note (SG-muted, not SG-red, so it is never
# confused with an actual problem). Still no orange or yellow anywhere. Names kept so app.py does not change.
NAVY, INDIGO, VIOLET, BLUE, TEAL, ROSE, SLATE = "#1A1A1A", "#2B2B2B", "#6B4C9A", "#7E7E7E", "#1E7A46", "#E9041E", "#7E7E7E"
RED, LINE, SOFT = "#E9041E", "#E3E3E3", "#F5F5F5"
SEV = {"High": ROSE, "Medium": "#8A8A8A", "Low": "#C4C4C4"}
STATUS_COLORS = {"New": INDIGO, "Confirmed anomaly": ROSE, "Expected movement": TEAL, "False positive": SLATE, "Deferred": VIOLET}
PALETTE = [ROSE, INDIGO, TEAL, BLUE, VIOLET, "#C9C9C9", "#F28B96", "#F6B3BA"]


def lang() -> str:
    return st.session_state.get("lang", "Français")


def T(fr: str, en: str, ro: str | None = None) -> str:
    l = lang()
    if l == "Français":
        return fr
    if l == "English":
        return en
    return ro if ro is not None else en  # no Romanian text yet: English is the safest fallback


def sev_label(s):
    fr, ro = {"High": ("Élevée", "Ridicată"), "Medium": ("Moyenne", "Medie"), "Low": ("Faible", "Scăzută")}.get(s, (s, s))
    return T(fr, s, ro)


def status_label(s):
    labels = {"New": ("À revoir", "De revizuit"), "Confirmed anomaly": ("Anomalie confirmée", "Anomalie confirmată"),
              "Expected movement": ("Mouvement attendu", "Mișcare așteptată"), "False positive": ("Fausse alerte", "Alertă falsă"),
              "Deferred": ("Reportée", "Amânată")}
    fr, ro = labels.get(s, (s, s))
    return T(fr, s, ro)


def type_label(code):
    names = {"AN01": ("Période manquante", "Missing period", "Perioadă lipsă"), "AN02": ("Doublon", "Duplicate", "Duplicat"),
             "AN03": ("Pic ou chute ponctuelle", "Point spike or drop", "Vârf sau cădere punctuală"),
             "AN04": ("Changement durable", "Persistent shift", "Schimbare persistentă"),
             "AN05": ("Valeur figée", "Stale series", "Serie înghețată"), "AN06": ("Écart avec les autres pays", "Peer divergence", "Abatere față de alte țări"),
             "AN07": ("Crédit et ratio incohérents", "Cross-series inconsistency", "Credit și raport incoerente"),
             "AN08": ("Preuve manquante", "Evidence gap", "Dovadă lipsă"),
             "VAL": ("Valeur hors limites", "Value outside limits", "Valoare în afara limitelor")}
    return T(*names.get(code, (code, code, code)))


def guidance(code):
    """(what it means, what the reviewer should check) in plain words."""
    g = {
        "AN01": (("Un trimestre attendu n'est pas dans le fichier, ou sa valeur est vide.", "An expected quarter is absent or empty.",
                  "Un trimestru așteptat lipsește din fișier sau valoarea sa este goală."),
                 ("La source a-t-elle publié ce trimestre ? Faut-il recharger le fichier ?", "Did the source publish it? Should the file be reloaded?",
                  "A publicat sursa acest trimestru? Trebuie reîncărcat fișierul?")),
        "AN02": (("La même série et le même trimestre apparaissent deux fois.", "The same series and quarter appear twice.",
                  "Aceeași serie și același trimestru apar de două ori."),
                 ("Le fichier a-t-il été chargé deux fois ? Les deux valeurs sont-elles identiques ?", "Was the file loaded twice? Are both values the same?",
                  "A fost încărcat fișierul de două ori? Cele două valori sunt identice?")),
        "AN03": (("La valeur bouge bien plus que d'habitude sur un trimestre.", "The value moves far more than usual in one quarter.",
                  "Valoarea variază mult mai mult decât de obicei într-un trimestru."),
                 ("Y a-t-il un événement économique connu ? La valeur est-elle la même à la source ?", "Is there a known economic event? Does the source show the same value?",
                  "Există un eveniment economic cunoscut? Sursa arată aceeași valoare?")),
        "AN04": (("Le niveau se décale et reste décalé plusieurs trimestres.", "The level shifts and stays shifted for several quarters.",
                  "Nivelul se deplasează și rămâne deplasat mai multe trimestre."),
                 ("Changement de méthode, reclassement ou erreur de chargement ?", "Method change, reclassification or loading error?",
                  "Schimbare de metodă, reclasificare sau eroare de încărcare?")),
        "AN05": (("La valeur est répétée à l'identique alors qu'elle évolue normalement.", "The value repeats unchanged although it normally moves.",
                  "Valoarea se repetă identic, deși în mod normal variază."),
                 ("La source a-t-elle été mise à jour ?", "Was the source refreshed?", "A fost actualizată sursa?")),
        "AN06": (("Ce pays évolue différemment des autres au même trimestre.", "This country moves unlike the others in the same quarter.",
                  "Această țară evoluează diferit față de celelalte în același trimestru."),
                 ("Une raison propre à ce pays explique-t-elle l'écart ?", "Is there a country-specific reason?",
                  "Există un motiv specific acestei țări care explică abaterea?")),
        "AN07": (("Le crédit et le ratio crédit/PIB ne racontent pas la même histoire.", "Credit and the credit-to-GDP ratio do not agree.",
                  "Creditul și raportul credit/PIB nu concordă."),
                 ("Laquelle des deux séries a changé ?", "Which of the two series changed?", "Care dintre cele două serii s-a schimbat?")),
        "VAL": (("La valeur sort des limites possibles.", "The value is outside the possible limits.", "Valoarea depășește limitele posibile."),
                ("Vérifier la valeur et l'unité à la source.", "Check the value and unit at the source.", "Verificați valoarea și unitatea la sursă.")),
    }.get(code)
    if not g:
        return T("Point à examiner.", "Point to examine.", "Punct de examinat."), ""
    return T(*g[0]), T(*g[1])


def style():
    st.markdown(f"""<style>
.block-container{{padding-top:3.5rem;max-width:1400px}}
h1,h2,h3{{color:{NAVY};font-weight:700;letter-spacing:-.01em}}
[data-testid="stHeading"] h2,.stMarkdown h2{{font-size:1.3rem !important}} [data-testid="stHeading"] h3,.stMarkdown h3{{font-size:1.05rem !important;font-weight:700}}
.hero{{background:{SOFT};border:1px solid {LINE};border-radius:12px;padding:16px 22px;margin-bottom:18px;display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 18px;position:relative}}
.hero:before{{content:"";width:10px;height:10px;background:{RED};border-radius:2px;align-self:center}}
.hero h1{{color:{NAVY};font-size:1.45rem;margin:0;padding:0}} .hero p{{margin:0;color:{SLATE};font-size:.95rem}}
.card{{background:#fff;border:1px solid {LINE};border-radius:12px;padding:16px 18px;color:{NAVY};height:132px;box-sizing:border-box;margin-bottom:12px;box-shadow:0 1px 3px rgba(0,0,0,.05);display:flex;flex-direction:column;justify-content:space-between}}
.card .l{{font-size:.78rem;text-transform:uppercase;letter-spacing:.05em;color:{SLATE};font-weight:600;display:flex;align-items:center;gap:8px}}
.card .l:before{{content:"";width:9px;height:9px;border-radius:50%;background:var(--c)}}
.card .v{{font-size:2.1rem;font-weight:700;line-height:1.1;color:{NAVY}}} .card .h{{font-size:.84rem;color:{SLATE};min-height:1.1em}}
.box{{border:1px solid {LINE};border-left:5px solid;border-radius:10px;padding:12px 16px;margin:6px 0 14px;background:{SOFT};color:{NAVY}}}
.badge{{display:inline-block;padding:3px 12px;border-radius:999px;color:#fff;font-size:.82rem;font-weight:600;margin-right:6px}}
.step{{border-radius:12px;padding:14px;background:#fff;border:1px solid {LINE};height:168px;box-sizing:border-box;color:{NAVY};margin-bottom:10px;box-shadow:0 1px 3px rgba(0,0,0,.05)}}
.step b{{display:block;margin:8px 0 4px}} .step small{{color:{SLATE};line-height:1.35;display:block}}
.step.todo{{opacity:.55}} .step.done{{background:#EAF5EE;border-color:{TEAL}}} .step.failed{{border-color:{RED};background:#FFF0F1}} .step.waiting{{border-color:{RED};background:#FFF5F6}}
.step.running{{border-color:{RED};animation:aegis-pulse 1.2s ease-in-out infinite}}
.step .stat{{display:block;margin-top:6px;font-size:.82rem;font-weight:700}}
@keyframes aegis-pulse{{0%,100%{{box-shadow:0 0 0 0 rgba(233,4,30,.30)}}50%{{box-shadow:0 0 0 7px rgba(233,4,30,.08)}}}}
[data-testid="stSidebar"]{{border-right:1px solid {LINE}}}
[data-testid="stSidebar"] [data-testid="stBaseButton-primary"]{{background:{RED};border-color:{RED};color:#fff;justify-content:flex-start}}
[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"]{{background:#fff;border-color:{LINE};color:{NAVY};justify-content:flex-start}}
[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"]:hover{{border-color:{RED};color:{RED}}}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"]{{color:{SLATE};font-weight:700;letter-spacing:.06em;margin-top:8px}}
button[data-baseweb="tab"]{{font-weight:600}}
[data-testid="stDataFrame"]{{border:1px solid {LINE};border-radius:10px;overflow:hidden}}
.num{{display:inline-flex;width:30px;height:30px;border-radius:50%;align-items:center;justify-content:center;color:#fff;font-weight:700}}
</style>""", unsafe_allow_html=True)


def hero(title, subtitle):
    st.markdown(f'<div class="hero"><h1>{escape(title)}</h1><p>{escape(subtitle)}</p></div>', unsafe_allow_html=True)


def card(col, label, value, help_text, color):
    col.markdown(f'<div class="card" style="--c:{color}"><div class="l">{escape(str(label))}</div>'
                 f'<div class="v">{escape(str(value))}</div><div class="h">{escape(str(help_text))}</div></div>', unsafe_allow_html=True)


def box(title, text, color=INDIGO, where=st):
    where.markdown(f'<div class="box" style="border-color:{color}"><b style="color:{color}">{escape(title)}</b><br>{escape(text)}</div>',
                   unsafe_allow_html=True)


def badge(text, color):
    return f'<span class="badge" style="background:{color}">{escape(str(text))}</span>'


def _label(key, labels):
    if labels and key in labels:
        return T(*labels[key]) if isinstance(labels[key], tuple) else labels[key]
    return str(key).replace("_", " ").capitalize()


def _value(v, labels=None):
    if v is None or v == "":
        return "-"
    if isinstance(v, bool):
        return T("Oui", "Yes", 'Da') if v else T("Non", "No", 'Nu')
    if isinstance(v, float):
        return f"{v:g}"
    if isinstance(v, dict):
        return " · ".join(f"{_label(k, labels)} : {_value(x)}" for k, x in v.items()) or "-"
    if isinstance(v, (list, tuple)):
        if not v:
            return "-"
        return "; ".join(_value(x) for x in v) if isinstance(v[0], dict) else ", ".join(str(x) for x in v)
    return str(v)


def kv_table(data: dict, labels: dict | None = None, where=st) -> None:
    """A dict shown as a plain two-column table (field, value) instead of raw code or JSON.

    `labels` maps a key to a French/English pair (or a fixed string) for its row label; any key
    without an entry gets its name humanised (underscores to spaces, capitalised).
    """
    rows = [{T("Champ", "Field", 'Câmp'): _label(k, labels), T("Valeur", "Value", 'Valoare'): _value(v, labels)} for k, v in data.items()]
    where.dataframe(rows, hide_index=True, width="stretch",
                     column_config={T("Champ", "Field", 'Câmp'): st.column_config.Column(width="small")})


STATE_COLORS = {"running": ROSE, "done": TEAL, "failed": ROSE, "waiting": ROSE}


def steps(states=None, where=st):
    """The six stages as cards. With `states` ({1: "done", 2: "running", ...}) each card shows where the run is:
    stages not started yet are dimmed, the one in progress pulses, finished ones are ticked.

    Red and black are the resting colours (nothing proven yet); the pale green only appears once a
    stage is actually confirmed done, never as decoration."""
    items = [
        (T("Chargement", "Load", 'Încărcare'), T("Lire le fichier et noter son empreinte.", "Read the file and record its fingerprint.", 'Citiți fișierul și notați-i amprenta.'), INDIGO),
        (T("Qualité", "Quality", 'Calitate'), T("Trous, doublons, valeurs impossibles.", "Gaps, duplicates, impossible values.", 'Goluri, duplicate, valori imposibile.'), ROSE),
        (T("Détection", "Detect", 'Detectare'), T("Repérer les mouvements inhabituels.", "Spot unusual movements.", 'Identificați mișcările neobișnuite.'), INDIGO),
        (T("Explication", "Explain", 'Explicație'), T("Dire pourquoi, en 80 mots maximum.", "Say why, in 80 words or less.", 'Explicați de ce, în cel mult 80 de cuvinte.'), ROSE),
        (T("Revue humaine", "Human review", 'Revizuire umană'), T("Une personne décide et justifie.", "A person decides and gives a reason.", 'O persoană decide și motivează.'), INDIGO),
        (T("Preuves", "Evidence", 'Probe'), T("Tout est conservé et vérifiable.", "Everything is kept and verifiable.", 'Totul este păstrat și verificabil.'), ROSE),
    ]
    labels = {"running": T("En cours…", "In progress…", 'În curs…'), "done": T("Terminé", "Done", 'Finalizat'), "failed": T("Échec", "Failed", 'Eșec'),
              "waiting": T("À vous : décider sur les alertes", "Your turn: decide on the alerts", 'Rândul dvs.: decideți asupra alertelor')}
    for i, (col, (name, text, color)) in enumerate(zip(where.columns(6), items), 1):
        state = (states or {}).get(i, "todo") if states is not None else ""
        mark = "✓" if state == "done" else ("!" if state == "failed" else str(i))
        status = (f'<span class="stat" style="color:{STATE_COLORS[state]}">{escape(labels[state])}</span>' if state in labels else "")
        num_color = TEAL if state == "done" else (ROSE if state in ("running", "waiting", "failed") else color)
        col.markdown(f'<div class="step {state}"><span class="num" style="background:{num_color}">{mark}</span>'
                     f'<b>{escape(name)}</b><small>{escape(text)}</small>{status}</div>', unsafe_allow_html=True)


def plot(fig, height=360):
    fig.update_layout(height=height, margin={"l": 0, "r": 0, "t": 12, "b": 0}, colorway=PALETTE,
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="#FFFFFF", font={"color": NAVY}, legend_title_text="",
                      xaxis={"gridcolor": "#EDEDED", "linecolor": LINE}, yaxis={"gridcolor": "#EDEDED", "linecolor": LINE})
    return fig
