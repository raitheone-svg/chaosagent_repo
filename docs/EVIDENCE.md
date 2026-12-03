# From results to manuscript evidence (and what clears peer review)

## The integrity line (non-negotiable)

- **Phase-1 (synthetic)** evidence validates the *method and analysis pipeline*.
  It may be described in the paper **only** as a design/sanity check, explicitly
  labelled synthetic, if at all. It must never populate the empirical RQ tables.
- **Phase-2 (real)** evidence — measured on the `kind` cluster under the Azure
  trace — is what goes into the RQ1–RQ4 result tables and figures.

Presenting synthetic numbers as measured results is fabrication and will (rightly)
sink the paper. This repo watermarks synthetic outputs to make the line obvious.

## What a reviewer at this venue will look for

1. **Real system, real faults.** Phase-2 on `kind` with Chaos Mesh satisfies
   this. Report cluster/tool/model versions and the exact SLO thresholds.
2. **Adequate baselines.** B1–B5 isolate each claim; B4-vs-B5 is the ablation
   that justifies the deterministic critic (RQ3).
3. **Statistics done right.** Non-parametric test (Mann–Whitney U), effect sizes
   (Vargha–Delaney A12), multiple-comparison correction (Holm), N≥20 reps,
   medians + IQR. The pipeline already emits all of this.
4. **Threats to validity** stated honestly — especially the surrogate
   (non-clinical) testbed and the workload-trace domain gap (see DATASET.md).
5. **Reproducibility** — seeded, scripted, open data, this repo archived
   (GitHub + Zenodo DOI).

## Step-by-step to the camera-ready evidence

1. Run Phase-1; confirm the design recovers the effects (it does, by construction,
   if your hypotheses hold — this tells you the *analysis* is sound).
2. Stand up the Phase-2 testbed (`docs/EXPERIMENT.md`), fetch the real trace.
3. Run `./run_real.sh` for N≥20 reps across B1–B5 on both testbeds.
4. Take `results/real/analysis/stats.txt` and `tables.md` and transcribe the
   medians, p-values, and A12 into the manuscript's `\rr{...}` placeholder cells.
5. Use `results/real/analysis/figures/` (no watermark) as the paper figures.
6. Write the Results prose from the actual numbers; keep claims to what is
   significant after Holm correction.

## Honest expectation setting

This repo gets you *reproducible, publication-grade machinery* and the full
synthetic validation today. It **cannot** manufacture real empirical evidence —
that requires actually running Phase-2 on your Mac. Budget a day for the first
clean Phase-2 run. Once you grant repo/data access, the Phase-2 run and the
transcription of real numbers into the manuscript can be done end to end.
