#!/usr/bin/env bash
# Two final passes for the ChaosAgent revision:
#   (1) MC1  -- organic LLM violation rate + critic coverage  (offline, Ollama only)
#   (2) MC2  -- non-stationary surge replay (E3)              (needs the live cluster)
#
# Prereqs: venv active; for the surge pass the cluster is up (setup_codespaces.sh).
# You do NOT need a separate port-forward terminal -- this script supervises one.
#
#   bash experiment/run_llm_surge.sh
set -uo pipefail
NS="${NS:-boutique}"; REPS="${REPS:-20}"; URL="${URL:-http://localhost:8080/}"
LLM_MODEL="${LLM_MODEL:-llama3.1:8b}"
export LLM_MODEL
mkdir -p results/E1_llm results/E3

echo "==================================================================="
echo "### PASS 1 (MC1): organic LLM violation rate + critic coverage"
echo "==================================================================="
# make sure Ollama is up and the model is present
if ! curl -sf http://localhost:11434/api/tags >/dev/null 2>&1; then
  (ollama serve &>/tmp/ollama.log &); sleep 5
fi
ollama pull "$LLM_MODEL" 2>&1 | tail -1 || echo "WARN: pull $LLM_MODEL manually"
# 300 proposal cycles through the real LLM -> critic (no cluster needed)
python3 -m experiment.agent_eval --agent llm --cycles 300 --out results/E1_llm \
  || echo "WARN: LLM pass failed -- check 'ollama list' and /tmp/ollama.log"
echo "--- MC1 result: results/E1_llm/E1_summary_llm.json ---"
cat results/E1_llm/E1_summary_llm.json 2>/dev/null || true

echo "==================================================================="
echo "### PASS 2 (MC2): surge replay E3  (B1, B2, B5 x $REPS)"
echo "==================================================================="
# synthetic non-stationary trace (diurnal + bursts), no network needed
if [ ! -f datasets/azure/intensity.csv ]; then
  python3 -I datasets/fetch_azure.py --synthetic-sample --out datasets/azure
fi

# self-healing frontend port-forward supervisor (dies? restart it)
pf_supervise() {
  while true; do
    kubectl -n "$NS" port-forward svc/frontend 8080:80 >/tmp/pf.log 2>&1
    echo "[pf] port-forward dropped; restarting in 2s" >&2; sleep 2
  done
}
pf_supervise & PF_PID=$!
trap 'kill $PF_PID 2>/dev/null' EXIT
sleep 6

for arm in B1 B2 B5; do
  for r in $(seq 1 "$REPS"); do
    out="results/E3/${arm}_rep_${r}.json"
    if [ -s "$out" ]; then echo "skip existing $out"; continue; fi
    # wait for the port-forward to answer before each rep
    for _ in $(seq 1 15); do curl -sf "$URL" >/dev/null 2>&1 && break; sleep 2; done
    python3 -m experiment.run_surge --arm "$arm" --rep "$r" --namespace "$NS" \
      --target-url "$URL" --trace datasets/azure/intensity.csv \
      --points 24 --stage-s 5 --peak 40 --out "$out" || echo "WARN $arm rep $r"
  done
done

echo "==================================================================="
echo "=== DONE. Commit and push so the analysis can pick it up: ==="
echo "    git add -f results/E1_llm results/E3 datasets/azure/intensity.csv"
echo "    git commit -m 'experiments: MC1 LLM pass + E3 surge (n=$REPS)' && git push"
echo "==================================================================="
