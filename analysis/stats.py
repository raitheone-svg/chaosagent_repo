"""Statistical analysis for RQ1-RQ4.

Compares B5 (ChaosAgent) against each baseline on a chosen metric using the
two-sided Mann-Whitney U test and the Vargha-Delaney A12 effect size, with
Holm-Bonferroni correction across the family of comparisons.

Usage:
  python3 analysis/stats.py distinct_defects
  python3 analysis/stats.py p99_ms
"""
from __future__ import annotations

import glob
import json
import sys

import numpy as np
from scipy.stats import mannwhitneyu


def load(baseline: str, metric: str) -> np.ndarray:
    vals = []
    for f in sorted(glob.glob(f"results/{baseline}/rep_*.json")):
        v = json.load(open(f)).get(metric)
        if v is not None:
            vals.append(float(v))
    return np.array(vals, dtype=float)


def a12(x: np.ndarray, y: np.ndarray) -> float:
    """Vargha-Delaney A12 = P(X>Y) + 0.5 P(X=Y)."""
    gt = sum((xi > y).sum() for xi in x)
    eq = sum((xi == y).sum() for xi in x)
    return (gt + 0.5 * eq) / (len(x) * len(y))


def magnitude(a: float) -> str:
    d = abs(a - 0.5)
    if d < 0.06:
        return "negligible"
    if d < 0.14:
        return "small"
    if d < 0.21:
        return "medium"
    return "large"


def holm(pvals: list[float]) -> list[float]:
    """Holm-Bonferroni adjusted p-values."""
    order = sorted(range(len(pvals)), key=lambda i: pvals[i])
    m = len(pvals)
    adj = [0.0] * m
    prev = 0.0
    for rank, i in enumerate(order):
        val = (m - rank) * pvals[i]
        prev = max(prev, min(val, 1.0))
        adj[i] = prev
    return adj


def main():
    metric = sys.argv[1] if len(sys.argv) > 1 else "distinct_defects"
    treat = load("B5", metric)
    if treat.size == 0:
        print(f"no B5 results for metric '{metric}'")
        return

    comparisons, raw_p, effects = [], [], []
    for base in ["B2", "B3", "B4"]:
        ctrl = load(base, metric)
        if ctrl.size == 0:
            continue
        try:
            _, p = mannwhitneyu(treat, ctrl, alternative="two-sided")
        except ValueError:
            p = 1.0
        comparisons.append(base)
        raw_p.append(p)
        effects.append(a12(treat, ctrl))

    adj_p = holm(raw_p)
    print(f"metric: {metric}   (B5 n={treat.size})")
    print(f"{'vs':<6}{'p(raw)':>10}{'p(Holm)':>10}{'A12':>8}  magnitude")
    for base, p, pa, a in zip(comparisons, raw_p, adj_p, effects):
        print(f"{base:<6}{p:>10.4f}{pa:>10.4f}{a:>8.3f}  {magnitude(a)}")


if __name__ == "__main__":
    main()
