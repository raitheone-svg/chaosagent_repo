#!/usr/bin/env bash
set -uo pipefail
NS="${NS:-boutique}"; REPS="${REPS:-20}"; URL="${URL:-http://localhost:8080/}"
AGENT="${AGENT:-bandit}"; RPS="${RPS:-15}"; SLO="${SLO:-0}"
mkdir -p results/real results/E1 results/E4 results/E5
pkill -f "port-forward svc/frontend" 2>/dev/null || true
pf(){ while true; do kubectl -n "$NS" port-forward svc/frontend 8080:80 >/dev/null 2>&1; sleep 2; done; }
pf & PF=$!; trap 'kill $PF 2>/dev/null||true' EXIT
for i in $(seq 1 60); do curl -sf -o /dev/null "$URL" && break; sleep 2; done
jvalid(){ [ -s "$1" ] && python3 -c "import json;json.load(open('$1'))" 2>/dev/null; }
echo "resuming..."
jvalid results/E1/E1_summary_${AGENT}.json || python3 -m experiment.agent_eval --agent "$AGENT" --cycles 300 --out results/E1 || true
for b in B1 B2 B3 B4 B5; do for r in $(seq 1 "$REPS"); do
  f="results/real/$b/boutique_rep_${r}.json"
  if jvalid "$f"; then continue; fi
  python3 -m experiment.run_experiment --baseline "$b" --rep "$r" --namespace "$NS" \
    --topology boutique --agent "$AGENT" --target-url "$URL" --k6-rps "$RPS" --slo-p99-ms "$SLO" \
    --out "$f" || echo "WARN $b rep$r"
done; done
python3 workloads/gen_k6.py datasets/azure/intensity.csv 120 workloads/surge.js || true
for rem in scaleonly timeout breaker both; do for r in $(seq 1 "$REPS"); do
  f="results/E4/${rem}_rep_${r}.json"
  if jvalid "$f"; then continue; fi
  python3 -m experiment.run_tail --remediation "$rem" --rep "$r" --namespace "$NS" \
    --target-url "$URL" --k6-rps "$RPS" --out "$f" || echo "WARN $rem rep$r"
done; done
[ -s results/E5/critic_scaling.csv ] || python3 experiment/bench_critic.py || true
[ -s results/E5/toctou.csv ] || python3 -m experiment.toctou --namespace "$NS" --attempts 100 --out results/E5/toctou.csv || true
python3 analysis/to_csv.py --results results/real --out results/real || true
echo "### DONE (resume)"
