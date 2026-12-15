# Partie preuves, version 2 : ce qui va où

Fait à partir de `main` au commit fd5b656 (14/12). Sur une copie de `main` avec ces fichiers,
**101 tests passent** (les 90 d'avant et 11 nouveaux). Rien n'a été poussé.

Pour téléverser, copie le contenu de ce dossier à la racine du dépôt, sauf ce fichier
`A_LIRE.md`, sur une branche, par exemple `basma-preuves-v2`, puis ouvre une pull request.
Les dossiers sont déjà rangés comme dans le dépôt.

## Fichiers

| Fichier | Nouveau ou modifié | Ce qui change |
|---|---|---|
| `src/aegis/evidence.py` | modifié | Messages en anglais ; durée de conservation lue dans la config et écrite dans chaque manifeste ; run arrêté ou en échec marqué incomplet (`RUN.outcome`) ; alertes AN08 avec rang et indicateur « bloque l'acceptation », aussi dans `completeness` pour l'application ; `list_expired_runs()` liste les runs expirés sans rien supprimer |
| `src/aegis/report.py` | modifié | Rapport en anglais, avec une section conservation, un tableau AN08 et un bandeau quand le run n'a pas abouti. Les deux couleurs choisies par l'équipe sont gardées |
| `src/aegis/replay.py` | modifié | Messages en anglais ; tolérance lue dans le contrôle EV-04 du catalogue (1e-6) et écrite dans la comparaison avec sa source |
| `src/aegis/pipeline.py` | modifié, **fichier de Stephen** | Construit les preuves même quand un run s'arrête ou échoue. Voir plus bas |
| `config/evidence_policy.yaml` | nouveau | `retention_years: 5`, **proposé, à valider** |
| `config/evidence_checklist.yaml` | modifié | Version 1.1.0, raisons et commentaires en anglais |
| `docs/evidence.md` | remplacé | Doc en anglais : ce qui est gardé, combien de temps, comment rejouer, ce qui reste ouvert |
| `docs/examples/evidence_run_exemple/` | regénéré | Run d'exemple en anglais. Téléverse **tout** le dossier, car le manifeste contient les empreintes de tous ses fichiers |
| `scripts/demo_tamper.py` | nouveau | Démo d'échec pour le jury |
| `scripts/make_evidence_reports.py` | nouveau | Produit les deux rapports du rendu (référence et test) |
| `tests/test_evidence_v2.py` | nouveau | 11 tests pour tout ce qui précède |

## Ce que chacun doit faire

**Stephen (pipeline.py).** Le changement est prêt dans `src/aegis/pipeline.py`, à relire. Le
diff seul est dans `pipeline_stephen.patch`. Il fait deux choses :
1. Quand le chargement échoue, appeler `_close_evidence(out)` juste avant `raise RunStopped(...)`.
2. Entourer les étapes 2 à 4 (qualité, détection, explication) d'un `try/except`. En cas
   d'erreur : noter l'étape en échec dans le journal, écrire `run.json` avec le statut
   `failed at <étape>`, construire les preuves, puis lever `RunStopped`. L'application
   affiche donc l'erreur comme avant.

**Imene (app.py, page Evidence).** Afficher les alertes AN08 avec leur gravité, sous les
cartes. Les données sont déjà dans `run["completeness"]` :

```python
gaps = comp.get("evidence_gap_alerts", [])
if gaps:
    st.subheader(T("Preuves manquantes (AN08)", "Evidence gaps (AN08)"))
    table(pd.DataFrame(gaps)[["rank", "alert_id", "severity", "acceptance_blocker",
                              "missing_count", "missing_items", "explanation"]])
if comp.get("run_outcome", {}).get("failed"):
    st.error(T("Le run ne s'est pas terminé : ", "The run did not finish: ") + str(comp["run_outcome"]["status"]))
ret = comp.get("retention", {})
st.caption(f"Retention: {ret.get('retention_years')} years, until {ret.get('retain_until')} ({ret.get('decision_status')})")
```

**Emira.** La tolérance de rejeu vient maintenant de son contrôle EV-04
(`score_tolerance: 1.0e-06`). La décision OD-01 peut passer à « decided : 1e-6 », car
les scores sont arrondis à 4 décimales et les méthodes sont déterministes. Un test vérifie
que le code et le catalogue gardent la même valeur.

**Colombe.** Rien à coder. Quand les données BIS de l'équipe sont prêtes, lancer :
`python scripts/make_evidence_reports.py --reference <reference.csv> --test <test.csv>`,
puis téléverser `docs/evidence_reports/`.

## Ce qui attend les données BIS

Les deux rapports finaux, sur la référence et sur le test, doivent être produits avec les
données de Colombe. Le script fonctionne déjà : sur les données du prototype, la référence
et le test atteignent tous deux 100 % (complet). Ces résultats ne sont pas à rendre tels quels.

## À valider en équipe

- La durée de conservation de 5 ans, à confirmer avec SG GSC.
- Le format de la démo : le brief dit 12 minutes de démo et 8 de questions, le plan dit 15 et 5.
