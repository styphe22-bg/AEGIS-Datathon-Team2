# Module de preuves AEGIS (étape 6)

Auteur : Basma. Rend chaque run auditable : manifeste SHA-256, taux de complétude
contre la checklist de l'annexe B, alertes d'écart de preuve (AN08), rapport HTML
et rejeu d'un run.

## Fichiers

| Fichier | Rôle |
|---|---|
| `src/aegis/evidence.py` | Manifeste SHA-256, vérification d'intégrité, complétude, paquet de preuves versionné |
| `src/aegis/report.py` | Rapport HTML lisible (appelé automatiquement) |
| `src/aegis/replay.py` | Rejoue un run et compare les alertes (identifiants, rang, motif, score) |
| `config/evidence_checklist.yaml` | Checklist de l'annexe B, champs §5.2 et §5.3, bloquants §7.2 (version 1.0.0) |
| `tests/test_evidence.py` | 14 tests pytest, dont le retrait d'un fichier de preuve qui doit lever AN08 |
| `tests/fake_run.py` | Faux run.py qui écrit un dossier de run au bon format : modèle pour run.py |
| `docs/examples/evidence_run_exemple/` | Un run complet généré, avec son rapport (`evidence/report_v1.html`) |

Dépendances : Python 3.10+, `pyyaml`, `pytest`. La checklist utilisée par défaut est
`config/evidence_checklist.yaml` ; la variable `AEGIS_EVIDENCE_CHECKLIST` permet d'en
désigner une autre.

## Brancher le module dans run.py

```python
from aegis.evidence import build_evidence, capture_environment

capture_environment(run_dir)          # au DÉBUT du run (versions des paquets)
# ... étapes 1 à 5 ...
result = build_evidence(run_dir)      # étape 6, à la fin
print(result["percent"], result["status"], result["acceptance_blocked"])
```

En ligne de commande, depuis la racine du dépôt :

```bash
export PYTHONPATH=src                  # Windows PowerShell : $env:PYTHONPATH="src"
python -m aegis.evidence build  runs/RUN-001
python -m aegis.evidence verify runs/RUN-001
python -m aegis.replay runs/RUN-001 --command "python run.py --input {input} --config {config} --controls {controls} --seed {seed} --run-id {run_id} --out {out_dir}"
python -m pytest -q
```

## Dossier de run attendu (à valider avec l'équipe)

```
runs/<run_id>/
  run.json              run_id, started_at, ended_at, started_by, dataset_role, random_seed, command
  input/source.json     source_url, download_date, source_file_name, source_sha256,
                        dataset_file, dataset_sha256, schema_version, structure_checks
  input/<jeu>.csv       copie du jeu utilisé (reference.csv ou test.csv)
  config/config.yaml    controls_version, thresholds, countries, series
  config/controls.yaml  copie du catalogue de contrôles (Emira)
  model.json            code_version, methods[ {method_id, name, version, settings,
                        training_period, uses_random, random_seed} ]
  logs/steps.jsonl      une ligne par étape : step (load, quality, detect, explain, review),
                        status, started_at, ended_at, row_count, warnings, failures
  quality/checks.json   checks[ {control_id, name, status, severity, affected_count} ]
  alerts.json           {"alerts": [...]} ou liste, champs communs de l'équipe
  reviews.jsonl         écran de Colombe, une ligne par décision (ajout seul)
```

Le module ajoute : `environment.json`, `replay_instructions.md`, `manifest.json`
et `evidence/` (manifest, completeness, evidence_gap_alerts, summary, report, en `_vN`).
Si un nom change, modifiez seulement la section `files` de `config/evidence_checklist.yaml`.

**Pour Colombe (reviews.jsonl)** : `alert_id`, `status` (New, Confirmed anomaly,
Expected movement, False positive, Deferred), `reviewer_id`, `decided_at`, `reason`,
plus `action` (Confirmed anomaly), `feedback_label` (False positive), `info_needed`,
`follow_up_owner`, `target_review_date` (Deferred). Les noms `reviewer`, `motif`,
`decision_time` sont aussi acceptés.

**Pour Leo** : l'`alert_id` ne doit pas contenir de date ni d'aléatoire, sinon le rejeu
ne retrouve pas les mêmes identifiants. S'il contient l'identifiant du run, `replay.py`
le neutralise avant de comparer.

## Règles appliquées (brief)

- Complétude = 100 × éléments complets ÷ éléments applicables, poids égal, un élément
  par champ et par alerte (annexe B.1). Un zéro compte comme une valeur.
- Exclusions enregistrées avec leur raison : champs de décision d'une alerte encore
  New, graine d'une méthode sans aléatoire, valeur d'une période manquante,
  comparaison de rejeu sur un run original.
- Paquet **incomplet** dès qu'un élément manque, même au-dessus de 95 %.
- **Acceptation bloquée** si données d'entrée, paramètres, versions logicielles ou
  index des fichiers manquent (§7.2), quel que soit le pourcentage.
- Rien n'est écrasé : chaque `build` crée une version `_vN` ; `manifest.json` pointe
  vers la dernière (annexe B.2).
- Rejeu : refuse de rejouer si l'original a changé depuis son manifeste ; tolérance
  sur les scores 1e-9 en absolu (méthodes déterministes à graine fixée).

## Hypothèses à confirmer

1. Les noms et l'emplacement des fichiers du run (à caler avec Stephen).
2. La date de création d'un fichier est sa date de dernière écriture (fiable car
   les fichiers ne sont jamais réécrits).
3. Les champs de revue obligatoires par statut suivent le tableau 8 du brief ;
   `action` n'est exigé que pour Confirmed anomaly.
4. L'étape 6 (preuves) n'est pas exigée dans `steps.jsonl`, puisqu'elle s'exécute
   pendant le contrôle.
5. Au moins 3 méthodes déclarées dans `model.json` (§5.1).
