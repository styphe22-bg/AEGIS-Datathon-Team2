# Méthodes de détection AEGIS (fiche d'une page)

Toutes les méthodes tournent à chaque exécution (`src/aegis/detect_all.py`). Réglages : bloc `detection:` de `config/profile.yaml` (version du réglage écrite dans chaque alerte : `config_version`).

| # | Méthode | Ce qu'elle repère | Code d'alerte |
|---|---|---|---|
| M1 | Règles prédéfinies | trimestre ou valeur manquante, doublon, valeur répétée, valeur hors limites | AN01, AN02, AN05, VAL |
| M2 | Cohérence crédit / ratio | crédit et ratio qui impliquent un PIB incohérent (tolérance 6 %) | AN07 |
| M3 | Médiane / MAD | variation trimestrielle très éloignée de l'historique (seuil 3,5), robuste aux valeurs extrêmes | AN03, AN04 |
| M4 | Comparaison entre pays | pays dont la variation diffère de celle des autres | AN06 |
| M5 | CUSUM | changement de niveau durable (2 trimestres ou plus) que la MAD peut manquer | AN09 |
| M6 | Isolation Forest | mouvement atypique (taille du changement, changement précédent, volatilité), appris sans étiquette, recalculé trimestre par trimestre sans voir le futur | ML01 |
| M7 | Moyenne glissante | valeur à plus de 15 % de la moyenne des 8 trimestres précédents (contrôle générique, valable pour d'autres données) | AN10 |

## Ce que fait la fusion
- Une même trouvaille faite par deux implémentations donne **une seule alerte** (`confirmed_by` liste les méthodes).
- `n_methods` : nombre de méthodes différentes qui signalent le même endroit. Plus il est grand, plus l'alerte est solide.
- `impact` : taille du mouvement en % (ou points) pour trier par matérialité. Alertes de qualité de données : 0 (tri par gravité).
- Tri : gravité, puis accord entre méthodes, puis impact.
- Une méthode qui ne peut pas tourner (ex. scikit-learn absent) **n'arrête pas l'exécution** : le motif est écrit dans `quality/detection_methods.json` et dans les avertissements de l'étape.
- Résultat **répétable** : mêmes identifiants, scores et rangs (graine fixe 42, aucun identifiant aléatoire).

## À dire à l'oral
« Trois couches : des règles, des statistiques robustes (MAD, CUSUM, comparaison entre pays) et un modèle d'apprentissage non supervisé. Chaque alerte indique sa méthode et son explication. Tous les seuils sont réglables sans toucher au code. »

## Limites à connaître
- Les seuils sont des hypothèses initiales, à régler sur les données finales.
- Plus on ajoute de méthodes, plus il y a d'alertes : le tri par accord entre méthodes et par impact sert à traiter d'abord les plus fiables et les plus importantes.
- M7 ignore les séries dont la moyenne est proche de zéro (écarts de crédit), où un pourcentage n'a pas de sens.
