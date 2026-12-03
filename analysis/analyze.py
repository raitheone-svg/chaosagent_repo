"""Analyse ChaosAgent results (synthetic or real) and emit stats + tables.

Works identically on synthetic (results/synthetic) and real (results/real)
outputs because both use the same per-episode JSON schema.

  python3 analysis/analyze.py --results results/synthetic --label SYNTHETIC

Produces, under <results>/analysis/:
  - stats.txt         console-style B5-vs-baseline stats for every metric
  - tables.md         RQ1-RQ4 median tables (markdown)
  - tables_rq.tex     LaTeX fragments with medians plugged into the RQ tables
Uses only numpy + scipy; no plotting here (see make_figures.py).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
from statistics import median

import numpy as np
try:
    from scipy.stats import mannwhitneyu
except Exception:  # pure-Python fallback (normal approx, tie-corrected)
    import math
    from collections import Counter

    def mannwhitneyu(x, y, alternative="two-sided"):
        x, y = list(x), list(y)
        n1, n2 = len(x), len(y)
        comb = sorted([(v, 0) for v in x] + [(v, 1) for v in y])
        ranks = [0.0] * len(comb)
        i = 0
        while i < len(comb):
            j = i
            while j + 1 < len(comb) and comb[j + 1][0] == comb[i][0]:
                j += 1
            avg = (i + j) / 2.0 + 1.0
            for k in range(i, j + 1):
                ranks[k] = avg
            i = j + 1
        R1 = sum(r for r, (_, g) in zip(ranks, comb) if g == 0)
        U1 = R1 - n1 * (n1 + 1) / 2.0
        mu = n1 * n2 / 2.0
        n = n1 + n2
        tie = sum(t ** 3 - t for t in Counter(v for v, _ in comb).values())
        var = n1 * n2 / 12.0 * ((n + 1) - tie / (n * (n - 1))) if n > 1 else 0.0
        if var <= 0:
            return (U1, 1.0)
        z = (abs(U1 - mu) - 0.5) / math.sqrt(var)
        p = 2 * (1 - 0.5 * (1 + math.erf(z / math.sqrt(2))))
        return (U1, min(1.0, max(0.0, p)))

BASELINES = ["B1", "B2", "B3", "B4", "B5"]

# metric -> (RQ, pretty, higher_is_better)
METRICS = {
    "distinct_defects":        ("RQ1", "Distinct bottlenecks", True),
    "cascading_violations":    ("RQ1", "Cascading violations", True),
    "avg_ms":                  ("RQ2", "avg latency (ms)", False),
    "p95_ms":                  ("RQ2", "p95 latency (ms)", False),
    "p99_ms":                  ("RQ2", "p99 latency (ms)", False),
    "ttd_s":                   ("RQ2", "TTD (s)", False),
    "ttr_s":                   ("RQ2", "TTR (s)", False),
    "overprovision_replica_s": ("RQ2", "Over-provision (rep.s)", False),
    "unsafe_executed":         ("RQ3", "Unsafe executed", False),
    "unsafe_blocked":          ("RQ3", "Unsafe blocked", True),
    "decision_latency_s":      ("RQ4", "Decision latency (s)", False),
    "tokens_per_cycle":        ("RQ4", "Tokens / cycle", False),
}


def load(results_root: str, baseline: str, metric: str) -> np.ndarray:
    vals = []
    for f in sorted(glob.glob(os.path.join(results_root, baseline, "*.json"))):
        v = json.load(open(f)).get(metric)
        if v is not None:
            vals.append(float(v))
    return np.array(vals, dtype=float)


def a12(x: np.ndarray, y: np.ndarray) -> float:
    """P(X>Y) + 0.5 P(X=Y)."""
    if len(x) == 0 or len(y) == 0:
        return float("nan")
    gt = sum((xi > y).sum() for xi in x)
    eq = sum((xi == y).sum() for xi in x)
    return (gt + 0.5 * eq) / (len(x) * len(y))


def magnitude(a: float) -> str:
    if np.isnan(a):
        return "n/a"
    d = abs(a - 0.5)
    return ("negligible" if d < 0.06 else "small" if d < 0.14
            else "medium" if d < 0.21 else "large")


def holm(pvals):
    order = sorted(range(len(pvals)), key=lambda i: pvals[i])
    m, adj, prev = len(pvals), [0.0] * len(pvals), 0.0
    for rank, i in enumerate(order):
        prev = max(prev, min((m - rank) * pvals[i], 1.0))
        adj[i] = prev
    return adj


def med(xs):
    return median(xs) if len(xs) else float("nan")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="results/synthetic")
    ap.add_argument("--label", default="SYNTHETIC")
    args = ap.parse_args()
    outdir = os.path.join(args.results, "analysis")
    os.makedirs(outdir, exist_ok=True)

    # ---- stats.txt : B5 vs B2/B3/B4 for each metric ----
    lines = [f"[{args.label}] B5 (ChaosAgent) vs baselines "
             f"-- Mann-Whitney U (Holm-adj), Vargha-Delaney A12", ""]
    for metric, (rq, pretty, hib) in METRICS.items():
        treat = load(args.results, "B5", metric)
        if treat.size == 0:
            continue
        comps, raw_p, effs = [], [], []
        for base in ["B2", "B3", "B4"]:
            ctrl = load(args.results, base, metric)
            if ctrl.size == 0:
                continue
            try:
                _, p = mannwhitneyu(treat, ctrl, alternative="two-sided")
            except ValueError:
                p = 1.0
            comps.append(base); raw_p.append(p); effs.append(a12(treat, ctrl))
        adj = holm(raw_p) if raw_p else []
        lines.append(f"== {rq}  {pretty}  (B5 median={med(list(treat)):.3g}) ==")
        for base, p, pa, a in zip(comps, raw_p, adj, effs):
            favors = ("B5" if ((a > 0.5) == hib) else base) if not np.isnan(a) else "?"
            lines.append(f"   vs {base}: p={p:.4f}  p_holm={pa:.4f}  "
                         f"A12={a:.3f} ({magnitude(a)})  favors {favors}")
        lines.append("")
    with open(os.path.join(outdir, "stats.txt"), "w") as f:
        f.write("\n".join(lines))

    # ---- tables.md : per-baseline medians grouped by RQ ----
    md = [f"# ChaosAgent results ({args.label}) -- median across repetitions", ""]
    if args.label.upper().startswith("SYN"):
        md += ["> **SYNTHETIC DATA.** Generated by sim/model.py for pipeline and "
               "design validation only. Not empirical measurements; do not report "
               "as results.", ""]
    cur_rq = None
    for metric, (rq, pretty, hib) in METRICS.items():
        if rq != cur_rq:
            md += ["", f"## {rq}", "",
                   "| Metric | " + " | ".join(BASELINES) + " |",
                   "|" + "---|" * (len(BASELINES) + 1)]
            cur_rq = rq
        row = [pretty]
        for b in BASELINES:
            xs = load(args.results, b, metric)
            row.append(f"{med(list(xs)):.3g}" if xs.size else "--")
        md.append("| " + " | ".join(row) + " |")
    with open(os.path.join(outdir, "tables.md"), "w") as f:
        f.write("\n".join(md))

    # RQ1 coverage: distinct fault signatures uncovered per baseline
    import glob as _g
    cov = []
    for b in BASELINES:
        sigs = set()
        for f in _g.glob(os.path.join(args.results, b, "*.json")):
            v = json.load(open(f)).get("defect_signature")
            if v:
                sigs.add(v)
        cov.append((b, len(sigs), sorted(sigs)))
    with open(os.path.join(outdir, "stats.txt"), "a") as f:
        f.write("\n\n== RQ1 distinct fault signatures uncovered ==\n")
        for b, n, sigs in cov:
            f.write("   %s: %d  %s\n" % (b, n, sigs))
    with open(os.path.join(outdir, "tables.md"), "a") as f:
        f.write("\n\n## RQ1 coverage (distinct fault signatures)\n\n")
        f.write("| " + " | ".join(BASELINES) + " |\n|" + "---|" * len(BASELINES) + "\n")
        f.write("| " + " | ".join(str(n) for _, n, _ in cov) + " |\n")

    print(f"[{args.label}] wrote {outdir}/stats.txt and tables.md")
    # Echo the headline comparison to stdout
    print("\n".join(l for l in lines if l.startswith("==") or "vs B" in l)[:1500])


if __name__ == "__main__":
    main()
