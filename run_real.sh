#!/usr/bin/env bash
# Phase 2: REAL experiment against a local kind cluster (see docs/EXPERIMENT.md).
# Prereqs: kind cluster + testbed + Prometheus + Chaos Mesh up; intensity.csv ready.
set -euo pipefail
NS="${1:-boutique}"; REPS="${2:-20}"; CYCLES="${3:-40}"
for b in B1 B2 B3 B4 B5; do
  for r in $(seq 1 "$REPS"); do
    python3 -m agents.run --baseline "$b" --rep "$r" --namespace "$NS" \
      --cycles "$CYCLES" --trace datasets/azure/intensity.csv \
      --out "results/real/$b/${NS}_rep_${r}.json"
  done
done
python3 analysis/analyze.py --results results/real --label REAL
python3 analysis/make_figures.py --results results/real --label REAL
echo "Real evidence in results/real/analysis/"
