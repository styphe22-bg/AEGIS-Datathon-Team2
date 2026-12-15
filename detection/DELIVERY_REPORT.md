# Rapport de livraison — Moteur de détection AEGIS V1.0

| | |
|---|---|
| Projet | AEGIS — Datathon MBA ESG × Société Générale Global Solution Centre |
| Composant | Moteur de détection (étape 3 « Detect »), `detect.py` |
| Auteur | Leonel TAGNE KAMGHEM (Leo) |
| Destinataire | Stephen (intégration et orchestration) |
| Date de livraison | 14 décembre 2026 |
| Version | V1.0 (`ENGINE_VERSION = 1.0.0`) |

Légende : **[V]** = vérifié par une exécution réelle · **[H]** = hypothèse · **[À]** = reste à contrôler.

## 1. Périmètre fonctionnel

- **Couvert :** AN01 (périodes manquantes, DQ-01), AN02 (doublons, DQ-02) et AN03 (pics et chutes statistiques, DT-01).
- **Non couvert :**
  - les anomalies AN04 à AN08 ;
  - les explications en 80 mots, la revue humaine et le pack de preuves (modules d'Emira, de Colombe et de Basma) ;
  - les tests sur données BIS.

Ce moteur ne couvre **pas** toutes les exigences finales du Datathon. La section 5.1 du brief demande au moins 3 méthodes, dont une à base de règles. AN01 et AN02 sont des règles, AN03 est une méthode statistique univariée : l'exigence est donc couverte. En revanche, les méthodes multivariées et de changement durable restent à ajouter.

## 2. Méthodes

| Type | Méthode | Paramètres (sources) |
|---|---|---|
| AN01 | Calendrier trimestriel attendu comparé aux périodes observées, série par série. La période absente et la valeur vide sont distinguées | bornes 2014-Q1 / 2024-Q4 dans la config de démo [H] |
| AN02 | Groupement par clé métier ; une alerte par groupe. Les doublons identiques sont conservés une seule fois ; les contradictoires sont exclus des statistiques | sévérité High (annexe A.1 du brief) |
| AN03 | Score robuste médiane/MAD (× 1.4826) sur les variations trimestrielles consécutives (log pour le crédit, points de pourcentage pour les ratios), calculé uniquement sur le passé | fenêtre 20, historique minimum 8, seuil 3.5, High ≥ 6 : valeurs du prototype v1.8 [H] |

Écarts volontaires par rapport au prototype v1.8 :
- les ratios sont traités en points de pourcentage, et non en variation log ;
- un MAD nul est enregistré comme observation non évaluable, au lieu d'être ignoré sans trace ;
- les doublons contradictoires sont exclus des statistiques.

## 3. Tests réellement exécutés [V]

| Environnement | Résultat |
|---|---|
| Python 3.13.18, pandas 3.0.5, numpy 2.5.3, pytest 9.1.1 | 35 réussis, 0 échoué, 0 ignoré |
| Python 3.13.18, pandas 3.1.2, numpy 2.5.5, pytest 9.2.0 (versions de Leo) | 35 réussis, 0 échoué, 0 ignoré |
| Exécution locale de Leo sous VS Code (Windows) | 35/35 en 4,61 s (déclaré par Leo, non rejoué ici) |

Les deux environnements ont été rejoués depuis le dossier de livraison.

Les 35 tests couvrent :
- **AN01 :** série complète, période manquante au début, au milieu et à la fin, début légitime plus tardif, valeur vide ;
- **AN02 :** doublon identique, contradictoire, triple, et absence de doublon entre séries différentes ;
- **AN03 :** pic, chute, série normale, taux de faux positifs sur bruit, formule du score recalculée à la main, série constante, MAD nul (avec et sans plancher), historique insuffisant, valeurs nulles et négatives, données non triées, NaN et inf, période invalide, périodes non consécutives, absence de fuite de données futures ;
- **Global :** reproductibilité, unicité des identifiants, non-modification de la source, JSON valide, classement déterministe, mapping de colonnes, détection des anomalies synthétiques.

## 4. Alertes générées [V]

Commande exécutée :

```bash
python detect.py --input data/synthetic_test.csv --output alerts.json --run-id RUN-DEMO-001 --config config/detection_config.json --report detection_report.json
```

Résultat : **9 alertes (AN01 = 3, AN02 = 2, AN03 = 4), 41 observations non évaluables.**

| Rang | Alerte | Sévérité | Score | Correspond à une injection ? |
|---|---|---|---|---|
| 1 | AN01 RATIO_DE 2024-Q4, période absente, dernière période requise | High | 1 | Oui |
| 2 | AN02 CREDIT_DE 2018-Q3, doublon identique | High | 2 | Oui |
| 3 | AN02 RATIO_FR 2017-Q1, doublon contradictoire | High | 2 | Oui |
| 4 | AN03 CREDIT_DE 2022-Q2, pic | High | 46.47 | Oui (× 1.15) |
| 5 | AN03 RATIO_FR 2021-Q3, chute | High | 14.88 | Oui (− 6 pp) |
| 6 | AN03 CREDIT_DE 2016-Q3, « drop » | High | 6.75 | **Non, faux positif** |
| 7 | AN01 CREDIT_FR 2019-Q2, période absente au milieu | Medium | 1 | Oui |
| 8 | AN01 RATIO_DE 2016-Q2, valeur vide | Medium | 1 | Oui |
| 9 | AN03 RATIO_FR 2024-Q3, pic | Medium | 3.64 | **Non, faux positif** |

Bilan : **7 anomalies injectées sur 7 détectées. 7 alertes sur 9 correspondent à une injection, et 2 sont des alertes supplémentaires.**

### Écart entre 8 et 9 alertes [V]

L'exécution locale de Leo a donné 8 alertes, dont 2 AN01. Je l'ai reproduite exactement en lançant le moteur **sans `--config`**.

Sans `expected_end`, la fin attendue de chaque série est sa dernière période observée. La disparition de RATIO_DE 2024-Q4 devient alors invisible : c'est l'anomalie injectée qui manque dans ce cas. Ce n'est pas un défaut du code mais la limitation documentée. **La configuration documentée doit toujours être passée.**

## 5. Pourquoi AN03 produit 4 alertes pour 2 anomalies injectées [V]

1. **Les deux anomalies injectées sont détectées, chacune en une seule alerte.** Un pic ponctuel crée deux variations anormales : la montée, puis le retour au trimestre suivant.
   - CREDIT_DE : 2022-Q2 (+0.148 en log) puis 2022-Q3 (−0.128, score −47.9).
   - RATIO_FR : 2021-Q3 (−5.39 pp) puis 2021-Q4 (+5.71 pp, score +14.5).

   Le paramètre `merge_reversals` rattache chaque retour à l'alerte initiale, dans `factors.reversal_next_period`. Sans ce regroupement, on aurait 6 alertes AN03.
2. **Les deux alertes supplémentaires ne sont pas des retours à la normale** : leur `reversal_next_period` vaut `null`, et aucune n'est voisine d'une injection. Ce sont des **faux positifs statistiques** sur le bruit aléatoire des données synthétiques.
   - **CREDIT_DE 2016-Q3.** La croissance est de +0.30 %, contre une médiane de +1.21 %. Le MAD est très faible (0.092 %), calculé sur seulement 9 variations (2014-Q2 à 2016-Q2). La valeur augmente (3199.74 → 3209.23) : « drop » signifie ici « croissance bien plus faible que d'habitude ». Cause : historique court et dispersion sous-estimée.
   - **RATIO_FR 2024-Q3.** La variation est de +0.93 pp, contre une médiane de +0.12 et un MAD de 0.15 : score de 3.64, à peine au-dessus du seuil de 3.5. C'est une queue de distribution du bruit gaussien.

Ces alertes n'ont **pas** été supprimées. Le moteur ne lit pas le registre des injections, et seul un relecteur peut les qualifier (faux positif ou mouvement attendu).

## 6. Observations non évaluables (41) [V]

| Motif | Nombre | Détail |
|---|---|---|
| `insufficient_history` | 32 | les 8 premières variations de chacune des 4 séries ont moins de 8 variations antérieures |
| `previous_period_unavailable_non_consecutive` | 6 | 2014-Q1 des 4 séries (première période, sans trimestre précédent) ; CREDIT_FR 2019-Q3 (2019-Q2 absent) ; RATIO_DE 2016-Q3 (2016-Q2 vide) |
| `missing_or_non_finite_value` | 1 | RATIO_DE 2016-Q2 (valeur vide) |
| `excluded_contradictory_duplicate` | 1 | RATIO_FR 2017-Q1 |
| `previous_period_excluded_contradictory_duplicate` | 1 | RATIO_FR 2017-Q2 |

Remarque : pour la première période d'une série, le motif `previous_period_unavailable_non_consecutive` est exact mais imprécis. Un libellé dédié du type `series_start` serait plus clair. Je n'ai pas fait cette modification, car elle changerait la sortie juste avant la livraison. Elle est proposée pour la V1.1.

## 7. Reproductibilité et intégrité [V]

| Contrôle | Résultat |
|---|---|
| SHA-256 de `synthetic_test.csv` régénéré (2 environnements) | `344fe4d7404dd0f75ffbd8bd3df51ed765482d50306f19a3a08d6d49499fef48`, identique |
| SHA-256 de `alerts.json` (RUN-DEMO-001, 2 environnements, exécutions répétées) | `c631c784f475b18a9ac3ec03dfbe6e6ea992f635e1297b0458fa21a6e6a1b0cd`, identique |
| `detect.py` du package comparé à l'original | même SHA-256 `d89b624b…`, code non modifié |
| Validité des JSON | `alerts.json`, `detection_report.json` et `config/detection_config.json` chargés avec `json.load` ; NaN et infini interdits à l'écriture |
| Config utilisée et paramètres du rapport | window 20, min_history 8, threshold 3.5, high_from 6.0, transform ratio=diff, bornes 2014-Q1 / 2024-Q4 : identiques |
| Chemins absolus | aucun dans le package (recherche de `C:\`, `/home/`, `/Users/`, `/mnt/`, `/tmp/`) ; le rapport contient `data/synthetic_test.csv` et `alerts.json` |
| Dépendance au registre des erreurs | aucune : `detect.py` lit uniquement le CSV d'entrée et la config ; aucun registre dans le package |
| Fonctionnement hors du dossier original | intégration Python testée depuis un autre dossier, avec un dossier par run |

Le SHA-256 de `detection_report.json` change selon l'environnement, parce que le fichier enregistre les versions des bibliothèques. C'est attendu. Les alertes, elles, sont identiques.

## 8. Limitations techniques

- AN04 à AN08 ne sont pas implémentées.
- Il y a des faux positifs statistiques quand l'historique est court et le bruit faible (voir section 5).
- Une dernière période manquante n'est détectée que si `expected_end` est configuré.
- La fenêtre est comptée en variations valides, et non en trimestres calendaires (comme dans le prototype).
- Un changement durable de niveau (AN04) produit une seule alerte AN03, à son début.
- Le regroupement des retours regarde un trimestre en avant. Cela ne concerne que le regroupement des alertes, jamais le calcul des scores.
- `direction` est relative à la variation habituelle, pas au signe de la variation du niveau.

## 9. Risques résiduels

- **Calibration [À] :** les seuils viennent du prototype et ne sont pas encore calibrés sur les données BIS.
- **Format d'entrée [À] :** le format final de `reference.csv` n'est pas encore connu. Le mapping des colonnes devra être ajusté.
- **Configuration :** le risque d'oubli est réel. Sans `--config`, une anomalie de fin de série est manquée.
- **Chemins :** si le CLI reçoit un chemin absolu, celui-ci est enregistré dans le rapport.

## 10. À valider avec les données BIS [À]

- **Volume et faux positifs :** nombre d'alertes AN03 sur le jeu de référence non modifié, et part des chocs économiques réels (par exemple 2020).
- **Bornes de période :** bornes attendues par série et dates de début légitimes.
- **Mesures :** valeurs de `measure` et choix log ou pp pour chaque mesure BIS.
- **Méthode d'évaluation :** taux de détection et part des alertes qui correspondent à une erreur injectée, selon le protocole de la section 3.2 du brief, avec le registre consulté seulement après la détection.

## 11. Recommandations pour les prochaines versions

1. Faire tourner le moteur sur `reference.csv` et sur le jeu de test d'Imene, puis calibrer les seuils par série ou par mesure.
2. Ajouter AN04 (changement durable, par CUSUM ou PELT) et AN05 (série figée).
3. Ajouter un motif `series_start` pour la première période d'une série, et un champ `change_sign` explicite pour AN03.
4. Rendre `--config` obligatoire dans le CLI, ou avertir quand `expected_end` est absent.
5. Écrire dans le rapport des chemins relatifs au dossier du run.
