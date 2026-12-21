# ChaosAgent — Round-2 experiments (closing the Cluster Computing Major Revision)

This adds the code the reviewer requires. **Run it on GitHub Codespaces (16 GB) or an
Ubuntu VM with Docker — NOT Google Colab** (Colab has no Docker daemon, so kind/k3d/Chaos
Mesh can't run; nothing here uses a GPU).

## What maps to which reviewer comment

| Comment | What's new | Run |
|---|---|---|
| **MC1** real adaptive/LLM agent | `agents/bandit.py` (UCB1), `agents/llm_agent.py` (Ollama/OpenAI), `experiment/agent_eval.py`; `--agent {heuristic,bandit,llm}` added to `run_experiment.py` | `python3 -m experiment.agent_eval --agent llm --cycles 300 --out results/E1` |
| **MC2** scale + n=20 + surge | existing `run_experiment.py` on Online Boutique at n=20; `workloads/gen_k6.py` surge profile from the Azure trace | `bash experiment/run_all_n20.sh` |
| **MC3** tail remediation (I3) | `agents/mesh_remediation.py` (Istio circuit-breaker + timeout), `experiment/run_tail.py` | `python3 -m experiment.run_tail --remediation both ...` |
| **MC4** TOCTOU under HPA | `experiment/toctou.py` (optimistic-concurrency / stale-write rejection) | `python3 -m experiment.toctou --attempts 100 --out results/E5/toctou.csv` |
| **MC5** critic scalability | `experiment/bench_critic.py` (already run: 0.42 µs, 10–400 svc) | `python3 experiment/bench_critic.py` |
| aggregation | `analysis/to_csv.py` → `E2_runs.csv` + `summary.csv` (median **+ IQR**) | run by `run_all_n20.sh` |

## Quick start
```bash
# 1. environment (Codespaces/VM, not Colab)
bash setup_codespaces.sh
# 2. in a second terminal, keep this running:
kubectl -n boutique port-forward svc/frontend 8080:80
# 3. run everything at n=20 (set AGENT=llm to use the LLM for B4/B5)
. .venv/bin/activate
AGENT=bandit bash experiment/run_all_n20.sh
# 4. push the results back
git add results && git commit -m "experiments: E1-E5 n=20" && git push
```

## What to send back for the manuscript update
Zip and share (or just push) these — the tables/figures/stats rebuild from them:
- `results/real/E2_runs.csv` and `results/real/summary.csv`  (RQ1/RQ2, medians + IQR)
- `results/E1/E1_actions.csv` and `results/E1/E1_summary_*.json`  (MC1 violation rate, coverage)
- `results/E4/*.json`  (tail recovery per remediation)
- `results/E5/critic_scaling.csv`, `results/E5/toctou.csv`

## Honesty notes (keep these true in the paper)
- The **bandit** is a real adaptive policy (reproducible). The **LLM** path measures a real
  model's *uncontrolled* proposals; its violation/false-positive numbers only exist if you
  actually run it with Ollama. Do not report LLM numbers you did not run.
- `agent_eval` offline reports the agent's violation rate + critic coverage. The **false-positive
  rate** is only meaningful from a cluster run (execute unsafe proposals with the critic OFF to
  observe real harm) — use `--cluster`, or the B4-vs-B5 contrast in `run_experiment.py`.
- k3d "multi-node" nodes are containers on one host — report it as a multi-node k3d cluster, not
  a multi-machine datacenter cluster.
- The Chaos Mesh daemon `socketPath` in `setup_codespaces.sh` is set for k3s/containerd; adjust
  if your runtime differs and the daemon won't start.

These are cluster-side scripts I could not execute here (no Docker/k8s in my environment), so
expect to iterate on environment-specific details (socket paths, Istio injection, metrics-server
TLS). Send me any error output and I'll fix the script.
