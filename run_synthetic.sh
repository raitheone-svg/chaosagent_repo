#!/usr/bin/env bash
# Phase 1: SYNTHETIC validation. Runs anywhere (no cluster). Produces evidence
# that the experimental design + statistics recover the hypothesized effects.
# These outputs are SYNTHETIC and must not be reported as empirical results.
set -euo pipefail
REPS="${1:-20}"
python3 sim/simulate.py --reps "$REPS" --seed 20260129
python3 analysis/analyze.py --results results/synthetic --label SYNTHETIC
python3 analysis/make_figures.py --results results/synthetic --label SYNTHETIC
echo
echo "Synthetic evidence in results/synthetic/analysis/  (stats.txt, tables.md, figures/)"
