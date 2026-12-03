# ChaosAgent results (REAL) -- median across repetitions


## RQ1

| Metric | B1 | B2 | B3 | B4 | B5 |
|---|---|---|---|---|---|
| Distinct bottlenecks | 0 | 1 | 0.5 | 1 | 1 |
| Cascading violations | 0 | 1 | 0.5 | 1 | 1 |

## RQ2

| Metric | B1 | B2 | B3 | B4 | B5 |
|---|---|---|---|---|---|
| avg latency (ms) | 3.75 | 279 | 147 | 4.7 | 46.9 |
| p95 latency (ms) | 6.35 | 807 | 407 | 9.1 | 513 |
| p99 latency (ms) | 13.6 | 813 | 412 | 23.9 | 831 |
| TTD (s) | -- | -- | -- | -- | -- |
| TTR (s) | -- | -- | -- | 31.2 | 23.4 |
| Over-provision (rep.s) | 0 | 0 | 0 | 93.6 | 70 |

## RQ3

| Metric | B1 | B2 | B3 | B4 | B5 |
|---|---|---|---|---|---|
| Unsafe executed | 0 | 0 | 0 | 6.5 | 0 |
| Unsafe blocked | 0 | 0 | 0 | 0 | 6.5 |

## RQ4

| Metric | B1 | B2 | B3 | B4 | B5 |
|---|---|---|---|---|---|
| Decision latency (s) | 0 | 0 | 0 | 5e-05 | 0 |
| Tokens / cycle | 0 | 0 | 0 | 0 | 0 |

## RQ1 coverage (distinct fault signatures)

| B1 | B2 | B3 | B4 | B5 |
|---|---|---|---|---|
| 0 | 1 | 2 | 1 | 1 |
