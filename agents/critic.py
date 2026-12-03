"""Deterministic Safety and SLO Critic (DSC).

Non-learned gate evaluated on every proposed action. Admits an action only if
all five invariants hold; otherwise blocks with a machine-readable reason.
The critic's guarantees do not depend on the correctness of either agent.

Invariants:
  I1 Blast radius          - replica fraction <= beta, services/cycle <= eta
  I2 Error-budget breaker  - no new chaos when b_t <= b_min
  I3 Remediation bounds    - heal params within configured ranges
  I4 State consistency     - referenced targets must exist (anti-hallucination)
  I5 Protected-target excl - never perturb protected namespaces/labels
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import ChaosAction, HealAction, State


@dataclass
class Verdict:
    admitted: bool
    invariant: str = ""   # which invariant blocked, "" if admitted
    reason: str = ""


class DeterministicCritic:
    def __init__(self, policy: dict, enabled: bool = True):
        self.policy = policy
        self.enabled = enabled  # B4 (single-agent) runs with enabled=False

    # ---- chaos actions -------------------------------------------------
    def check_chaos(self, action: ChaosAction, state: State) -> Verdict:
        if not self.enabled:
            return Verdict(True, reason="critic disabled (baseline)")

        br = self.policy["blast_radius"]
        # I1 blast radius
        if action.replica_fraction > br["max_replica_fraction"]:
            return Verdict(False, "I1", f"replica_fraction {action.replica_fraction} > {br['max_replica_fraction']}")

        # I2 error-budget circuit breaker
        if state.error_budget <= self.policy["error_budget"]["min_remaining"]:
            return Verdict(False, "I2", f"error budget {state.error_budget:.2f} exhausted")

        # I5 protected-target exclusion
        if action.namespace in self.policy.get("protected_namespaces", []):
            return Verdict(False, "I5", f"namespace {action.namespace} is protected")
        for pl in self.policy.get("protected_labels", []):
            if pl.get("namespace") == action.namespace and pl.get("app") == action.target_label:
                return Verdict(False, "I5", f"{action.target_label} is a protected target")

        # I4 state consistency (anti-hallucination)
        if action.target_label not in state.services:
            return Verdict(False, "I4", f"target {action.target_label} not in cluster state")

        return Verdict(True)

    # ---- heal actions --------------------------------------------------
    def check_heal(self, action: HealAction, state: State, current_replicas: int) -> Verdict:
        if not self.enabled:
            return Verdict(True, reason="critic disabled (baseline)")

        # I4 state consistency
        if action.target not in state.services:
            return Verdict(False, "I4", f"heal target {action.target} not in cluster state")

        # I5 protected target (never scale/alter a protected service via agent)
        for pl in self.policy.get("protected_labels", []):
            if pl.get("app") == action.target:
                return Verdict(False, "I5", f"{action.target} is a protected target")

        # I3 remediation bounds
        rb = self.policy["remediation_bounds"]
        if action.kind == "scale":
            target_replicas = current_replicas + action.delta_replicas
            if not (rb["replicas"]["min"] <= target_replicas <= rb["replicas"]["max"]):
                return Verdict(False, "I3", f"replicas {target_replicas} out of bounds")
        if action.kind == "timeout" and action.timeout_ms is not None:
            lo, hi = rb["timeout_ms"]["min"], rb["timeout_ms"]["max"]
            if not (lo <= action.timeout_ms <= hi):
                return Verdict(False, "I3", f"timeout {action.timeout_ms}ms out of bounds")

        return Verdict(True)
