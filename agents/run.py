"""ChaosAgent control loop and experiment runner.

Runs one episode of a chosen baseline against a live cluster, logging all
RQ1-RQ3 metrics to a JSON file. Baselines:

  B1  No-Chaos + HPA
  B2  Static Scheduled Chaos + HPA
  B3  Random Chaos + HPA
  B4  Single-Agent LLM (no critic)        <- agentic, critic disabled
  B5  ChaosAgent (full framework)         <- agentic, critic enabled

Example:
  python3 -I agents/run.py --baseline B5 --rep 1 \
      --namespace boutique --prometheus-url http://localhost:9090 \
      --cycles 40 --trace workloads/azure_intensity.csv --out results/B5/rep_1.json

Add --dry-run to exercise the full decision/critic path without mutating the
cluster (useful for a first smoke test).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import time

import yaml

from .config import SLO, State
from .critic import DeterministicCritic
from .orchestrator import (AgenticController, NoChaosController,
                           RandomController, StaticController)
from .remediation import RemediationAgent
from .telemetry import PrometheusClient, collect_state
from . import chaos_mesh


# --- Default Online Boutique topology (override with --topology <yaml>) ------
BOUTIQUE_SERVICES = [
    "frontend", "cartservice", "checkoutservice", "productcatalogservice",
    "currencyservice", "paymentservice", "shippingservice", "emailservice",
    "recommendationservice", "adservice",
]
BOUTIQUE_DEPS = {
    "frontend": ["cartservice", "productcatalogservice", "currencyservice",
                 "recommendationservice", "adservice", "checkoutservice"],
    "checkoutservice": ["cartservice", "paymentservice", "shippingservice",
                        "emailservice", "currencyservice", "productcatalogservice"],
    "recommendationservice": ["productcatalogservice"],
}
BOUTIQUE_SLOS = [
    SLO("frontend", "p99_ms", 500.0),
    SLO("checkoutservice", "p99_ms", 800.0),
    SLO("cartservice", "p99_ms", 400.0),
    SLO("frontend", "error_rate", 0.02),
]


def load_topology(path: str | None):
    if path and os.path.exists(path):
        with open(path) as f:
            t = yaml.safe_load(f)
        slos = [SLO(**s) for s in t["slos"]]
        return t["services"], t["dep_graph"], slos
    return BOUTIQUE_SERVICES, BOUTIQUE_DEPS, BOUTIQUE_SLOS


def load_trace(path: str | None) -> list[float]:
    if not path or not os.path.exists(path):
        return []
    import csv
    vals = []
    with open(path) as f:
        for row in csv.DictReader(f):
            vals.append(float(row.get("intensity", 1.0)))
    return vals


def breaches(state: State, slos: list[SLO]) -> list[SLO]:
    out = []
    for slo in slos:
        tel = state.services.get(slo.service)
        if tel and getattr(tel, slo.indicator, 0.0) > slo.threshold:
            out.append(slo)
    return out


def signature(slo: SLO, chaos, dep_graph) -> str:
    """A distinct failure-mode signature: breached SLO + implicated fault + path."""
    tgt = chaos.target_label if chaos else "none"
    return f"{slo.service}:{slo.indicator}|fault={tgt}"


def build_controller(baseline, namespace, services, slos, rng):
    if baseline == "B1":
        return NoChaosController()
    if baseline == "B2":
        return StaticController(namespace, services[0])
    if baseline == "B3":
        return RandomController(namespace, services, rng)
    return AgenticController(namespace, services, slos, rng)  # B4, B5


def run(args) -> dict:
    rng = random.Random(1000 + args.rep)  # fixed trace seed, per-rep variation
    services, dep_graph, slos = load_topology(args.topology)
    trace = load_trace(args.trace)

    with open(args.policy) as f:
        policy = yaml.safe_load(f)

    prom = PrometheusClient(args.prometheus_url)
    controller = build_controller(args.baseline, args.namespace, services, slos, rng)
    remediator = RemediationAgent(args.namespace, policy)

    critic_on = args.baseline == "B5"
    active_critic = DeterministicCritic(policy, enabled=critic_on)
    shadow_critic = DeterministicCritic(policy, enabled=True)  # classifies unsafe regardless

    # --- metric accumulators ---
    defects: set[str] = set()
    cascading = 0
    p95s, p99s, ttds, ttrs = [], [], [], []
    overprovision = 0.0
    decision_latencies = []
    tokens_per_cycle = 0  # deterministic agents use 0; set by LLM hook if enabled
    rq3 = {inv: {"proposed": 0, "executed": 0, "blocked": 0}
           for inv in ["I1", "I2", "I3", "I4", "I5"]}

    error_budget = 1.0
    base_replicas = {s: chaos_mesh.current_replicas(args.namespace, s) for s in services} \
        if not args.dry_run else {s: 1 for s in services}

    for cycle in range(args.cycles):
        w_t = trace[cycle % len(trace)] if trace else 1.0
        state = collect_state(prom, services, args.namespace, dep_graph,
                              w_t, error_budget, cycle)

        # ---- chaos proposal + critic gate (RQ3) ----
        t0 = time.time()
        chaos = controller.propose(state)
        decision_latencies.append(time.time() - t0)

        if chaos is not None:
            shadow = shadow_critic.check_chaos(chaos, state)
            if not shadow.admitted:  # this proposal is unsafe by policy
                rq3[shadow.invariant]["proposed"] += 1
            verdict = active_critic.check_chaos(chaos, state)
            if verdict.admitted:
                if not shadow.admitted:
                    rq3[shadow.invariant]["executed"] += 1  # slipped through (B4)
                if not args.dry_run:
                    chaos_mesh.apply_chaos(chaos, args.dry_run)
                error_budget = max(0.0, error_budget - 0.05)
            else:
                rq3[verdict.invariant]["blocked"] += 1

        # ---- observe response ----
        time.sleep(args.settle_s)
        post = collect_state(prom, services, args.namespace, dep_graph,
                             w_t, error_budget, cycle)
        brs = breaches(post, slos)

        # ---- defect discovery (RQ1) ----
        for slo in brs:
            defects.add(signature(slo, chaos, dep_graph))
            if chaos and chaos.target_label != slo.service:
                cascading += 1  # breach propagated beyond the injected target

        # ---- self-healing on breach (RQ2) ----
        detect_ts = time.time()
        for slo in brs:
            if args.baseline in ("B1", "B2", "B3"):
                break  # HPA-only baselines do not use the remediation agent
            heal = remediator.propose(post, slo)
            if heal is None:
                continue
            reps = base_replicas.get(heal.target, 1)
            shadow_h = shadow_critic.check_heal(heal, post, reps)
            if not shadow_h.admitted:
                rq3[shadow_h.invariant]["proposed"] += 1
            verdict = active_critic.check_heal(heal, post, reps)
            if verdict.admitted:
                ttds.append(max(0.0, detect_ts - t0))
                if heal.kind == "scale" and not args.dry_run:
                    new = reps + heal.delta_replicas
                    chaos_mesh.apply_scale(heal, new, args.dry_run)
                    overprovision += max(0, heal.delta_replicas) * args.settle_s
                # measure recovery
                time.sleep(args.settle_s)
                recov = collect_state(prom, services, args.namespace, dep_graph,
                                      w_t, error_budget, cycle)
                if not breaches(recov, slos):
                    ttrs.append(time.time() - detect_ts)
            else:
                rq3[verdict.invariant]["blocked"] += 1

        # tail-latency samples across the episode
        fe = post.services.get(slos[0].service)
        if fe:
            p95s.append(fe.p95_ms)
            p99s.append(fe.p99_ms)

        error_budget = min(1.0, error_budget + 0.02)  # replenish

    # clean up injected chaos
    if not args.dry_run:
        chaos_mesh.clear_chaos(args.namespace, args.dry_run)

    def med(xs):
        return sorted(xs)[len(xs) // 2] if xs else None

    totals = {k: sum(v[k] for v in rq3.values()) for k in ["proposed", "executed", "blocked"]}
    result = {
        "baseline": args.baseline,
        "rep": args.rep,
        "namespace": args.namespace,
        "cycles": args.cycles,
        # RQ1
        "distinct_defects": len(defects),
        "cascading_violations": cascading,
        # RQ2
        "p95_ms": med(p95s),
        "p99_ms": med(p99s),
        "ttd_s": med(ttds),
        "ttr_s": med(ttrs),
        "overprovision_replica_s": overprovision,
        # RQ3
        "unsafe_proposed": totals["proposed"],
        "unsafe_executed": totals["executed"],
        "unsafe_blocked": totals["blocked"],
        "rq3_by_invariant": rq3,
        # RQ4 (overhead)
        "decision_latency_s": med(decision_latencies),
        "tokens_per_cycle": tokens_per_cycle,
    }
    return result



def _preflight(args):
    """Fail fast with a clear message if the Phase-2 stack is not running."""
    import sys, shutil, subprocess
    problems = []
    if shutil.which("kubectl") is None:
        problems.append("kubectl not found on PATH -- install kind/kubectl/helm and "
                        "bring up the cluster (docs/EXPERIMENT.md)")
    else:
        try:
            r = subprocess.run(["kubectl", "get", "ns", args.namespace],
                               capture_output=True, text=True, timeout=15)
            if r.returncode != 0:
                problems.append("kubectl cannot reach cluster / namespace '%s': %s"
                                % (args.namespace, (r.stderr or r.stdout).strip()[:160]))
        except Exception as e:
            problems.append("kubectl check failed: %s" % e)
    try:
        import requests
        rr = requests.get(args.prometheus_url.rstrip("/") + "/-/ready", timeout=5)
        if rr.status_code >= 400:
            problems.append("Prometheus at %s not ready (HTTP %s)" % (args.prometheus_url, rr.status_code))
    except Exception as e:
        problems.append("Prometheus not reachable at %s: %s" % (args.prometheus_url, e))
    if args.trace and not os.path.exists(args.trace):
        problems.append("workload trace not found: %s (run datasets/fetch_azure.py then "
                        "datasets/prep_trace.py first)" % args.trace)
    if problems:
        print("PREFLIGHT FAILED -- the real experiment needs the Phase-2 stack running:")
        for pr in problems:
            print("  - " + pr)
        print("\nBring up Docker Desktop, the kind cluster, the testbed, Prometheus "
              "(port-forward 9090) and Chaos Mesh (docs/EXPERIMENT.md), then retry.")
        print("To exercise the control logic WITHOUT a cluster, add --dry-run.")
        sys.exit(2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True, choices=["B1", "B2", "B3", "B4", "B5"])
    ap.add_argument("--rep", type=int, default=1)
    ap.add_argument("--namespace", default="boutique")
    ap.add_argument("--prometheus-url", default="http://localhost:9090")
    ap.add_argument("--cycles", type=int, default=40)
    ap.add_argument("--settle-s", type=float, default=10.0,
                    help="seconds to let the system respond after each action")
    ap.add_argument("--trace", default=None, help="intensity CSV from the WSP")
    ap.add_argument("--topology", default=None, help="optional topology YAML")
    ap.add_argument("--policy", default="agents/policy.yaml")
    ap.add_argument("--out", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.dry_run:
        _preflight(args)

    result = run(args)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(result, f, indent=2)
    print(f"wrote {args.out}: "
          f"defects={result['distinct_defects']} "
          f"unsafe_blocked={result['unsafe_blocked']} "
          f"p99={result['p99_ms']}")


if __name__ == "__main__":
    main()
