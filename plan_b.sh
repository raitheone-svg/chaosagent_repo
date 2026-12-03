#!/usr/bin/env bash
# Plan B: tiny nginx testbed + real k6 experiment. Self-contained end to end.
set -uo pipefail
cd "$(dirname "$0")"
echo "===== freeing resources: removing broken Boutique ====="
kubectl delete ns boutique --ignore-not-found --wait=false
echo "===== deploying tiny lab app ====="
kubectl get ns lab >/dev/null 2>&1 || kubectl create ns lab
kubectl -n lab apply -f experiment/lab-app.yaml
for d in gateway svc-a svc-b svc-x svc-y; do
  kubectl -n lab rollout status deploy/$d --timeout=120s || echo "WARN rollout $d"
done
echo "===== port-forward gateway :18080 ====="
pkill -f "port-forward.*18080:80" 2>/dev/null || true
nohup kubectl -n lab port-forward svc/gateway 18080:80 >/tmp/pf-gw.log 2>&1 &
sleep 6
code=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:18080/); echo "gateway_http=$code"
if [ "$code" != "200" ]; then echo "ABORT: gateway not serving"; kubectl -n lab get pods; exit 1; fi
echo "===== running experiment sweep (B1..B5 x 10 reps) ====="
source .venv/bin/activate
for b in B1 B2 B3 B4 B5; do
  for r in $(seq 1 10); do
    python3 -m experiment.run_experiment --baseline "$b" --rep "$r" \
      --topology tiny --namespace lab --target-url http://localhost:18080/ \
      --slo-metric avg --slo-p99-ms 120 --delay-ms 400 --heal-to 6 \
      --k6-rps 50 --k6-duration 15 \
      --out "results/real/$b/lab_rep_${r}.json" || echo "WARN $b rep$r failed"
  done
done
echo "===== analysis ====="
python3 analysis/analyze.py --results results/real --label REAL
python3 analysis/make_figures.py --results results/real --label REAL
echo "===== DONE. Evidence in results/real/analysis/ ====="
