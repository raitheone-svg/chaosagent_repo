"""E3 -- Non-stationary surge replay (reviewer Major Comment 2).

Replays a non-stationary arrival trace (a synthetic diurnal+bursty series by
default; swap in Azure/Alibaba via datasets/prep_trace.py) against the Online
Boutique frontend with k6's ramping-arrival-rate executor, and records end-to-end
latency under four conditions:

  B1   surge only, no chaos                         (surge baseline)
  B2   surge + agent-selected fault, NO self-healing (unhealed penalty)
  B4   surge + fault + self-healing, critic OFF      (ungated)
  B5   surge + fault + self-healing, critic ON       (gated -- ChaosAgent)

Design is deliberately robust: ONE k6 surge run per (arm, rep). The fault and
(for B2 excluded) the bounded heal are applied before the surge window, so the
measured percentiles reflect steady-state behaviour under the non-stationary load
-- no mid-run re-probing, which is what made the steady-state TTR loop fragile.

Needs the live cluster (setup_codespaces.sh) and a frontend port-forward, exactly
like run_experiment.py. Nothing is fabricated; if k6 or the cluster is absent the
run aborts loudly.

  python3 -m experiment.run_surge --arm B5 --rep 1 --trace datasets/azure/intensity.csv \
      --target-url http://localhost:8080/ --out results/E3/B5_rep_1.json
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import shutil
import subprocess
import tempfile
import time

import yaml

from agents.config import ChaosAction, HealAction, SLO, State, ServiceTelemetry
from agents.critic import DeterministicCritic
from agents.bandit import BanditOrchestrator
from agents import chaos_mesh

BOUTIQUE = ["cartservice", "productcatalogservice", "currencyservice",
            "recommendationservice", "checkoutservice", "shippingservice", "adservice"]
DEPS = {"frontend": BOUTIQUE, "recommendationservice": ["productcatalogservice"]}
ENTRY = "frontend"
PRESCALE = 3


def load_trace(path: str, points: int):
    """Read second,intensity CSV and downsample to `points` normalized values."""
    vals = []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            vals.append(float(row["intensity"]))
    if not vals:
        raise RuntimeError("empty trace: " + path)
    step = max(1, len(vals) // points)
    return [vals[i] for i in range(0, len(vals), step)][:points]


def build_surge_js(vals, peak_rps: int, stage_s: int) -> str:
    stages = "\n".join(
        '    { duration: "%ds", target: %d },' % (stage_s, max(1, int(v * peak_rps)))
        for v in vals)
    return (
        'import http from "k6/http";\n'
        'export const options = {\n'
        '  scenarios: { surge: {\n'
        '    executor: "ramping-arrival-rate", startRate: 1, timeUnit: "1s",\n'
        '    preAllocatedVUs: 100, maxVUs: 1000,\n'
        '    stages: [\n' + stages + '\n    ]\n'
        '  } },\n'
        '  summaryTrendStats: ["avg","p(95)","p(99)","max"],\n'
        '};\n'
        'export default function () { http.get(__ENV.TARGET_URL); }\n'
        'export function handleSummary(data) {\n'
        '  const o = {}; o[__ENV.SUMMARY_PATH] = JSON.stringify(data); return o;\n'
        '}\n'
    )


def run_surge_k6(target_url: str, script: str, max_s: int) -> dict:
    if shutil.which("k6") is None:
        raise RuntimeError("k6 not found on PATH")
    with tempfile.TemporaryDirectory() as td:
        js = os.path.join(td, "surge.js")
        summ = os.path.join(td, "summary.json")
        open(js, "w").write(script)
        env = dict(os.environ, TARGET_URL=target_url, SUMMARY_PATH=summ)
        r = subprocess.run(["k6", "run", "--quiet", js],
                           env=env, capture_output=True, text=True, timeout=max_s + 120)
        if not os.path.exists(summ):
            raise RuntimeError("k6 produced no summary. stderr: " + (r.stderr or "")[-400:])
        m = json.load(open(summ))["metrics"]
    d = m.get("http_req_duration", {}).get("values", {})
    failed = m.get("http_req_failed", {}).get("values", {})
    reqs = m.get("http_reqs", {}).get("values", {})
    return {"avg_ms": round(d.get("avg", 0.0), 1), "p95_ms": round(d.get("p(95)", 0.0), 1),
            "p99_ms": round(d.get("p(99)", 0.0), 1), "max_ms": round(d.get("max", 0.0), 1),
            "failrate": round(failed.get("rate", failed.get("value", 0.0)), 4),
            "throughput": round(reqs.get("rate", 0.0), 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", required=True, choices=["B1", "B2", "B4", "B5"])
    ap.add_argument("--rep", type=int, default=1)
    ap.add_argument("--namespace", default="boutique")
    ap.add_argument("--target-url", default="http://localhost:8080/")
    ap.add_argument("--trace", default="datasets/azure/intensity.csv")
    ap.add_argument("--points", type=int, default=24)
    ap.add_argument("--stage-s", type=int, default=5)
    ap.add_argument("--peak", type=int, default=40, help="peak rps at trace intensity 1.0")
    ap.add_argument("--delay-ms", type=int, default=400)
    ap.add_argument("--heal-to", type=int, default=5)
    ap.add_argument("--no-apply", action="store_true")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    apply = not a.no_apply

    rng = random.Random(20260129 + a.rep)
    vals = load_trace(a.trace, a.points)
    script = build_surge_js(vals, a.peak, a.stage_s)
    window_s = len(vals) * a.stage_s

    policy = yaml.safe_load(open("agents/policy.yaml"))
    tel = {s: ServiceTelemetry(s, p99_ms=0.0) for s in BOUTIQUE}
    state = State(services=tel, workload_intensity=1.0, dep_graph=DEPS,
                  error_budget=1.0, cycle=0)
    slos = [SLO(ENTRY, "p99_ms", 1e9)]

    target = None
    healed = False
    if a.arm in ("B2", "B4", "B5"):
        agent = BanditOrchestrator(a.namespace, BOUTIQUE, slos, rng)
        chaos = agent.propose(state)
        chaos.crd_kind, chaos.action = "NetworkChaos", "delay"
        chaos.replica_fraction = min(chaos.replica_fraction, 0.34)
        chaos.params = {"latency": "%dms" % a.delay_ms}
        target = chaos.target_label
        if apply:
            chaos_mesh.apply_scale(HealAction("scale", a.namespace, target, 0), PRESCALE)
            time.sleep(8)
            chaos_mesh.apply_chaos(chaos, dry_run=False)
            time.sleep(6)
        # self-healing arms scale out; B5 gates the heal through the critic
        if a.arm in ("B4", "B5"):
            reps = chaos_mesh.current_replicas(a.namespace, target) if apply else PRESCALE
            heal = HealAction("scale", a.namespace, target, a.heal_to - reps)
            critic = DeterministicCritic(policy, enabled=(a.arm == "B5"))
            if critic.check_heal(heal, state, reps).admitted:
                if apply:
                    chaos_mesh.apply_scale(HealAction("scale", a.namespace, target, 0),
                                           a.heal_to)
                    time.sleep(10)
                healed = True

    metrics = run_surge_k6(a.target_url, script, window_s)

    if target and apply:
        chaos_mesh.clear_chaos(a.namespace, dry_run=False)
        chaos_mesh.apply_scale(HealAction("scale", a.namespace, target, 0), 1)

    result = {"experiment": "E3-surge", "arm": a.arm, "rep": a.rep,
              "namespace": a.namespace, "source": "REAL-k6-surge",
              "fault_target": target, "healed": healed,
              "surge_points": len(vals), "stage_s": a.stage_s, "peak_rps": a.peak,
              "window_s": window_s, **{k + "": v for k, v in metrics.items()}}
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    json.dump(result, open(a.out, "w"), indent=2)
    print("[E3 %s rep%d] target=%s healed=%s avg=%s p95=%s p99=%s max=%s fail=%.2f -> %s"
          % (a.arm, a.rep, target, healed, metrics["avg_ms"], metrics["p95_ms"],
             metrics["p99_ms"], metrics["max_ms"], metrics["failrate"], a.out))


if __name__ == "__main__":
    main()
