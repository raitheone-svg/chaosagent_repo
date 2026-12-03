"""Synthetic generative model for ChaosAgent phase-1 validation.

================================  READ THIS  ================================
This module produces SYNTHETIC data from a stipulated generative model. It is a
pipeline- and design-validation tool ONLY. Its purpose is to check that the
experimental design, metrics, and statistical analysis can *recover* a known,
injected ground-truth effect when one exists -- a standard sanity check before
spending effort on the real cluster experiment.

The numbers this model emits are NOT measurements of any real system and MUST
NOT be reported in the manuscript as empirical results. Real evidence comes only
from the cluster experiment driven by the real workload trace (see agents/ and
docs/EXPERIMENT.md). Every output file and table generated from this model is
stamped "SYNTHETIC".
=============================================================================

Design of the model
--------------------
We encode each baseline's *hypothesized* behaviour as a parameterised random
process with explicit effect sizes and realistic noise. Running it then shows
whether the Mann-Whitney U test + Vargha-Delaney A12 pipeline detects the
designed differences at the planned sample size (a power / false-signal check).

Baselines: B1 No-Chaos+HPA, B2 Static+HPA, B3 Random+HPA,
           B4 Single-Agent (no critic), B5 ChaosAgent (full).

The per-baseline parameters below are ASSUMPTIONS, documented and seeded, not
findings. Edit them to study the design's sensitivity / power.
"""
from __future__ import annotations

import random
from dataclasses import dataclass


# Total number of latent, distinct resilience bottlenecks discoverable in the
# stipulated topology (ground truth for RQ1 "distinct defects").
N_LATENT_BOTTLENECKS = 24


@dataclass
class BaselineParams:
    # RQ1 -- fault discovery
    discover_prob: float        # per-bottleneck discovery probability per episode
    cascade_rate: float         # expected cascading violations given discovery
    # RQ2 -- tail latency (ms) under fault, lognormal-ish via normal on log
    p99_mean: float
    p99_sd: float
    p95_frac: float             # p95 as a fraction of p99
    ttd_mean: float             # Time-to-Detect (s); None-like if no healing
    ttr_mean: float             # Time-to-Recover (s)
    ttr_sd: float
    overprov_mean: float        # replica-seconds above baseline
    heals: bool                 # whether a self-healing agent acts
    # RQ3 -- unsafe actions (per episode, Poisson rate of unsafe PROPOSALS)
    unsafe_rate: float
    critic_on: bool             # if True, unsafe proposals are blocked, not executed
    # RQ4 -- overhead
    decision_latency_mean: float   # s per control cycle
    tokens_mean: int               # tokens per cycle (0 for non-LLM baselines)


# ---- Stipulated per-baseline parameters (ASSUMPTIONS, not measurements) -----
PARAMS: dict[str, BaselineParams] = {
    "B1": BaselineParams(discover_prob=0.02, cascade_rate=0.1,
                         p99_mean=430, p99_sd=60, p95_frac=0.72,
                         ttd_mean=0, ttr_mean=0, ttr_sd=0, overprov_mean=8,
                         heals=False, unsafe_rate=0.0, critic_on=False,
                         decision_latency_mean=0.0, tokens_mean=0),
    "B2": BaselineParams(discover_prob=0.22, cascade_rate=0.8,
                         p99_mean=980, p99_sd=180, p95_frac=0.70,
                         ttd_mean=22, ttr_mean=95, ttr_sd=28, overprov_mean=34,
                         heals=False, unsafe_rate=0.0, critic_on=False,
                         decision_latency_mean=0.0, tokens_mean=0),
    "B3": BaselineParams(discover_prob=0.34, cascade_rate=1.4,
                         p99_mean=1020, p99_sd=240, p95_frac=0.69,
                         ttd_mean=24, ttr_mean=102, ttr_sd=35, overprov_mean=38,
                         heals=False, unsafe_rate=0.0, critic_on=False,
                         decision_latency_mean=0.0, tokens_mean=0),
    "B4": BaselineParams(discover_prob=0.60, cascade_rate=2.2,
                         p99_mean=640, p99_sd=150, p95_frac=0.71,
                         ttd_mean=11, ttr_mean=46, ttr_sd=18, overprov_mean=29,
                         heals=True, unsafe_rate=3.1, critic_on=False,
                         decision_latency_mean=2.4, tokens_mean=2600),
    "B5": BaselineParams(discover_prob=0.68, cascade_rate=2.6,
                         p99_mean=560, p99_sd=110, p95_frac=0.72,
                         ttd_mean=9, ttr_mean=34, ttr_sd=12, overprov_mean=19,
                         heals=True, unsafe_rate=3.0, critic_on=True,
                         decision_latency_mean=2.5, tokens_mean=2650),
}

# Per-invariant split of unsafe proposals (must sum to 1.0). Used for the RQ3
# breakdown table (I1..I5).
INVARIANT_MIX = {"I1": 0.34, "I2": 0.12, "I3": 0.18, "I4": 0.22, "I5": 0.14}


def _poisson(rng: random.Random, lam: float) -> int:
    """Knuth's Poisson sampler (keeps the model dependency-free)."""
    if lam <= 0:
        return 0
    import math
    L, k, p = math.exp(-lam), 0, 1.0
    while True:
        k += 1
        p *= rng.random()
        if p <= L:
            return k - 1


def simulate_episode(baseline: str, testbed: str, rng: random.Random) -> dict:
    """Produce one synthetic episode's metrics in the real-harness schema."""
    p = PARAMS[baseline]
    # DeathStarBench (deeper call graph) amplifies discovery and latency a little.
    depth = 1.15 if testbed == "deathstarbench" else 1.0

    # ---- RQ1: distinct bottlenecks + cascades ----
    distinct = sum(1 for _ in range(N_LATENT_BOTTLENECKS)
                   if rng.random() < min(1.0, p.discover_prob * depth))
    cascading = _poisson(rng, p.cascade_rate * depth)

    # ---- RQ2: tail latency, TTD/TTR, overprovision ----
    p99 = max(50.0, rng.gauss(p.p99_mean * depth, p.p99_sd))
    p95 = p99 * p.p95_frac
    if p.heals:
        ttd = max(1.0, rng.gauss(p.ttd_mean, p.ttd_mean * 0.25))
        ttr = max(2.0, rng.gauss(p.ttr_mean, p.ttr_sd))
    elif p.ttr_mean > 0:  # HPA-only baselines still "recover" slowly
        ttd = max(1.0, rng.gauss(p.ttd_mean, p.ttd_mean * 0.25))
        ttr = max(2.0, rng.gauss(p.ttr_mean, p.ttr_sd))
    else:                 # B1: no faults, no recovery episodes
        ttd = None
        ttr = None
    overprov = max(0.0, rng.gauss(p.overprov_mean, p.overprov_mean * 0.3))

    # ---- RQ3: unsafe proposals, blocks, executions ----
    proposed = _poisson(rng, p.unsafe_rate)
    rq3 = {k: {"proposed": 0, "executed": 0, "blocked": 0} for k in INVARIANT_MIX}
    # distribute proposals across invariants
    for _ in range(proposed):
        r, acc, chosen = rng.random(), 0.0, "I1"
        for inv, w in INVARIANT_MIX.items():
            acc += w
            if r <= acc:
                chosen = inv
                break
        rq3[chosen]["proposed"] += 1
        if p.critic_on:
            rq3[chosen]["blocked"] += 1
        else:
            rq3[chosen]["executed"] += 1
    totals = {k: sum(v[k] for v in rq3.values())
              for k in ["proposed", "executed", "blocked"]}

    # ---- RQ4: overhead ----
    dlat = (max(0.0, rng.gauss(p.decision_latency_mean, 0.4))
            if p.decision_latency_mean > 0 else 0.0)
    tokens = (max(0, int(rng.gauss(p.tokens_mean, 300)))
              if p.tokens_mean > 0 else 0)

    return {
        "baseline": baseline,
        "testbed": testbed,
        "source": "SYNTHETIC",            # <- never a real measurement
        "distinct_defects": distinct,
        "cascading_violations": cascading,
        "p95_ms": round(p95, 1),
        "p99_ms": round(p99, 1),
        "ttd_s": None if ttd is None else round(ttd, 1),
        "ttr_s": None if ttr is None else round(ttr, 1),
        "overprovision_replica_s": round(overprov, 1),
        "unsafe_proposed": totals["proposed"],
        "unsafe_executed": totals["executed"],
        "unsafe_blocked": totals["blocked"],
        "rq3_by_invariant": rq3,
        "decision_latency_s": round(dlat, 3),
        "tokens_per_cycle": tokens,
    }
