#!/usr/bin/env bash
set -uo pipefail
NS="${NS:-boutique}"; REPS="${REPS:-20}"; URL="${URL:-http://localhost:8080/}"
AGENT="${AGENT:-bandit}"
mkdir -p results/real results/E1 results/E4 results/E5
pkill -f "port-forward svc/frontend" 2>/dev/null || true
pf_supervisor() { while true; do kubectl -n "$NS" port-forward svc/frontend 8080:80 >/dev/null 2>&1; sleep 2; done; }
pf_supervisor & PF_PID=$!
trap 'kill $PF_PID 2>/dev/null || true' EXIT
for i in $(seq 1 30); do curl -sf -o /dev/null "$URL" && break; sleep 2; done
for i in $(seq 1 40); do curl -sf -o /dev/null "$URL" || true; done
echo "port-forward up; agent=$AGENT reps=$REPS"
echo "### E1 (MC1)"; python3 -m experiment.agent_eval --agent "$AGENT" --cycles 300 --out results/E1 || true
echo "### E2 B1-B5 n=$REPS (MC2)"
for b in B1 B2 B3 B4 B5; do for r in $(seq 1 "$REPS"); do
  python3 -m experiment.run_experiment --baseline "$b" --rep "$r" --namespace "$NS" \
    --topology boutique --agent "$AGENT" --target-url "$URL" --k6-rps "${RPS:-15}" --slo-p99-ms "${SLO:-0}" \
    --out "results/real/$b/boutique_rep_${r}.json" || echo "WARN $b rep $r"
done; done
python3 workloads/gen_k6.py datasets/azure/intensity.csv 120 workloads/surge.js || true
echo "### E4 tail remediation (MC3)"
for rem in scaleonly timeout breaker both; do for r in $(seq 1 "$REPS"); do
  python3 -m experiment.run_tail --remediation "$rem" --rep "$r" --namespace "$NS" --k6-rps "${RPS:-15}" \
    --target-url "$URL" --out "results/E4/${rem}_rep_${r}.json" || echo "WARN $rem rep $r"
done; done
echo "### E5 scalability + TOCTOU (MC4/MC5)"
python3 experiment/bench_critic.py || true
python3 -m experiment.toctou --namespace "$NS" --attempts 100 --out results/E5/toctou.csv || true
echo "### aggregate"; python3 analysis/to_csv.py --results results/real --out results/real || true
echo "### DONE"
