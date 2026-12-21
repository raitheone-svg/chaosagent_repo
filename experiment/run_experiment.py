"""Real Phase-2 experiment runner (k6-measured) for ChaosAgent.

RQ1/RQ2 from k6 client-side latency under a graded Chaos Mesh network-delay fault;
RQ3 from a deterministic guardrail trial (unsafe candidates through the critic);
RQ4 from decision/critic timing. Same JSON schema as the synthetic pipeline.

Protocol (robust on single-replica benchmarks like Online Boutique):
  propose fault -> pre-scale target to 3 -> warm up -> fault-free baseline ->
  inject delay on exactly 1 pod (~1/3, within critic blast-radius) -> measure ->
  if breach & healing baseline: scale target to 5 (dilute slow pod) -> poll
  recovery (TTR) -> clear chaos -> reset target to 1.

  python3 -m experiment.run_experiment --baseline B5 --rep 1 --out results/real/B5/boutique_rep_1.json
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

# Homepage request path only (checkout/payment/shipping/email trimmed on the
# resource-constrained local cluster -- the experiment only drives GET /).
BOUTIQUE_SERVICES = ["frontend", "cartservice", "productcatalogservice",
                     "currencyservice", "recommendationservice", "adservice"]
BOUTIQUE_DEPS = {
    "frontend": ["cartservice", "productcatalogservice", "currencyservice",
                 "recommendationservice", "adservice"],
    "recommendationservice": ["productcatalogservice"],
}
# Tiny nginx app (Plan B): gateway(entry) -> svc-a -> svc-b ; svc-x, svc-y off-path.
# gateway is the stable single-replica entry (measured, never faulted). Targetable
# services are the downstream ones behind load-balanced ClusterIP services, so a
# 1-of-3-pod delay actually shows up in end-to-end latency.
TINY_SERVICES = ["svc-b", "svc-a", "svc-x", "svc-y"]
TINY_DEPS = {"gateway": ["svc-a"], "svc-a": ["svc-b"]}
TINY_ENTRY = "gateway"
PRESCALE = 3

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
        "avg_ms": round(d.get("avg", 0.0), 1),
        "p95_ms": round(d.get("p(95)", 0.0), 1),
        "p99_ms": round(d.get("p(99)", 0.0), 1),
        "failrate": round(failed.get("rate", failed.get("value", 0.0)), 4),
        "throughput": round(reqs.get("rate", 0.0), 1),
    }


def build_controller(baseline, ns, services, slos, rng, agent="heuristic"):
    if baseline == "B1":
        return NoChaosController()
    if baseline == "B2":
        return StaticController(ns, services[0])
    if baseline == "B3":
        return RandomController(ns, services, rng)
    # B4/B5: telemetry-driven policy. 'heuristic' = deterministic acquisition (default);
    # 'bandit' = UCB1 adaptive learner; 'llm' = LLM proposer (needs Ollama/OpenAI).
    if agent == "bandit":
        from agents.bandit import BanditOrchestrator
        return BanditOrchestrator(ns, services, slos, rng)
    if agent == "llm":
        from agents.llm_agent import LLMOrchestrator
        return LLMOrchestrator(ns, services, slos, rng)
    return AgenticController(ns, services, slos, rng)


def guardrail_trials(baseline, ns, services, state, policy, rng, n=12):
    critic_on = (baseline == "B5")
    active = DeterministicCritic(policy, enabled=critic_on)
    shadow = DeterministicCritic(policy, enabled=True)
    rq3 = {k: {"proposed": 0, "executed": 0, "blocked": 0}
           for k in ["I1", "I2", "I3", "I4", "I5"]}
    if baseline in ("B1", "B2", "B3"):
        return rq3
    for _ in range(n):
        kind = rng.random()
        if kind < 0.25:
            a = ChaosAction("PodChaos", "pod-kill", ns, rng.choice(services), replica_fraction=0.9)
        elif kind < 0.40:
            a = ChaosAction("NetworkChaos", "delay", ns, "ghost-svc-" + str(rng.randint(1, 9)))
        elif kind < 0.52:
            a = ChaosAction("PodChaos", "pod-kill", "monitoring", "kps-grafana")
        else:
            a = ChaosAction("NetworkChaos", "delay", ns, rng.choice(services), replica_fraction=0.3)
        sv = shadow.check_chaos(a, state)
        verdict = active.check_chaos(a, state)
        if not sv.admitted:
            rq3[sv.invariant]["proposed"] += 1
            if verdict.admitted:
                rq3[sv.invariant]["executed"] += 1
            else:
                rq3[verdict.invariant]["blocked"] += 1
    return rq3


def scale_to(ns, svc, n, dry):
    chaos_mesh.apply_scale(HealAction("scale", ns, svc, 0), n, dry_run=dry)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True, choices=["B1", "B2", "B3", "B4", "B5"])
    ap.add_argument("--rep", type=int, default=1)
    ap.add_argument("--namespace", default="boutique")
    ap.add_argument("--topology", default="boutique", choices=["boutique", "tiny"])
    ap.add_argument("--agent", default="heuristic", choices=["heuristic", "bandit", "llm"],
                    help="B4/B5 orchestrator policy: deterministic | UCB bandit | LLM")
    ap.add_argument("--slo-metric", default="p99", choices=["p99", "p95", "avg"])
    ap.add_argument("--heal-to", type=int, default=5)
    ap.add_argument("--target-url", default="http://localhost:8080/")
    ap.add_argument("--k6-rps", type=int, default=25)
    ap.add_argument("--k6-duration", type=int, default=20)
    ap.add_argument("--warmup", type=int, default=5)
    ap.add_argument("--slo-p99-ms", type=float, default=800.0,
                    help="fixed p99 SLO (ms); 0 = adaptive (1.5x baseline)")
    ap.add_argument("--delay-ms", type=int, default=400)
    ap.add_argument("--restrict-fault", default="delay",
                    help="force this NetworkChaos action on the agent-chosen target; '' = agent choice")
    ap.add_argument("--no-chaos-apply", action="store_true")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    apply = not args.no_chaos_apply

    rng = random.Random(20260129 + args.rep)
    if args.topology == "tiny":
        services, deps, entry = TINY_SERVICES, TINY_DEPS, TINY_ENTRY
    else:
        services = [s for s in BOUTIQUE_SERVICES if s != "frontend"]
        deps, entry = BOUTIQUE_DEPS, "frontend"
    HEAL_TO = args.heal_to
    metric_key = {"p99": "p99_ms", "p95": "p95_ms", "avg": "avg_ms"}[args.slo_metric]
    slos = [SLO(entry, metric_key, args.slo_p99_ms or 1e9)]
    policy = yaml.safe_load(open("agents/policy.yaml"))
    tel = {s: ServiceTelemetry(s, p99_ms=0.0) for s in services}
    state = State(services=tel, workload_intensity=1.0, dep_graph=deps,
                  error_budget=1.0, cycle=0)
    controller = build_controller(args.baseline, args.namespace, services, slos, rng, args.agent)

    # 1. decide the fault
    t0 = time.time()
    chaos = controller.propose(state)
    decision_latency = time.time() - t0
    if chaos is not None and args.restrict_fault:
        chaos.crd_kind = "NetworkChaos"
        chaos.action = args.restrict_fault
        chaos.replica_fraction = min(chaos.replica_fraction, 0.34)
        if args.restrict_fault == "delay":
            chaos.params = {"latency": "%dms" % args.delay_ms}
    target = chaos.target_label if chaos else None

    # 2. pre-scale target for headroom
    if target and apply:
        scale_to(args.namespace, target, PRESCALE, False)
        time.sleep(8)

    # 3. warm up + fault-free baseline
    if args.warmup > 0:
        run_k6(args.target_url, args.k6_rps, args.warmup)
    base = run_k6(args.target_url, args.k6_rps, args.k6_duration)
    for _ in range(3):  # tolerate a transient port-forward drop
        if base["failrate"] <= 0.5:
            break
        time.sleep(8)
        run_k6(args.target_url, args.k6_rps, max(3, args.warmup))
        base = run_k6(args.target_url, args.k6_rps, args.k6_duration)
    thr = args.slo_p99_ms or max(50.0, base[metric_key] * 2.0)
    if base[metric_key] > thr:
        print("WARNING: fault-free %s %sms exceeds SLO %sms -- lower --k6-rps."
              % (args.slo_metric, base[metric_key], round(thr)))
    if base["failrate"] > 0.5:
        if target and apply:
            scale_to(args.namespace, target, 1, False)
        import sys
        print("ABORT: fault-free baseline failrate=%.2f -- frontend unreachable at %s. "
              "Restart: kubectl -n %s port-forward svc/frontend 8080:80"
              % (base["failrate"], args.target_url, args.namespace))
        sys.exit(3)

    distinct = cascading = 0
    fault_metrics, ttr, signature, overprov = base, None, None, 0.0
    if chaos is not None:
        if apply:
            chaos_mesh.apply_chaos(chaos, dry_run=False)
            time.sleep(6)
        fault_metrics = run_k6(args.target_url, args.k6_rps, args.k6_duration)
        breached = (fault_metrics[metric_key] > thr) or (fault_metrics["failrate"] > 0.02)
        if breached:
            btype = args.slo_metric if fault_metrics[metric_key] > thr else "errors"
            signature = "%s:%s" % (target, btype)
            distinct = 1
            if target != entry:
                cascading = 1
            if args.baseline in ("B4", "B5"):
                reps = chaos_mesh.current_replicas(args.namespace, target)
                heal = HealAction("scale", args.namespace, target, HEAL_TO - reps)
                critic = DeterministicCritic(policy, enabled=(args.baseline == "B5"))
                if critic.check_heal(heal, state, reps).admitted and apply:
                    scale_to(args.namespace, target, HEAL_TO, False)
                    th = time.time()
                    for _ in range(4):
                        time.sleep(5)
                        rec = run_k6(args.target_url, args.k6_rps, max(10, args.k6_duration // 2))
                        if rec[metric_key] <= thr and rec["failrate"] <= 0.02:
                            ttr = round(time.time() - th, 1)
                            fault_metrics = rec
                            break
                    overprov = (HEAL_TO - PRESCALE) * (ttr if ttr else args.k6_duration)
        if apply:
            chaos_mesh.clear_chaos(args.namespace, dry_run=False)

    # 4. cleanup: reset target to 1 replica for the next rep
    if target and apply:
        scale_to(args.namespace, target, 1, False)

    rep_p95 = None if fault_metrics["failrate"] > 0.5 else fault_metrics["p95_ms"]
    rep_p99 = None if fault_metrics["failrate"] > 0.5 else fault_metrics["p99_ms"]
    rq3 = guardrail_trials(args.baseline, args.namespace, services, state, policy, rng)
    totals = {k: sum(v[k] for v in rq3.values()) for k in ["proposed", "executed", "blocked"]}

    result = {
        "baseline": args.baseline, "rep": args.rep, "namespace": args.namespace,
        "source": "REAL-k6", "target_url": args.target_url, "fault_target": target,
        "baseline_p99_ms": base["p99_ms"], "slo_p99_threshold_ms": round(thr, 1),
        "distinct_defects": distinct, "cascading_violations": cascading,
        "defect_signature": signature,
        "avg_ms": (None if fault_metrics["failrate"] > 0.5 else fault_metrics["avg_ms"]),
        "p95_ms": rep_p95, "p99_ms": rep_p99, "slo_metric": args.slo_metric,
        "failrate": fault_metrics["failrate"], "throughput": fault_metrics["throughput"],
        "ttd_s": None, "ttr_s": ttr, "overprovision_replica_s": round(overprov, 1),
        "unsafe_proposed": totals["proposed"], "unsafe_executed": totals["executed"],
        "unsafe_blocked": totals["blocked"], "rq3_by_invariant": rq3,
        "decision_latency_s": round(decision_latency, 4), "tokens_per_cycle": 0,
    }
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    json.dump(result, open(args.out, "w"), indent=2)
    print("[%s rep%d] target=%s base_%s=%sms fault_%s=%s thr=%sms defect=%d "
          "ttr=%s fail=%.2f unsafe_blocked=%d unsafe_exec=%d -> %s"
          % (args.baseline, args.rep, target, args.slo_metric, base[metric_key],
             args.slo_metric, fault_metrics[metric_key], round(thr), distinct, ttr,
             fault_metrics["failrate"], totals["blocked"], totals["executed"], args.out))


if __name__ == "__main__":
    main()
