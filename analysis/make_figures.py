"""Generate boxplot figures for the RQ metrics (synthetic or real).

  python3 analysis/make_figures.py --results results/synthetic --label SYNTHETIC

Writes PNGs to <results>/analysis/figures/. A "SYNTHETIC" watermark is burned
into every figure produced from synthetic data so it can never be mistaken for
an empirical result.
"""
from __future__ import annotations

import argparse
import glob
import json
import os

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except Exception:
    plt = None

BASELINES = ["B1", "B2", "B3", "B4", "B5"]


def _boxplot(ax, data, labels):
    """Version-compatible boxplot: matplotlib>=3.9 renamed labels->tick_labels."""
    try:
        ax.boxplot(data, tick_labels=labels, showmeans=True)
    except TypeError:
        ax.boxplot(data, labels=labels, showmeans=True)
PANELS = [
    ("distinct_defects", "RQ1: Distinct bottlenecks", True),
    ("p99_ms", "RQ2: p99 latency (ms)", False),
    ("ttr_s", "RQ2: Time-to-Recover (s)", False),
    ("overprovision_replica_s", "RQ2: Over-provision (replica.s)", False),
    ("unsafe_executed", "RQ3: Unsafe mutations executed", False),
    ("decision_latency_s", "RQ4: Decision latency (s)", False),
]


def load(results_root, baseline, metric):
    vals = []
    for f in sorted(glob.glob(os.path.join(results_root, baseline, "*.json"))):
        v = json.load(open(f)).get(metric)
        if v is not None:
            vals.append(float(v))
    return vals


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="results/synthetic")
    ap.add_argument("--label", default="SYNTHETIC")
    args = ap.parse_args()
    if plt is None:
        print("matplotlib not available; skipping figures (install it on your Mac venv).")
        return
    figdir = os.path.join(args.results, "analysis", "figures")
    os.makedirs(figdir, exist_ok=True)

    synthetic = args.label.upper().startswith("SYN")

    # combined panel figure
    fig, axes = plt.subplots(2, 3, figsize=(13, 7))
    for ax, (metric, title, _) in zip(axes.flat, PANELS):
        data = [load(args.results, b, metric) for b in BASELINES]
        data = [d if d else [float("nan")] for d in data]
        _boxplot(ax, data, BASELINES)
        ax.set_title(title, fontsize=10)
        ax.grid(True, axis="y", alpha=0.3)
    fig.suptitle(f"ChaosAgent -- {args.label} "
                 + ("(synthetic: pipeline validation only)" if synthetic else ""),
                 fontsize=12)
    if synthetic:
        fig.text(0.5, 0.5, "SYNTHETIC", fontsize=90, color="gray",
                 alpha=0.12, ha="center", va="center", rotation=30)
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    out = os.path.join(figdir, "rq_panels.png")
    fig.savefig(out, dpi=130)
    print(f"[{args.label}] wrote {out}")

    # individual figures too
    for metric, title, _ in PANELS:
        f2, ax = plt.subplots(figsize=(5.5, 3.6))
        data = [load(args.results, b, metric) or [float("nan")] for b in BASELINES]
        _boxplot(ax, data, BASELINES)
        ax.set_title(title, fontsize=10)
        ax.grid(True, axis="y", alpha=0.3)
        if synthetic:
            ax.text(0.5, 0.5, "SYNTHETIC", transform=ax.transAxes, fontsize=34,
                    color="gray", alpha=0.13, ha="center", va="center", rotation=20)
        f2.tight_layout()
        f2.savefig(os.path.join(figdir, f"{metric}.png"), dpi=130)
        plt.close(f2)
    print(f"[{args.label}] wrote per-metric figures to {figdir}/")


if __name__ == "__main__":
    main()
