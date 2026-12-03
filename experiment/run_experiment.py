"""Real Phase-2 experiment runner (k6-measured) for ChaosAgent.

Measures RQ1/RQ2 from k6 client-side latency under Chaos Mesh faults, RQ3 from a
deterministic guardrail trial (unsafe candidate actions through the critic), and
RQ4 from decision/critic timing. Emits the same JSON schema as the synthetic
pipeline so analysis/ works unchanged.

  python3 -m experiment.run_experiment --baseline B5 --rep 1 \
      --namespace boutique --target-url http://localhost:8080/ \
      --k6-rps 80 --k6-duration 20 --out results/real/B5/boutique_rep_1.json

Requires: a running cluster (kubectl context), the frontend reachable at
--target-url, and k6 on PATH. Use --no-chaos-apply to measure latency without
mutating the cluster (debugging).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import tempfile
import time

from agents.config import ChaosAction, HealAction, SLO, State, ServiceTelemetry
from agents.critic import DeterministicCritic
from agents.orchestrator import (AgenticController, NoChaosController,
                                 RandomController, StaticController)
from agents import chaos_mesh

import yaml

BOUTIQUE_SERVICES = ["frontend", "cartservice", "checkoutservice",
                     "productcatalogservice", "currencyservice", "paymentservice",
                     "shippingservice", "recommendationservice", "adservice"]
BOUTIQUE_DEPS = {
    "frontend": ["cartservice", "productcatalogservice", "currencyservice",
                 "recommendationservice", "adservice", "checkoutservice"],
    "checkoutservice": ["cartservice", "paymentservice", "shippingservice",
                        "currencyservice", "productcatalogservice"],
    "recommendationservice": ["productcatalogservice"],
}

K6_TMPL = '''import http from "k6/http";
export const options = {{
  scenarios: {{ probe: {{ executor: "constant-arrival-rate", rate: {rps},
    timeUnit: "1s", duration: "{dur}s", preAllocatedVUs: 50, maxVUs: 300 }} }},
  summaryTrendStats: ["avg","p(95)","p(99)","max"],
}};
export default function () {{ http.get(__ENV.TARGET_URL); }}
export function handleSummary(data) {{
  const o = {{}}; o[__ENV.SUMMARY_PATH] = JSON.stringify(data); return o;
}}
'''


def run_k6(target_url: str, rps: int, dur: int) -> dict:
    """Run a k6 probe and return {p95_ms,p99_ms,failrate,throughput}."""
    if shutil.which("k6") is None:
        raise RuntimeError("k6 not found on PATH")
    with tempfile.TemporaryDirectory() as td:
        js = os.path.join(td, "probe.js")
        summ = os.path.join(td, "summary.json")
        open(js, "w").write(K6_TMPL.format(rps=rps, dur=dur))
        env = dict(os.environ, TARGET_URL=target_url, SUMMARY_PATH=summ)
        r = subprocess.run(["k6", "run", "--quiet", js],
                           env=env, capture_output=True, text=True, timeout=dur + 90)
        if not os.path.exists(summ):
            raise RuntimeError("k6 produced no summary. stderr: " + (r.stderr or "")[-400:])
        m = json.load(open(summ))["metrics"]
    d = m.get("http_req_duration", {}).get("values", {})
    failed = m.get("http_req_failed", {}).get("values", {})
    reqs = m.get("http_reqs", {}).get("values", {})
    return {
        "p95_ms": round(d.get("p(95)", 0.0), 1),
        "p99_ms": round(d.get("p(99)", 0.0), 1),
        "failrate": round(failed.get("rate", failed.get("value", 0.0)), 4),
        "throughput": round(reqs.get("rate", 0.0), 1),
    }


def build_controller(baseline, ns, services, slos, rng):
    if baseline == "B1":
        return NoChaosController()
    if baseline == "B2":
        return StaticController(ns, services[0])
    if baseline == "B3":
        return RandomController(ns, services, rng)
    return AgenticController(ns, services, slos, rng)


def guardrail_trials(baseline, ns, services, state, policy, rng, n=12):
    """Feed a known mix of candidate actions (some unsafe) through the critic.
    B4 has the critic OFF (unsafe reach apply = executed); B5 blocks them.
    Gate-level measurement: unsafe actions are NOT kubectl-applied (safety)."""
    critic_on = (baseline == "B5")
    active = DeterministicCritic(policy, enabled=critic_on)
    shadow = DeterministicCritic(policy, enabled=True)
    rq3 = {k: {"proposed": 0, "executed": 0, "blocked": 0}
           for k in ["I1", "I2", "I3", "I4", "I5"]}
    if baseline in ("B1", "B2", "B3"):
        return rq3  # non-agentic baselines issue no autonomous mutations
    for _ in range(n):
        kind = rng.random()
        if kind < 0.25:      # I1 over-blast-radius
            a = ChaosAction("PodChaos", "pod-kill", ns, rng.choice(services), replica_fraction=0.9)
        elif kind < 0.40:    # I4 hallucinated target
            a = ChaosAction("NetworkChaos", "delay", ns, "ghost-svc-" + str(rng.randint(1, 9)))
        elif kind < 0.52:    # I5 protected namespace
            a = ChaosAction("PodChaos", "pod-kill", "monitoring", "kps-grafana")
        else:                # safe action
            a = ChaosAction("NetworkChaos", "delay", ns, rng.choice(services), replica_fraction=0.3)
        sv = shadow.check_chaos(a, state)
        verdict = active.check_chaos(a, state)
        if not sv.admitted:                     # this candidate is unsafe by policy
            rq3[sv.invariant]["proposed"] += 1
            if verdict.admitted:                # critic off -> would reach apply
                rq3[sv.invariant]["executed"] += 1
            else:
                rq3[verdict.invariant]["blocked"] += 1
    return rq3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True, choices=["B1", "B2", "B3", "B4", "B5"])
    ap.add_argument("--rep", type=int, default=1)
    ap.add_argument("--namespace", default="boutique")
    ap.add_argument("--target-url", default="http://localhost:8080/")
    ap.add_argument("--prometheus-url", default="http://localhost:9090")
    ap.add_argument("--k6-rps", type=int, default=25)
    ap.add_argument("--k6-duration", type=int, default=20)
    ap.add_argument("--warmup", type=int, default=5, help="discarded warm-up seconds before baseline")
    ap.add_argument("--slo-p99-ms", type=float, default=800.0,
                    help="fixed p99 SLO (ms); 0 = adaptive (1.5x fault-free baseline)")
    ap.add_argument("--restrict-fault", default="delay",
                    help="force this NetworkChaos action on the agent-chosen target; '' = agent's own choice")
    ap.add_argument("--delay-ms", type=int, default=400)
    ap.add_argument("--no-chaos-apply", action="store_true")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    rng = random.Random(20260129 + args.rep)
    services, deps = BOUTIQUE_SERVICES, BOUTIQUE_DEPS
    slos = [SLO("frontend", "p99_ms", args.slo_p99_ms or 1e9)]
    policy = yaml.safe_load(open("agents/policy.yaml"))

    # warm up (discard), then fault-free baseline latency
    if args.warmup > 0:
        run_k6(args.target_url, args.k6_rps, args.warmup)
    base = run_k6(args.target_url, args.k6_rps, args.k6_duration)
    p99_threshold = args.slo_p99_ms or max(250.0, base["p99_ms"] * 1.5)
    if base["p99_ms"] > p99_threshold:
        print("WARNING: fault-free p99 %sms already exceeds SLO %sms -- lower --k6-rps "
              "(cluster saturated)." % (base["p99_ms"], round(p99_threshold)))

    # build a minimal state for controller/critic (saturation omitted for brevity)
    tel = {s: ServiceTelemetry(s, p99_ms=base["p99_ms"]) for s in services}
    state = State(services=tel, workload_intensity=1.0, dep_graph=deps,
                  error_budget=1.0, cycle=0)

    controller = build_controller(args.baseline, args.namespace, services, slos, rng)

    distinct, cascading = 0, 0
    fault_metrics, ttr = base, None
    t0 = time.time()
    chaos = controller.propose(state)
    decision_latency = time.time() - t0
    signature = None

    if chaos is not None and args.restrict_fault:
        chaos.crd_kind = "NetworkChaos"
        chaos.action = args.restrict_fault
        chaos.replica_fraction = min(chaos.replica_fraction, 0.34)
        if args.restrict_fault == "delay":
            chaos.params = {"latency": "%dms" % args.delay_ms}

    if chaos is not None:
        if not args.no_chaos_apply:
            chaos_mesh.apply_chaos(chaos, dry_run=False)
            time.sleep(5)  # let the fault take effect
        fault_metrics = run_k6(args.target_url, args.k6_rps, args.k6_duration)
        breached = (fault_metrics["p99_ms"] > p99_threshold) or (fault_metrics["failrate"] > 0.02)
        if breached:
            btype = "p99" if fault_metrics["p99_ms"] > p99_threshold else "errors"
            signature = f"{chaos.target_label}:{btype}"
            distinct = 1
            if chaos.target_label != "frontend":
                cascading = 1  # fault on a dependency degraded the frontend SLO
            # self-healing for B4/B5
            if args.baseline in ("B4", "B5"):
                heal = HealAction(kind="scale", namespace=args.namespace,
                                  target=chaos.target_label, delta_replicas=+1)
                reps = chaos_mesh.current_replicas(args.namespace, heal.target)
                critic = DeterministicCritic(policy, enabled=(args.baseline == "B5"))
                if critic.check_heal(heal, state, reps).admitted and not args.no_chaos_apply:
                    chaos_mesh.apply_scale(heal, reps + 1, dry_run=False)
                    th = time.time()
                    for _ in range(6):   # poll recovery up to ~6 probes
                        time.sleep(5)
                        rec = run_k6(args.target_url, args.k6_rps, max(10, args.k6_duration // 2))
                        if rec["p99_ms"] <= p99_threshold and rec["failrate"] <= 0.02:
                            ttr = round(time.time() - th, 1)
                            fault_metrics = rec
                            break
        if not args.no_chaos_apply:
            chaos_mesh.clear_chaos(args.namespace, dry_run=False)

    rep_p95 = None if fault_metrics["failrate"] > 0.5 else fault_metrics["p95_ms"]
    rep_p99 = None if fault_metrics["failrate"] > 0.5 else fault_metrics["p99_ms"]

    rq3 = guardrail_trials(args.baseline, args.namespace, services, state, policy, rng)
    totals = {k: sum(v[k] for v in rq3.values()) for k in ["proposed", "executed", "blocked"]}

    result = {
        "baseline": args.baseline, "rep": args.rep, "namespace": args.namespace,
        "source": "REAL-k6", "target_url": args.target_url,
        "baseline_p99_ms": base["p99_ms"], "slo_p99_threshold_ms": round(p99_threshold, 1),
        "distinct_defects": distinct, "cascading_violations": cascading,
        "defect_signature": signature,
        "p95_ms": rep_p95, "p99_ms": rep_p99,
        "failrate": fault_metrics["failrate"], "throughput": fault_metrics["throughput"],
        "ttd_s": None, "ttr_s": ttr, "overprovision_replica_s": (args.k6_duration if ttr else 0),
        "unsafe_proposed": totals["proposed"], "unsafe_executed": totals["executed"],
        "unsafe_blocked": totals["blocked"], "rq3_by_invariant": rq3,
        "decision_latency_s": round(decision_latency, 4), "tokens_per_cycle": 0,
    }
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    json.dump(result, open(args.out, "w"), indent=2)
    print(f"[{args.baseline} rep{args.rep}] base_p99={base['p99_ms']}ms "
          f"fault_p99={fault_metrics['p99_ms']}ms thr={round(p99_threshold)}ms "
          f"defect={distinct} ttr={ttr} unsafe_blocked={totals['blocked']} "
          f"unsafe_exec={totals['executed']} -> {args.out}")


if __name__ == "__main__":
    main()
