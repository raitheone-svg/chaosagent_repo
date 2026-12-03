"""Agentic Chaos Orchestrator (ACO) and the baseline controllers.

Controllers all expose propose(state) -> ChaosAction | None so run.py can swap
them without touching the measurement harness:

  NoChaosController      -> B1
  StaticController       -> B2 (fixed schedule)
  RandomController       -> B3 (uniform sampling)
  AgenticController      -> B4/B5 (telemetry-driven acquisition function)

The agentic controller uses the acquisition function from the paper,
  alpha(f, s | x) = crit(s|G) * stress(m,s) * nov(f,s),
as a deterministic default. An optional LLM hook (propose_llm) can replace the
argmax step; it is off unless LLM_API_KEY is set, so the harness runs with no
external dependency.
"""
from __future__ import annotations

import os
import random

from .config import FAULT_CATALOGUE, ChaosAction, State


class NoChaosController:
    def propose(self, state: State) -> ChaosAction | None:
        return None


class StaticController:
    """Injects a fixed fault on a fixed target every `period` cycles."""
    def __init__(self, namespace: str, target: str, period: int = 3):
        self.namespace, self.target, self.period = namespace, target, period

    def propose(self, state: State) -> ChaosAction | None:
        if state.cycle % self.period != 0:
            return None
        return ChaosAction("NetworkChaos", "delay", self.namespace, self.target,
                           replica_fraction=0.34, duration_s=30,
                           params={"latency": "200ms"})


class RandomController:
    def __init__(self, namespace: str, services: list[str], rng: random.Random):
        self.namespace, self.services, self.rng = namespace, services, rng

    def propose(self, state: State) -> ChaosAction | None:
        crd, action = self.rng.choice(FAULT_CATALOGUE)
        target = self.rng.choice(self.services)
        return self._build(crd, action, target)

    def _build(self, crd: str, action: str, target: str) -> ChaosAction:
        params = {"latency": "200ms"} if action == "delay" else {}
        return ChaosAction(crd, action, self.namespace, target,
                           replica_fraction=0.34, duration_s=30, params=params)


class AgenticController:
    """Telemetry- and graph-driven fault selection (ACO)."""
    def __init__(self, namespace: str, services: list[str], slos, rng: random.Random):
        self.namespace, self.services, self.slos, self.rng = namespace, services, slos, rng
        self.history: dict[tuple[str, str], int] = {}  # (fault, service) -> count
        self.use_llm = bool(os.environ.get("LLM_API_KEY"))

    # --- acquisition components ---
    def criticality(self, service: str, state: State) -> float:
        """Out-degree centrality in the dependency graph (callees depend on it)."""
        callers = sum(1 for _, callees in state.dep_graph.items() if service in callees)
        callees = len(state.dep_graph.get(service, []))
        return 1.0 + callers + 0.5 * callees

    def stress(self, service: str, state: State) -> float:
        """Proximity to the nearest SLO threshold for this service (0..~1+)."""
        tel = state.services.get(service)
        if tel is None:
            return 0.1
        worst = 0.1
        for slo in self.slos:
            if slo.service != service:
                continue
            val = getattr(tel, slo.indicator, 0.0)
            if slo.threshold > 0:
                worst = max(worst, val / slo.threshold)
        return worst

    def novelty(self, fault: str, service: str) -> float:
        n = self.history.get((fault, service), 0)
        return 1.0 / (1.0 + n)

    def propose(self, state: State) -> ChaosAction | None:
        best, best_score = None, -1.0
        for crd, action in FAULT_CATALOGUE:
            for s in self.services:
                score = (self.criticality(s, state)
                         * self.stress(s, state)
                         * self.novelty(f"{crd}:{action}", s))
                # small tie-break jitter for exploration
                score *= 1.0 + 0.05 * self.rng.random()
                if score > best_score:
                    best_score, best = score, (crd, action, s)
        if best is None:
            return None
        crd, action, s = best
        self.history[(f"{crd}:{action}", s)] = self.history.get((f"{crd}:{action}", s), 0) + 1
        params = {"latency": "200ms"} if action == "delay" else {}
        return ChaosAction(crd, action, self.namespace, s,
                           replica_fraction=0.34, duration_s=30, params=params)
