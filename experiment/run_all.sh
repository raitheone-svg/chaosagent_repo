#!/usr/bin/env bash
# Right-sized real k6 experiment across baselines. Run in native macOS Terminal
# with the cluster up and the frontend port-forwarded to localhost:8080.
#   source .venv/bin/activate && bash experiment/run_all.sh boutique 8
set -uo pipefail
NS="${1:-boutique}"; REPS="${2:-8}"; URL="${3:-http://localhost:8080/}"
RPS="${RPS:-80}"; DUR="${DUR:-20}"
echo "namespace=$NS reps=$REPS url=$URL rps=$RPS dur=${DUR}s"
for b in B1 B2 B3 B4 B5; do
  for r in $(seq 1 "$REPS"); do
    python3 -m experiment.run_experiment --baseline "$b" --rep "$r" \
      --namespace "$NS" --target-url "$URL" --k6-rps "$RPS" --k6-duration "$DUR" \
      --out "results/real/$b/${NS}_rep_${r}.json" || echo "WARN: $b rep $r failed"
  done
done
python3 analysis/analyze.py --results results/real --label REAL
python3 analysis/make_figures.py --results results/real --label REAL
echo "Real evidence in results/real/analysis/  (stats.txt, tables.md, figures/)"
