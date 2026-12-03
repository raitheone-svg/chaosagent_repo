"""Fetch / prepare the real workload trace (Azure Functions 2019 invocations).

The Azure Public Dataset is released under CC-BY-4.0 (data) and MIT (code):
https://github.com/Azure/AzurePublicDataset  (cite Shahrad et al., USENIX ATC 2020).
We do NOT redistribute the trace; this script downloads it and extracts a
normalized arrival series for the Workload Surge Profiler.

  # download the real trace (needs network egress to the Azure blob host)
  python3 datasets/fetch_azure.py --out datasets/azure

  # OR, offline: synthesize a bursty, non-stationary sample arrival series
  python3 datasets/fetch_azure.py --synthetic-sample --out datasets/azure

Output: datasets/azure/intensity.csv  (columns: second,intensity in [0,1]).
"""
from __future__ import annotations

import argparse
import csv
import math
import os
import random

# Documented day-1 invocation-counts file from AzureFunctionsDataset2019.
AZURE_URL = ("https://azurecloudpublicdataset2.blob.core.windows.net/"
             "azurepublicdatasetv2/azurefunctions_dataset2019/"
             "azurefunctions-dataset2019.tar.xz")


def synthesize(out_csv: str, seconds: int = 1200, seed: int = 20260129):
    """A diurnal + bursty, non-stationary arrival series (offline fallback)."""
    rng = random.Random(seed)
    rows = []
    for t in range(seconds):
        diurnal = 0.5 + 0.5 * math.sin(2 * math.pi * t / seconds)   # slow surge
        burst = 1.0 if rng.random() < 0.01 else 0.0                 # rare spikes
        noise = rng.gauss(0, 0.05)
        val = max(0.0, min(1.0, 0.25 + 0.6 * diurnal + 0.5 * burst + noise))
        rows.append((t, round(val, 4)))
    with open(out_csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["second", "intensity"])
        w.writerows(rows)
    print(f"wrote synthetic sample arrival series -> {out_csv} ({seconds}s)")


def download(out_dir: str):
    import urllib.request
    os.makedirs(out_dir, exist_ok=True)
    dest = os.path.join(out_dir, "azurefunctions-dataset2019.tar.xz")
    print(f"downloading Azure Functions 2019 trace ->\n  {AZURE_URL}")
    try:
        urllib.request.urlretrieve(AZURE_URL, dest)
        print(f"saved {dest}\nExtract it, then run datasets/prep_trace.py on the "
              "invocations_per_function_md.anon.d01.csv file.")
    except Exception as e:
        print(f"download failed ({e}).\nIf egress is blocked, download manually "
              f"from:\n  https://github.com/Azure/AzurePublicDataset\n"
              "then run datasets/prep_trace.py, or use --synthetic-sample.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="datasets/azure")
    ap.add_argument("--synthetic-sample", action="store_true",
                    help="generate a bursty sample arrival series offline")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    if args.synthetic_sample:
        synthesize(os.path.join(args.out, "intensity.csv"))
    else:
        download(args.out)


if __name__ == "__main__":
    main()
