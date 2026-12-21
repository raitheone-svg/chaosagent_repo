# ChaosAgent — experiment repository

Reproducible experiment package for the paper *ChaosAgent: Safety-Constrained
Agentic Fault Injection and Self-Healing Validation for Resilient Microservices*,
by Manash Chanda, Akhilesh Rai, and Sarthak Saptarshi Bandopadhyay.

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25498471.svg)](https://doi.org/10.5281/zenodo.25498471)

**Archived release.** This repository is permanently archived on Zenodo:
DOI [10.5281/zenodo.25498471](https://doi.org/10.5281/zenodo.25498471). Please
cite that DOI when referencing the code and data.

## Citation

Chanda, M., Rai, A., & Bandopadhyay, S. S. (2026). *ChaosAgent: Safety-Constrained
Agentic Fault Injection and Self-Healing Validation for Resilient Microservices*
(replication package) [Software]. Zenodo. https://doi.org/10.5281/zenodo.25498471

It runs in **two phases**, by design:

1. **Phase 1 — synthetic validation (runs anywhere, no cluster).** A seeded
   generative model produces the RQ1–RQ4 metrics for all five baselines. This
   checks that the experimental design + statistics *recover a known effect* —
   a power/sanity check before investing in the real run.
2. **Phase 2 — real experiment (local Kubernetes).** The agent harness drives
   real fault injection and self-healing against open microservice testbeds on
   a `kind` cluster, under a **real, openly-licensed workload trace** (Azure
   Functions 2019, CC-BY-4.0). This produces the empirical evidence for the
   paper.

> **Research-integrity rule (read once).** Phase-1 numbers are **synthetic** and
> are watermarked "SYNTHETIC" in every figure and table. They validate the
> pipeline; they are **not** measurements and must **never** be reported in the
> manuscript as empirical results. Only Phase-2 (real cluster) numbers go into
> the paper's result tables. See `docs/EVIDENCE.md`.

## Quick start (Phase 1 — do this first)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
./run_synthetic.sh 20          # 20 reps/baseline/testbed
```

Outputs under `results/synthetic/analysis/`:
- `stats.txt` — B5-vs-baseline Mann–Whitney U (Holm-adjusted) + Vargha–Delaney A12
- `tables.md` — per-baseline median tables (RQ1–RQ4)
- `figures/` — boxplot panels (watermarked SYNTHETIC)

What a healthy Phase-1 result looks like: B5 (ChaosAgent) beats the static and
random baselines with large effect sizes, beats the unguarded single agent (B4)
with medium effects on discovery and tail latency, and blocks ~all unsafe
mutations (RQ3) that B4 executes. If the design could *not* detect the injected
effect at this sample size, you would see it here before touching a cluster.

## Phase 2 — real experiment

See `docs/EXPERIMENT.md` for the full local-Mac setup (kind + Online Boutique /
DeathStarBench + Prometheus + OpenTelemetry + Chaos Mesh), and `docs/DATASET.md`
for obtaining the real trace. Then:

```bash
python3 datasets/fetch_azure.py --out datasets/azure          # real trace (CC-BY-4.0)
python3 -I datasets/prep_trace.py --azure-invocations <file.csv> --out datasets/azure/intensity.csv
python3 -I workloads/gen_k6.py datasets/azure/intensity.csv 300 workloads/surge.js
./run_real.sh boutique 20 40                                   # baselines B1..B5
```

Outputs under `results/real/analysis/` (label REAL, no watermark) are the ones
you report.

## Layout

```
sim/            synthetic generative model + runner (Phase 1)
agents/         real control loop: orchestrator, remediation, critic, Chaos Mesh driver
datasets/       real-trace fetch + prep (Azure Functions 2019, CC-BY-4.0)
workloads/      k6 surge-script generator
analysis/       stats (Mann–Whitney, A12, Holm), tables, figures — shared by both phases
results/        per-episode JSON + analysis outputs
docs/           EXPERIMENT.md, DATASET.md, EVIDENCE.md
run_synthetic.sh / run_real.sh
```

## Baselines

B1 No-Chaos+HPA · B2 Static+HPA · B3 Random+HPA · B4 Single-Agent (no critic) ·
B5 ChaosAgent (full, with the deterministic critic).

## Reproducibility

Master seed `20260129` (matches the project convention). Phase-1 is fully
deterministic given the seed; Phase-2 fixes the trace seed and runs N
repetitions. Pin tool and model versions in `docs/EXPERIMENT.md` before the
camera-ready run.
