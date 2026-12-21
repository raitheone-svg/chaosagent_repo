"""I3 tail-latency remediation via Istio CRDs (reviewer Major Comment 3).

Scaling out dilutes the average but not the tail when one pod is persistently slow.
The bounded remediations the critic already admits under I3 are a request timeout and
a circuit breaker (outlier detection that ejects the slow endpoint). This module
applies them as Istio DestinationRule / VirtualService objects via kubectl.

Requires Istio installed and the target namespace labelled istio-injection=enabled
(setup_codespaces.sh does both). All mutations go through kubectl, like chaos_mesh.py.

NOTE: cluster-side code — validate on your cluster; cannot be unit-tested without Istio.
"""
from __future__ import annotations

import subprocess


def _kubectl(args, stdin=None):
    try:
        p = subprocess.run(["kubectl", *args], input=stdin, text=True,
                           capture_output=True, timeout=60)
        return p.returncode == 0, (p.stdout + p.stderr)
    except Exception as e:
        return False, str(e)


def _host(namespace, service):
    return f"{service}.{namespace}.svc.cluster.local"


def apply_timeout(namespace: str, service: str, timeout_ms: int) -> tuple[bool, str]:
    """VirtualService that caps per-call latency at timeout_ms (I3-bounded)."""
    vs = f"""apiVersion: networking.istio.io/v1beta1
kind: VirtualService
metadata:
  name: ca-timeout-{service}
  namespace: {namespace}
spec:
  hosts: ["{service}"]
  http:
  - timeout: {max(0.05, timeout_ms/1000.0)}s
    route:
    - destination:
        host: {service}
"""
    return _kubectl(["apply", "-f", "-"], stdin=vs)


def apply_circuit_breaker(namespace: str, service: str,
                          consecutive_errors: int = 1,
                          eject_seconds: int = 30,
                          max_eject_pct: int = 34) -> tuple[bool, str]:
    """DestinationRule outlier detection that ejects a slow/erroring pod.

    max_eject_pct<=34 keeps ejection within the I1 blast-radius bound (<=1/3 of pods).
    """
    dr = f"""apiVersion: networking.istio.io/v1beta1
kind: DestinationRule
metadata:
  name: ca-breaker-{service}
  namespace: {namespace}
spec:
  host: {service}
  trafficPolicy:
    outlierDetection:
      consecutive5xxErrors: {consecutive_errors}
      interval: 5s
      baseEjectionTime: {eject_seconds}s
      maxEjectionPercent: {max_eject_pct}
    connectionPool:
      http:
        http1MaxPendingRequests: 100
        maxRequestsPerConnection: 10
"""
    return _kubectl(["apply", "-f", "-"], stdin=dr)


def clear(namespace: str, service: str) -> tuple[bool, str]:
    ok1, o1 = _kubectl(["-n", namespace, "delete", "virtualservice",
                        f"ca-timeout-{service}", "--ignore-not-found"])
    ok2, o2 = _kubectl(["-n", namespace, "delete", "destinationrule",
                        f"ca-breaker-{service}", "--ignore-not-found"])
    return ok1 and ok2, o1 + o2
