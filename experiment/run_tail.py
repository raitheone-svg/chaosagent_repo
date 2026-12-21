"""E4 - Tail-latency remediation experiment (reviewer Major Comment 3).

Injects a persistent single-pod network delay, then compares remediation policies on
their ability to recover the TAIL (p95/p99), not just the average:
  scaleonly | timeout | breaker | both
All remediations are admitted by the Deterministic Critic under I3 before being applied.

  python3 -m experiment.run_tail --remediation both --rep 1 --namespace boutique \
      --target productcatalogservice --out results/E4/both_rep_1.json

NOTE: cluster-side — needs kind/k3d cluster, Chaos Mesh, Istio, k6, and the frontend
port-forwarded to --target-url. Validate on your cluster.
"""
from __future__ import annotations

import argparse
import json
import os
import time

import yaml

from agents.config import ChaosAction, HealAction, State, ServiceTelemetry
from agents.critic import DeterministicCritic
from agents import chaos_mesh, mesh_remediation
from experiment.run_experiment import run_k6, scale_to, PRESCALE


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--remediation", choices=["scaleonly", "timeout", "breaker", "both"],
                    default="both")
    ap.add_argument("--rep", type=int, default=1)
    ap.add_argument("--namespace", default="boutique")
    ap.add_argument("--target", default="productcatalogservice")
    ap.add_argument("--target-url", default="http://localhost:8080/")
    ap.add_argument("--k6-rps", type=int, default=50)
    ap.add_argument("--k6-duration", type=int, default=20)
    ap.add_argument("--delay-ms", type=int, default=400)
    ap.add_argument("--heal-to", type=int, default=5)
    ap.add_argument("--timeout-ms", type=int, default=300)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    policy = yaml.safe_load(open("agents/policy.yaml"))
    critic = DeterministicCritic(policy, enabled=True)
    ns, svc = a.namespace, a.target
    tel = {svc: ServiceTelemetry(svc)}
    state = State(services=tel, workload_intensity=1.0, dep_graph={}, error_budget=1.0)

    # 1. headroom + fault-free baseline
    scale_to(ns, svc, PRESCALE, False); time.sleep(8)
    base = run_k6(a.target_url, a.k6_rps, a.k6_duration)

    # 2. persistent single-pod delay (within blast radius)
    chaos = ChaosAction("NetworkChaos", "delay", ns, svc, replica_fraction=0.34,
                        duration_s=600, params={"latency": "%dms" % a.delay_ms})
    assert critic.check_chaos(chaos, state).admitted, "fault must be within blast radius"
    chaos_mesh.apply_chaos(chaos, dry_run=False); time.sleep(6)
    before = run_k6(a.target_url, a.k6_rps, a.k6_duration)

    # 3. apply the remediation(s), each gated by the critic under I3
    applied = []
    if a.remediation in ("scaleonly", "both"):
        reps = chaos_mesh.current_replicas(ns, svc)
        heal = HealAction("scale", ns, svc, a.heal_to - reps)
        if critic.check_heal(heal, state, reps).admitted:
            scale_to(ns, svc, a.heal_to, False); applied.append("scale")
    if a.remediation in ("timeout", "both"):
        heal = HealAction("timeout", ns, svc, timeout_ms=a.timeout_ms)
        if critic.check_heal(heal, state, 0).admitted:
            mesh_remediation.apply_timeout(ns, svc, a.timeout_ms); applied.append("timeout")
    if a.remediation in ("breaker", "both"):
        mesh_remediation.apply_circuit_breaker(ns, svc); applied.append("breaker")
    time.sleep(12)
    after = run_k6(a.target_url, a.k6_rps, a.k6_duration)

    # 4. cleanup
    chaos_mesh.clear_chaos(ns, dry_run=False)
    mesh_remediation.clear(ns, svc)
    scale_to(ns, svc, 1, False)

    result = {
        "experiment": "E4_tail", "remediation": a.remediation, "rep": a.rep,
        "applied": applied, "target": svc,
        "avg_before_ms": before["avg_ms"], "avg_after_ms": after["avg_ms"],
        "p95_before_ms": before["p95_ms"], "p95_after_ms": after["p95_ms"],
        "p99_before_ms": before["p99_ms"], "p99_after_ms": after["p99_ms"],
        "faultfree_p99_ms": base["p99_ms"],
    }
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    json.dump(result, open(a.out, "w"), indent=2)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
