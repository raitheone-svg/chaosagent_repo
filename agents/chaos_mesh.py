"""Chaos Mesh driver and Kubernetes scaling.

Builds Chaos Mesh CRDs from ChaosAction and applies/deletes them with kubectl.
Replica scaling (for HealAction) uses `kubectl scale`. All cluster mutations go
through this module so the control loop stays declarative, and every call is
guarded so telemetry/cluster hiccups don't crash a run.
"""
from __future__ import annotations

import json
import subprocess

from .config import ChaosAction, HealAction


def _kubectl(args: list[str], stdin: str | None = None) -> tuple[bool, str]:
    try:
        p = subprocess.run(["kubectl", *args], input=stdin, text=True,
                           capture_output=True, timeout=60)
        return p.returncode == 0, (p.stdout + p.stderr).strip()
    except Exception as e:  # kubectl missing / cluster unreachable
        return False, str(e)


def build_crd(action: ChaosAction) -> dict:
    """Translate a ChaosAction into a Chaos Mesh CRD manifest."""
    spec: dict = {
        "mode": "fixed-percent",
        "value": str(int(action.replica_fraction * 100)),
        "selector": {
            "namespaces": [action.namespace],
            "labelSelectors": {"app": action.target_label},
        },
        "duration": f"{action.duration_s}s",
    }
    if action.crd_kind == "NetworkChaos":
        spec["action"] = action.action
        if action.action == "delay":
            spec["delay"] = {"latency": action.params.get("latency", "200ms")}
        elif action.action == "loss":
            spec["loss"] = {"loss": "25"}
    elif action.crd_kind == "PodChaos":
        spec["action"] = "pod-kill"
    elif action.crd_kind == "StressChaos":
        if action.action == "cpu":
            spec["stressors"] = {"cpu": {"workers": 1, "load": 80}}
        else:
            spec["stressors"] = {"memory": {"workers": 1, "size": "256MB"}}
    elif action.crd_kind == "IOChaos":
        spec["action"] = "latency"
        spec["delay"] = "100ms"
        spec["volumePath"] = "/data"

    return {
        "apiVersion": "chaos-mesh.org/v1alpha1",
        "kind": action.crd_kind,
        "metadata": {"name": action.name()[:60], "namespace": action.namespace},
        "spec": spec,
    }


def apply_chaos(action: ChaosAction, dry_run: bool = False) -> tuple[bool, str]:
    manifest = json.dumps(build_crd(action))
    if dry_run:
        return True, f"[dry-run] would apply {action.name()}"
    return _kubectl(["apply", "-f", "-"], stdin=manifest)


def clear_chaos(namespace: str, dry_run: bool = False) -> tuple[bool, str]:
    if dry_run:
        return True, "[dry-run] would clear chaos"
    return _kubectl(["-n", namespace, "delete",
                     "networkchaos,podchaos,stresschaos,iochaos", "--all"])


def current_replicas(namespace: str, service: str) -> int:
    ok, out = _kubectl(["-n", namespace, "get", "deployment", service,
                        "-o", "jsonpath={.spec.replicas}"])
    try:
        return int(out) if ok and out else 1
    except ValueError:
        return 1


def apply_scale(action: HealAction, replicas: int, dry_run: bool = False) -> tuple[bool, str]:
    if dry_run:
        return True, f"[dry-run] would scale {action.target} to {replicas}"
    return _kubectl(["-n", action.namespace, "scale",
                     f"deployment/{action.target}", f"--replicas={replicas}"])
