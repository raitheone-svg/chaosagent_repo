"""Aggregate per-run JSON results into the runbook CSV schema, with IQR.

Reads results/<label>/<baseline>/<ns>_rep_<r>.json (the schema written by
experiment/run_experiment.py) and emits:
  * E2_runs.csv   - one row per baseline x rep (the raw rows for stats.py)
  * summary.csv   - per-baseline median + IQR for each metric (reviewer asked for IQR)

  python3 analysis/to_csv.py --results results/real --out results/real
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import statistics as st

METRICS = ["distinct_defects", "avg_ms", "p95_ms", "p99_ms", "ttr_s",
           "overprovision_replica_s", "unsafe_executed", "unsafe_blocked"]
# map JSON keys -> runbook E2_runs.csv column names
COLMAP = {"distinct_defects": "distinct_signatures", "avg_ms": "avg_ms",
          "p95_ms": "p95_ms", "p99_ms": "p99_ms", "ttr_s": "ttr_s",
          "overprovision_replica_s": "overprov_rep_s"}


def iqr(xs):
    xs = sorted(x for x in xs if x is not None)
    if len(xs) < 2:
        return 0.0
    q = st.quantiles(xs, n=4)       # [Q1, Q2, Q3]
    return round(q[2] - q[0], 3)


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 3) if xs else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="results/real")
    ap.add_argument("--load", default="steady")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    out = a.out or a.results

    files = sorted(glob.glob(os.path.join(a.results, "*", "*.json")))
    runs = [json.load(open(f)) for f in files]
    if not runs:
        print("no result JSONs under", a.results); return

    # E2_runs.csv (raw rows)
    rows = []
    for r in runs:
        breach = 1 if r.get("distinct_defects", 0) else 0
        rows.append([r.get("namespace", "boutique"), r.get("baseline"), r.get("rep"),
                     a.load, breach, r.get("distinct_defects", 0),
                     r.get("avg_ms"), r.get("p95_ms"), r.get("p99_ms"),
                     r.get("ttr_s"), r.get("overprovision_replica_s")])
    with open(os.path.join(out, "E2_runs.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["app", "config", "seed", "load", "breach", "distinct_signatures",
                    "avg_ms", "p95_ms", "p99_ms", "ttr_s", "overprov_rep_s"])
        w.writerows(rows)

    # summary.csv (median + IQR per baseline per metric)
    bys = {}
    for r in runs:
        bys.setdefault(r.get("baseline"), []).append(r)
    with open(os.path.join(out, "summary.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["config", "n", "metric", "median", "iqr"])
        for b in sorted(bys):
            group = bys[b]
            for m in METRICS:
                vals = [g.get(m) for g in group]
                w.writerow([b, len(group), m, med(vals), iqr(vals)])
    print(f"wrote {out}/E2_runs.csv ({len(rows)} rows) and {out}/summary.csv "
          f"({len(bys)} baselines)")


if __name__ == "__main__":
    main()
