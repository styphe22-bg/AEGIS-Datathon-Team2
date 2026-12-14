# Rejouer ce run

Run d'origine : `RUN-DEMO-001`

1. Installer les versions de `environment.json` (Python et paquets).
2. Vérifier l'intégrité : `PYTHONPATH=src python -m aegis.evidence verify <dossier du run>`.
3. Relancer avec les mêmes données, la même configuration et la même graine :

```
python tests/fake_run.py --input test.csv --config config.yaml --controls controls.yaml --seed 42 --run-id <id> --out runs/<id>
```

4. Comparer : `PYTHONPATH=src python -m aegis.replay <dossier du run> --command "..."` ; le résultat est écrit dans `replay_comparison.json` du nouveau run.
