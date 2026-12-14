# Note de livraison — Moteur de détection AEGIS V1.2 (AN04 changement durable)

- **Auteur :** Leonel TAGNE KAMGHEM (Leo), responsable du moteur de détection
- **Date :** 14 décembre 2026
- **Statut :** version de travail, testée sur données **synthétiques uniquement**. Pas de commit ni de push.
- **Légende :** [V] vérifié par exécution · [À] à valider (équipe ou données BIS)

## 1. Ce qui change par rapport à la V1.1
| | V1.1 | V1.2 |
|---|---|---|
| `detect.py` (AN01–AN03) | inchangé | **inchangé** (SHA-256 `d89b624b…`) [V] |
| `detect_ml.py` (ML01) | présent | **inchangé** (SHA-256 `d64c8537…`) [V] |
| `detect_cusum.py` | — | **nouveau** : alerte `AN04`, contrôle `DT-01`, motif `PERSISTENT_SHIFT` |
| Dépendances de AN04 | — | pandas et numpy seulement (pas de scikit-learn) |
| Tests | 43 | **72** (35 V1.0 + 8 ML + 29 AN04) [V] |
| Nouveaux fichiers | — | `docs/CUSUM_DETECTOR.md`, `data/make_synthetic_shift.py`, `data/synthetic_shift_test.csv`, `tests/test_detect_cusum.py`, cette note |
| Fichiers modifiés | — | `config/detection_config.json` (bloc `cusum`), `requirements.txt` (commentaires), `README.md` (en-tête), `INTEGRATION_GUIDE.md` (section 9) |

## 2. Méthode en bref
CUSUM bilatéral (Page) sur les variations trimestrielles standardisées (médiane et MAD robustes, comme AN03), référence figée pendant l'excursion. Le décalage est « durable » si l'écart cumulé de niveau reste au moins à 50 % de son maximum pendant au moins 2 trimestres. Sévérité High à partir de 4 trimestres. Détail : `docs/CUSUM_DETECTOR.md`.

## 3. Résultats réellement mesurés
**Tests [V]** : 72 passés, 0 échec, 0 ignoré (Python 3.13.18, pandas 3.1.2, numpy 2.5.5, scikit-learn 1.10.0, pytest 9.2.0). Dans un environnement sans scikit-learn : 63 passés, 2 ignorés (les tests ML), 0 échec : AN04 fonctionne sans scikit-learn.

**Série synthétique avec décalage de 4 trimestres [V]** (`data/synthetic_shift_test.csv`, 10 alertes : AN03 8, AN04 2) :
| Injection (connue du générateur et des tests seulement) | Résultat AN04 |
|---|---|
| CREDIT_FR +20 % du 2019-Q1 au 2019-Q4 | alerte 2019-Q1, hausse, durée 4, +19,8 %, High |
| RATIO_DE −25 % du 2021-Q2 au 2022-Q1 | alerte 2021-Q2, baisse, durée 4, −24,49 points, High |
| RATIO_FR +8 points sur 2020-Q3 seulement (témoin) | **aucune** alerte AN04 ; alerte AN03 uniquement |

Les deux alertes AN04 sont liées aux alertes AN03 du premier et du dernier trimestre (`linked_an03_alert_ids`) : c'est le même événement vu deux fois, ce qui est voulu.

**Non-régression [V]** : sur les données de la V1.0 (`synthetic_test.csv`), 0 alerte AN04 et un `alerts.json` identique octet pour octet à celui de la V1.0 (SHA-256 `c631c784…`).

**Simulation avec le moteur réel [V]** (400 séries par type, décalages de 15 à 30 % sur 4 trimestres à des positions aléatoires) : détection 100 % (crédit et ratio), durée exactement 4 dans 100 % des cas, fausses alertes sur séries propres 0,5 % (crédit) et 0 % (ratio), pic d'un seul trimestre signalé en AN04 : 0 %, saut permanent détecté : 100 %.

**Sensibilité [V]** (200 séries par cas, 4 trimestres décalés) : 1 % → 0 %, 2 % → 7–8 %, 3 % → 30–33 %, 5 % → 83–91 %, 8 % et plus → 100 %. Le détecteur vise les **grands** décalages, comme ceux du brief (15–30 %).

**Reproductibilité [V]** : deux exécutions donnent le même `alerts.json` (SHA-256 `6869e1ee…`). Le détecteur n'utilise aucun aléa.

## 4. Limites à connaître
1. **Données synthétiques seulement.** Les paramètres (k = 2, h = 8, historique minimal 12) ont été choisis sur des séries simulées propres, pas sur les données BIS, et sans le registre des erreurs injectées. [À] à revérifier sur `data/reference.csv` d'Imene.
2. **Alerte rétrospective** : elle est datée au premier trimestre décalé, mais produite une fois le décalage terminé ou après `min_duration` trimestres.
3. **Un trimestre manquant coupe la série** en tronçons analysés séparément ; un décalage à cheval sur un trou peut être manqué ou scindé.
4. **Faux positifs AN03 hérités** : sur le jeu de décalages, 3 alertes AN03 Medium sur CREDIT_FR (2021-Q3, 2022-Q2, 2024-Q1, scores 3,9 à 4,3, juste au-dessus du seuil 3,5) ne correspondent à aucune injection. Comportement d'AN03 déjà connu, non modifié.
5. **Dérive lente du rythme de croissance** : le CUSUM l'accumule, mais ce cas n'a pas été testé.
6. **Durée « fixée »** du brief : 4 trimestres retenus pour High, par hypothèse. [À] à confirmer.
7. AN04 couvre la famille « changements dans le temps » du brief, mais pas les autres types du catalogue (AN05 à AN08) ni l'ensemble des exigences finales du Datathon.
8. Une alerte reste une suggestion pour revue humaine, jamais une erreur avérée.

## 5. À faire par l'équipe
| Qui | Action |
|---|---|
| Emira | confirmer `AN04` / `DT-01` / `PERSISTENT_SHIFT` dans `controls.yaml` et ajouter un gabarit d'explication (faits disponibles : `INTEGRATION_GUIDE.md` §9.4) |
| Stephen | décider s'il passe à la V1.2 : une ligne d'import dans `run.py` (`INTEGRATION_GUIDE.md` §9.1). `run.py` n'est pas modifié par ce paquet |
| Basma | ajouter les nouveaux fichiers au manifeste |
| Imene | fournir `data/reference.csv` pour valider k, h sur les données BIS |
| Leo | choisir avec l'équipe la durée « fixée » et décider si AN04 est activé par défaut |

## 6. Respect des consignes
Aucun commit, aucun push. Aucun fichier d'un autre membre modifié (`run.py`, `explain.py`, `controls.yaml`, `app.py`, `evidence.py`, `checklist.yaml` non touchés). Dossiers V1.0 et V1.1 non modifiés. Registre des erreurs injectées non utilisé : les injections du jeu synthétique ne sont connues que du générateur et des tests. Données BIS de référence non modifiées. Aucune correction automatique des anomalies.
