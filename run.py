"""Run the AEGIS pipeline:  python run.py --input data/test.csv"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from aegis import pipeline as pl  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="AEGIS pipeline")
    ap.add_argument("--input", required=True)
    ap.add_argument("--config", default=str(pl.PROFILE_PATH))
    ap.add_argument("--controls", default=str(pl.CONTROLS_PATH))
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--run-id")
    ap.add_argument("--out")
    a = ap.parse_args()
    try:
        out = pl.run_pipeline(a.input, a.config, a.controls, seed=a.seed, run_id=a.run_id, out_dir=a.out)
    except pl.RunStopped as e:
        print(e, file=sys.stderr)
        return 1
    r = pl.load_run(out)
    c = r["completeness"]
    print(f"{out.name}: {len(r['alerts'])} alerts, evidence {c['percent']} % ({c['status']}) -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
