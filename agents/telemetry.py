"""Telemetry source: queries Prometheus for per-service features and assembles
the State x_t. Falls back to the HTTP API if prometheus-api-client is absent.

The PromQL here assumes a request-duration histogram labelled by `service`.
Adjust the metric names to match your app's exporter / OpenTelemetry pipeline.
"""
from __future__ import annotations

import time
from typing import Optional

import requests

from .config import ServiceTelemetry, State


class PrometheusClient:
    def __init__(self, url: str = "http://localhost:9090"):
        self.url = url.rstrip("/")

    def query(self, promql: str) -> float:
        """Run an instant query and return the first scalar value, or 0.0."""
        try:
            r = requests.get(
                f"{self.url}/api/v1/query",
                params={"query": promql},
                timeout=10,
            )
            r.raise_for_status()
            result = r.json().get("data", {}).get("result", [])
            if not result:
                return 0.0
            return float(result[0]["value"][1])
        except Exception:
            # Telemetry gaps must not crash the control loop; treat as 0.
            return 0.0

    def p_quantile(self, service: str, q: float) -> float:
        promql = (
            f'histogram_quantile({q}, sum(rate('
            f'request_duration_seconds_bucket{{service="{service}"}}[1m])) by (le))'
        )
        return self.query(promql) * 1000.0  # seconds -> ms

    def error_rate(self, service: str) -> float:
        promql = (
            f'sum(rate(requests_total{{service="{service}",status=~"5.."}}[1m]))'
            f' / clamp_min(sum(rate(requests_total{{service="{service}"}}[1m])), 1)'
        )
        return self.query(promql)

    def request_rate(self, service: str) -> float:
        return self.query(
            f'sum(rate(requests_total{{service="{service}"}}[1m]))'
        )

    def cpu_saturation(self, service: str, namespace: str) -> float:
        promql = (
            f'avg(rate(container_cpu_usage_seconds_total{{namespace="{namespace}",'
            f'pod=~"{service}.*"}}[1m]))'
        )
        return min(self.query(promql), 1.0)


def collect_state(
    prom: PrometheusClient,
    services: list[str],
    namespace: str,
    dep_graph: dict[str, list[str]],
    workload_intensity: float,
    error_budget: float,
    cycle: int,
) -> State:
    """Scrape Prometheus for every service and build x_t."""
    m_t: dict[str, ServiceTelemetry] = {}
    for s in services:
        m_t[s] = ServiceTelemetry(
            name=s,
            p95_ms=prom.p_quantile(s, 0.95),
            p99_ms=prom.p_quantile(s, 0.99),
            error_rate=prom.error_rate(s),
            request_rate=prom.request_rate(s),
            cpu_saturation=prom.cpu_saturation(s, namespace),
        )
    return State(
        services=m_t,
        workload_intensity=workload_intensity,
        dep_graph=dep_graph,
        error_budget=error_budget,
        cycle=cycle,
    )
