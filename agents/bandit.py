"""Adaptive (learning) controllers for ChaosAgent — a real agentic policy.

These answer reviewer Major Comment 1 (the orchestrator must be a genuine adaptive
policy, not a deterministic argmax). Two policies are provided:

  BanditOrchestrator   - UCB1 over (fault, service) arms; the reward is whether the
                         injected fault discovered a distinct SLO breach. It LEARNS
                         across cycles, so its targeting is not fixed. Fully
                         reproducible (seeded), needs no external service.
  RemediationBandit    - epsilon-greedy over {scale, timeout, breaker} remediations,
                         reward = recovery quality (lower post-heal tail latency).

Both expose the same interface as the deterministic controllers in orchestrator.py
(propose(state) -> action | None) plus update(reward) so the harness can close the
loop. Every proposal still passes through the Deterministic Critic unchanged; the
bandit never bypasses the gate.
"""
from __future__ import annotations

import math
import random

from .config import FAULT_CATALOGUE, ChaosAction, HealAction, State, SLO


class BanditOrchestrator:
    """UCB1 bandit over (crd, action, service) arms.

    reward in [0,1] is supplied by the harness after each cycle (1.0 if the fault
    produced a distinct, on-path SLO breach, scaled down for off-path or no breach).
    """

    def __init__(self, namespace: str, services: list[str], slos, rng: random.Random,
                 c: float = 1.4):
        self.namespace = namespace
        self.services = services
        self.slos = slos
        self.rng = rng
        self.c = c  # UCB exploration constant
        self.arms = [(crd, act, s) for (crd, act) in FAULT_CATALOGUE for s in services]
        self.counts = {a: 0 for a in self.arms}
        self.values = {a: 0.0 for a in self.arms}  # running mean reward
        self.t = 0
        self._last = None

    def _ucb(self, arm):
        n = self.counts[arm]
        if n == 0:
            return float("inf")  # try every arm once
        return self.values[arm] + self.c * math.sqrt(math.log(self.t + 1) / n)

    def propose(self, state: State) -> ChaosAction | None:
        self.t += 1
        # UCB selection; random tie-break among untried/equal arms for reproducibility
        best, best_u = None, -1.0
        order = self.arms[:]
        self.rng.shuffle(order)
        for arm in order:
            u = self._ucb(arm)
            if u > best_u:
                best_u, best = u, arm
        crd, action, s = best
        self._last = best
        params = {"latency": "200ms"} if action == "delay" else {}
        return ChaosAction(crd, action, self.namespace, s,
                           replica_fraction=0.34, duration_s=30, params=params)

    def update(self, reward: float):
        """Record the outcome of the last proposal (call once per cycle)."""
        if self._last is None:
            return
        arm = self._last
        self.counts[arm] += 1
        n = self.counts[arm]
        self.values[arm] += (reward - self.values[arm]) / n
        self._last = None

    def ranking(self):
        """Learned arm values, best first (for inspection / RQ1 reporting)."""
        return sorted(((v, k) for k, v in self.values.items()
                       if self.counts[k] > 0), reverse=True)


class RemediationBandit:
    """epsilon-greedy over bounded remediation kinds for a breached service."""

    KINDS = ["scale", "timeout", "breaker"]

    def __init__(self, namespace: str, policy: dict, rng: random.Random,
                 epsilon: float = 0.2):
        self.namespace = namespace
        self.bounds = policy["remediation_bounds"]
        self.rng = rng
        self.epsilon = epsilon
        self.counts = {k: 0 for k in self.KINDS}
        self.values = {k: 0.0 for k in self.KINDS}
        self._last = None

    def propose(self, state: State, breach: SLO) -> HealAction | None:
        if self.rng.random() < self.epsilon:
            kind = self.rng.choice(self.KINDS)
        else:
            kind = max(self.KINDS, key=lambda k: self.values[k])
        self._last = kind
        svc = breach.service
        if kind == "scale":
            return HealAction("scale", self.namespace, svc, delta_replicas=+1)
        if kind == "timeout":
            lo = self.bounds["timeout_ms"]["min"]
            return HealAction("timeout", self.namespace, svc, timeout_ms=max(lo, 500))
        return HealAction("breaker", self.namespace, svc, cb_threshold=0.5)

    def update(self, reward: float):
        if self._last is None:
            return
        k = self._last
        self.counts[k] += 1
        n = self.counts[k]
        self.values[k] += (reward - self.values[k]) / n
        self._last = None
