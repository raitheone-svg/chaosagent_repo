"""Shared data types for the ChaosAgent harness.

These mirror the formal state/action spaces in the paper:
  - State  x_t = (m_t, w_t, G, b_t)
  - Chaos action  a_chaos in {None} U (F x V x P)
  - Heal action   a_heal  in {None} U {scale, cb, timeout}
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


# Fault catalogue F (maps to Chaos Mesh CRD kinds / actions).
FAULT_CATALOGUE = [
    ("NetworkChaos", "delay"),
    ("NetworkChaos", "loss"),
    ("NetworkChaos", "partition"),
    ("PodChaos", "pod-kill"),
    ("StressChaos", "cpu"),
    ("StressChaos", "memory"),
    ("IOChaos", "latency"),
]


@dataclass
class ServiceTelemetry:
    """Per-service telemetry features (a slice of m_t)."""
    name: str
    p95_ms: float = 0.0
    p99_ms: float = 0.0
    error_rate: float = 0.0
    request_rate: float = 0.0
    cpu_saturation: float = 0.0  # 0..1


@dataclass
class State:
    """System state x_t = (m_t, w_t, G, b_t)."""
    services: dict[str, ServiceTelemetry]          # m_t
    workload_intensity: float                      # w_t
    dep_graph: dict[str, list[str]]                # G: caller -> [callees]
    error_budget: float                            # b_t in [0, 1]
    cycle: int = 0


@dataclass
class ChaosAction:
    """A fault injection a_chaos = (fault, target service, params)."""
    crd_kind: str                 # e.g. "NetworkChaos"
    action: str                   # e.g. "delay"
    namespace: str
    target_label: str             # pod labelSelector value (app=...)
    replica_fraction: float = 0.34  # fraction of replicas affected (blast radius)
    duration_s: int = 30
    params: dict = field(default_factory=dict)

    def name(self) -> str:
        return f"{self.crd_kind.lower()}-{self.action}-{self.target_label}-{self.namespace}"


@dataclass
class HealAction:
    """A remediation a_heal: one of scale / circuit-breaker / timeout."""
    kind: str                     # "scale" | "cb" | "timeout"
    namespace: str
    target: str                   # service name
    delta_replicas: int = 0       # for scale
    timeout_ms: Optional[int] = None  # for timeout
    cb_threshold: Optional[float] = None  # for circuit breaker


@dataclass
class SLO:
    """A single SLO theta_i^(k): indicator bounded above by threshold."""
    service: str
    indicator: str                # "p99_ms" | "p95_ms" | "error_rate"
    threshold: float
