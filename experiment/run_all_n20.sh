#!/usr/bin/env bash
# Run all ChaosAgent experiments at n=20 and aggregate to the CSV schema.
# Prereq: cluster up (setup_codespaces.sh) and `kubectl -n boutique port-forward
# svc/frontend 8080:80` running in another terminal. Activate the venv first.
#
#   bash experiment/run_all_n20.sh
set -uo pipefail
NS="${NS:-boutique}"; REPS="${REPS:-20}"; URL="${URL:-http://localhost:8080/}"
AGENT="${AGENT:-bandit}"     # bandit (reproducible) or llm (needs Ollama) for B4/B5
mkdir -p results/real results/E1 results/E4 results/E5

echo "### E1: real agentic policy — violation rate + critic coverage (MC1)"
python3 -m experiment.agent_eval --agent "$AGENT" --cycles 300 --out results/E1 || true

echo "### E2/E3: B1–B5 on Online Boutique, n=$REPS, steady + surge (MC2)"
for b in B1 B2 B3 B4 B5; do
  for r in $(seq 1 "$REPS"); do
    python3 -m experiment.run_experiment --baseline "$b" --rep "$r" --namespace "$NS" \
      --topology boutique --agent "$AGENT" --target-url "$URL" \
      --out "results/real/$b/boutique_rep_${r}.json" || echo "WARN $b rep $r"
  done
done
# surge: generate the k6 profile from the Azure trace, then re-run the agentic arms
python3 workloads/gen_k6.py datasets/azure/intensity.csv 120 workloads/surge.js || true

echo "### E4: tail remediation (scale vs timeout vs breaker vs both) (MC3)"
for rem in scaleonly timeout breaker both; do
  for r in $(seq 1 "$REPS"); do
    python3 -m experiment.run_tail --remediation "$rem" --rep "$r" --namespace "$NS" \
      --target-url "$URL" --out "results/E4/${rem}_rep_${r}.json" || echo "WARN $rem rep $r"
  done
done

echo "### E5: critic scalability microbenchmark + TOCTOU (MC4/MC5)"
python3 experiment/bench_critic.py || true
python3 -m experiment.toctou --namespace "$NS" --attempts 100 --out results/E5/toctou.csv || true

echo "### Aggregate to CSV (medians + IQR)"
python3 analysis/to_csv.py --results results/real --out results/real || true

cat <<EONEXT

=== DONE ===
Commit and push so the analysis can pick it up:
    git add results && git commit -m "experiments: E1-E5 n=$REPS results" && git push
Then tell your reviewer/assistant; the manuscript tables/figures/stats rebuild from:
    results/real/E2_runs.csv, results/real/summary.csv, results/E1/, results/E4/, results/E5/
EONEXT
