"""Run the ChaosAgent phase-1 SYNTHETIC validation experiment.

Generates N seeded repetitions per baseline per testbed from sim/model.py and
writes them in the real-harness JSON schema to results/synthetic/<baseline>/.
The analysis scripts (analysis/) then run identically on synthetic and real
results.

  python3 sim/simulate.py --reps 20 --seed 20260129

OUTPUT IS SYNTHETIC. See the banner in sim/model.py. Do not report as empirical.
"""
from __future__ import annotations

import argparse
import json
import os
import random

try:
    from sim.model import PARAMS, simulate_episode
except ImportError:  # allow running from inside sim/
    from model import PARAMS, simulate_episode

TESTBEDS = ["boutique", "deathstarbench"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=20,
                    help="independent repetitions per baseline per testbed")
    ap.add_argument("--seed", type=int, default=20260129,
                    help="master seed (fixed for reproducibility)")
    ap.add_argument("--out", default="results/synthetic")
    args = ap.parse_args()

    master = random.Random(args.seed)
    # Derive an independent, reproducible sub-seed per (baseline, testbed, rep).
    n = 0
    for baseline in PARAMS:
        for testbed in TESTBEDS:
            outdir = os.path.join(args.out, baseline)
            os.makedirs(outdir, exist_ok=True)
            for rep in range(1, args.reps + 1):
                sub = random.Random(master.randint(0, 2**31 - 1))
                ep = simulate_episode(baseline, testbed, sub)
                ep["rep"] = rep
                path = os.path.join(outdir, f"{testbed}_rep_{rep}.json")
                with open(path, "w") as f:
                    json.dump(ep, f, indent=2)
                n += 1

    print(f"SYNTHETIC: wrote {n} episodes "
          f"({len(PARAMS)} baselines x {len(TESTBEDS)} testbeds x {args.reps} reps) "
          f"to {args.out}/")
    print("Reminder: these are synthetic, for pipeline/design validation only.")


if __name__ == "__main__":
    main()
