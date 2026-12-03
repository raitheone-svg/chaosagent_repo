# Repo control & verification log

Maintained by the assistant on the user's Mac (folder shared into the session).

## Verified on this machine (device: akhileshs-macbook-local)
- Python 3.10.12. `numpy`, `matplotlib`, `PyYAML` present; `scipy` absent in the
  bridge VM, so `analysis/analyze.py` now ships a pure-Python Mann-Whitney U
  fallback (normal approx, tie-corrected) and needs no scipy.
- Phase 1 reproduced end to end from seed 20260129:
  `sim/simulate.py` -> `analysis/analyze.py` -> `analysis/make_figures.py`.
  Results identical to the shipped baseline (B5 > B2/B3 large A12; B5 > B4 medium
  on discovery & tail latency; only B4 executes unsafe mutations, B5 blocks all).

## IMPORTANT: where each phase runs
- **Phase 1 (synthetic)** runs here/anywhere. Already validated.
- **Phase 2 (real cluster)** CANNOT run through the Claude bridge: the bridge is a
  locked-down Linux VM with no Docker/kind/kubectl/helm/k6 and a restricted
  network. Phase 2 must be run by you in a **native macOS Terminal** with Docker
  Desktop running. Commands are in `docs/EXPERIMENT.md`. The assistant will then
  process the resulting `results/real/` files and transcribe them into the paper.

## Integrity line (unchanged)
Synthetic outputs are watermarked and are for pipeline/design validation only.
Only Phase-2 real-cluster numbers go into the manuscript. See docs/EVIDENCE.md.
