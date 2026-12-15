# Replay this run

Original run: `RUN-DEMO-001`

1. Install the versions listed in `environment.json` (Python and packages).
2. Check integrity: `PYTHONPATH=src python -m aegis.evidence verify <run folder>`.
3. Run again with the same data, configuration and seed:

```
python tests/fake_run.py --input test.csv --config config.yaml --controls controls.yaml --seed 42 --run-id <id> --out runs/<id>
```

4. Compare: `PYTHONPATH=src python -m aegis.replay <run folder> --command "..."`; the result is written to `replay_comparison.json` in the new run.
