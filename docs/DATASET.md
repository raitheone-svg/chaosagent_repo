# Dataset choice and licensing

## Chosen real dataset: Azure Functions 2019 invocation trace

**Why this one.** The experiment needs a *real, non-stationary workload arrival
series* to drive surge load. The Azure Functions 2019 trace records per-function
invocation counts per minute over two weeks of Microsoft Azure's production
FaaS, which aggregate into a clean, bursty, peak-inclusive arrival series — a
strong surrogate for the demand surges the paper targets. It is widely used,
openly licensed, and downloadable without any credentialed access or DUA.

- Source: https://github.com/Azure/AzurePublicDataset
- License: **CC-BY-4.0** (data) + MIT (code) — free to use with attribution.
- Cite: M. Shahrad et al., "Serverless in the Wild: Characterizing and
  Optimizing the Serverless Workload at a Large Cloud Provider," USENIX ATC 2020.

We do **not** redistribute the trace; `datasets/fetch_azure.py` downloads it and
`datasets/prep_trace.py` extracts `intensity.csv`.

## Secondary / alternative open traces (all non-paywalled)

| Dataset | License | Fit | Note |
|---|---|---|---|
| Alibaba cluster microservices trace 2021/2022 | open for research | arrivals + call graph | heavier to parse; good for dependency graph G |
| Google cluster-usage traces | open (CC-BY) | task arrivals | infra, not request-level |
| WorldCup98 / NASA-HTTP web logs | public domain | request arrivals | truly license-free; older, web-tier |

If a reviewer objects to CC-BY attribution, the public-domain WorldCup98 or
NASA-HTTP logs give a purely license-free fallback (use `prep_trace.py --raw`).

## On clinical data (important)

There is **no openly-licensed real *clinical microservice workload* trace**.
Real patient datasets (MIMIC-III/IV, eICU) are **credentialed** (PhysioNet DUA)
— not "non-licensed" — and are patient *records*, not service workloads, so they
do not fit this experiment and are deliberately not used.

The healthcare framing is therefore carried by: (1) the testbed configuration
(PHI-shaped protected targets, Invariant I5), (2) optionally a Synthea-seeded
FHIR/IoMT testbed (synthetic patients, no PHI; see `docs/EXPERIMENT.md`), and
(3) the surge workload above. This boundary is stated as an external-validity
threat in the manuscript — the honest and reviewer-defensible position.
