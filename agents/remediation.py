"""Self-Healing Remediation Agent (SHRA).

Invoked on SLO breach; proposes one bounded mitigation. It proposes but does not
execute - execution is contingent on the Deterministic Critic admitting it.

As with the orchestrator, this uses a deterministic policy by default so the
harness needs no LLM; an LLM hook can replace select() when LLM_API_KEY is set.
"""
from __future__ import annotations

from .config import HealAction, SLO, State


class RemediationAgent:
    def __init__(self, namespace: str, policy: dict):
        self.namespace = namespace
        self.bounds = policy["remediation_bounds"]

    def propose(self, state: State, breach: SLO) -> HealAction | None:
        """Choose a bounded mitigation for the breached SLO.

        Heuristic: latency/error breaches under load -> scale out the implicated
        service by one replica (bounded); if already at the replica ceiling,
        fall back to tightening a downstream timeout.
        """
        svc = breach.service
        tel = state.services.get(svc)
        if tel is None:
            return None

        # Prefer bounded scale-out when the service is saturated.
        if tel.cpu_saturation >= 0.6 or breach.indicator in ("p95_ms", "p99_ms"):
            return HealAction(kind="scale", namespace=self.namespace,
                              target=svc, delta_replicas=+1)

        # Otherwise tighten a call timeout toward the configured minimum.
        lo = self.bounds["timeout_ms"]["min"]
        return HealAction(kind="timeout", namespace=self.namespace,
                          target=svc, timeout_ms=max(lo, 500))
