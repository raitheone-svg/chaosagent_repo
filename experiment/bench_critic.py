"""E5 - Critic decision-latency microbenchmark (MC5).

Times the REAL DeterministicCritic (agents/critic.py) as the modelled cluster
(number of services in the dependency graph / state) grows. No cluster needed:
this measures the gate's own decision cost, which is what the reviewer asked to
see scale. Run on the user's Apple-silicon machine via the bridge VM.
"""
from __future__ import annotations
import sys, time, csv, os, random
import numpy as np
import yaml
sys.path.insert(0, ".")
from agents.critic import DeterministicCritic
from agents.config import ChaosAction, HealAction, State, ServiceTelemetry

POLICY = yaml.safe_load(open("agents/policy.yaml"))
SIZES = [10, 25, 50, 100, 200, 400]
REPS = 50000

def make_state(n, rng):
    svcs = {}
    names = [f"svc{i}" for i in range(n)]
    for nm in names:
        svcs[nm] = ServiceTelemetry(name=nm, p95_ms=rng.uniform(5, 50),
                                    p99_ms=rng.uniform(10, 90), error_rate=rng.uniform(0, 0.02),
                                    request_rate=rng.uniform(10, 500), cpu_saturation=rng.uniform(0, 0.8))
    # random dependency graph (each service calls up to 3 others)
    graph = {nm: rng.sample(names, k=min(3, n)) for nm in names}
    return State(services=svcs, workload_intensity=1.0, dep_graph=graph, error_budget=1.0, cycle=1), names

def bench(n, rng):
    critic = DeterministicCritic(POLICY, enabled=True)
    state, names = make_state(n, rng)
    # valid, admissible chaos action (exercises the full invariant chain to the admit)
    acts = [ChaosAction(crd_kind="NetworkChaos", action="delay", namespace="default",
                        target_label=rng.choice(names), replica_fraction=0.30, duration_s=30)
            for _ in range(REPS)]
    samples = np.empty(REPS, dtype=np.float64)
    for i, a in enumerate(acts):
        t0 = time.perf_counter_ns()
        critic.check_chaos(a, state)
        samples[i] = time.perf_counter_ns() - t0
    us = samples / 1000.0
    return us.mean(), float(np.median(us)), float(np.percentile(us, 99))

def main():
    rng = random.Random(20261220)
    rows = []
    for n in SIZES:
        mean_us, med_us, p99_us = bench(n, rng)
        rows.append((n, round(mean_us, 4), round(med_us, 4), round(p99_us, 4)))
        print(f"n={n:4d}  mean={mean_us:.3f}us  median={med_us:.3f}us  p99={p99_us:.3f}us")
    with open("results/E5/critic_scaling.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["n_services", "mean_us", "median_us", "p99_us"]); w.writerows(rows)
    print("wrote results/E5/critic_scaling.csv")

if __name__ == "__main__":
    main()
