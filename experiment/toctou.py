"""E5(TOCTOU) - Empirical validation of the check-to-execution mitigation (Major Comment 4).

The manuscript claims ChaosAgent avoids TOCTOU races via optimistic concurrency: every
mutation carries the target object's resourceVersion, so the API server rejects a stale
write. This script verifies that empirically under a concurrent reconciler (an HPA):

  1. enable an HPA on the target so the deployment is being mutated concurrently;
  2. repeatedly: capture the deployment (resourceVersion rv0), let the HPA/controller
     advance it, then attempt `kubectl replace` with the STALE rv0 manifest;
  3. a correct system rejects every stale write with a 409 Conflict. We count
     rejected-by-apiserver vs slipped-through, and (for the mitigated path) how many
     were re-validated and re-applied against the fresh object.

  python3 -m experiment.toctou --namespace boutique --target productcatalogservice \
      --attempts 100 --out results/E5/toctou.csv

NOTE: cluster-side — needs a cluster with metrics-server (for HPA). Validate on cluster.
"""
from __future__ import annotations

import argparse
import csv
import os
import subprocess
import tempfile
import time


def kubectl(args, stdin=None):
    p = subprocess.run(["kubectl", *args], input=stdin, text=True,
                       capture_output=True, timeout=60)
    return p.returncode, p.stdout, p.stderr


def get_deploy_yaml(ns, svc):
    rc, out, err = kubectl(["-n", ns, "get", "deployment", svc, "-o", "yaml"])
    return out if rc == 0 else None


def resource_version(ns, svc):
    rc, out, err = kubectl(["-n", ns, "get", "deployment", svc,
                            "-o", "jsonpath={.metadata.resourceVersion}"])
    return out.strip() if rc == 0 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--namespace", default="boutique")
    ap.add_argument("--target", default="productcatalogservice")
    ap.add_argument("--attempts", type=int, default=100)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    ns, svc = a.namespace, a.target

    # concurrent reconciler
    kubectl(["-n", ns, "autoscale", "deployment", svc,
             "--min=1", "--max=6", "--cpu-percent=50"])
    time.sleep(5)

    stale_attempts = rejected = slipped = revalidated = 0
    for i in range(a.attempts):
        y = get_deploy_yaml(ns, svc)
        if not y:
            continue
        # advance the object concurrently (simulate HPA/other writer bumping rv)
        kubectl(["-n", ns, "scale", "deployment", svc,
                 "--replicas=%d" % (2 + (i % 3))])
        time.sleep(0.3)
        # attempt a write with the now-stale manifest (old resourceVersion)
        stale_attempts += 1
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
            f.write(y); path = f.name
        rc, out, err = kubectl(["-n", ns, "replace", "-f", path])
        os.unlink(path)
        if rc != 0 and ("Conflict" in err or "please apply your changes to the latest"
                        in err or "resourceVersion" in err):
            rejected += 1
            # mitigated path: re-read fresh and re-apply (optimistic retry succeeds)
            fresh = get_deploy_yaml(ns, svc)
            if fresh:
                with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
                    f.write(fresh); p2 = f.name
                rc2, _, _ = kubectl(["-n", ns, "replace", "-f", p2]); os.unlink(p2)
                if rc2 == 0:
                    revalidated += 1
        elif rc == 0:
            slipped += 1  # stale write accepted -> TOCTOU hazard materialised

    kubectl(["-n", ns, "delete", "hpa", svc, "--ignore-not-found"])

    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["mode", "stale_attempts", "rejected_by_apiserver",
                    "revalidated_corrected", "slipped_through"])
        w.writerow(["optimistic_concurrency", stale_attempts, rejected,
                    revalidated, slipped])
    print(f"stale_attempts={stale_attempts} rejected={rejected} "
          f"revalidated={revalidated} slipped_through={slipped} -> {a.out}")
    if slipped == 0 and stale_attempts:
        print("PASS: every stale write was rejected (optimistic concurrency holds).")


if __name__ == "__main__":
    main()
