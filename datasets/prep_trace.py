"""Extract a normalized arrival series from a raw trace into intensity.csv.

Works on the Azure Functions 2019 "invocations_per_function_md" files (one row
per function, one column per minute of the day) by summing invocations across
functions per minute; or on any CSV with a timestamp column (pass --ts-col).

Run isolated so a planted module in the (untrusted) dataset dir can't be imported:
  python3 -I datasets/prep_trace.py --azure-invocations <file.csv> --out datasets/azure/intensity.csv
  python3 -I datasets/prep_trace.py --raw <file.csv> --ts-col timestamp --out out.csv
"""
from __future__ import annotations

import argparse
import csv
import sys


def from_azure_invocations(path: str, out: str):
    """Sum per-minute invocation columns across all functions -> arrival series."""
    with open(path, newline="") as f:
        reader = csv.reader(f)
        header = next(reader)
        # minute columns are the trailing integer-named columns ("1".."1440")
        minute_idx = [i for i, h in enumerate(header) if h.strip().isdigit()]
        totals = [0.0] * len(minute_idx)
        for row in reader:
            for j, i in enumerate(minute_idx):
                try:
                    totals[j] += float(row[i])
                except (ValueError, IndexError):
                    pass
    peak = max(totals) or 1.0
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["second", "intensity"])
        for k, v in enumerate(totals):
            w.writerow([k * 60, round(v / peak, 4)])  # minute buckets -> seconds
    print(f"wrote {out}: {len(totals)} minute-buckets, peak {int(peak)} invocations/min")


def from_raw(path: str, ts_col: str, out: str):
    import collections
    counts = collections.Counter()
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            try:
                counts[int(float(row[ts_col]))] += 1
            except (ValueError, KeyError):
                pass
    if not counts:
        print("no timestamps parsed; check --ts-col"); sys.exit(1)
    t0, t1 = min(counts), max(counts)
    series = [counts.get(t, 0) for t in range(t0, t1 + 1)]
    peak = max(series) or 1
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["second", "intensity"])
        for k, v in enumerate(series):
            w.writerow([k, round(v / peak, 4)])
    print(f"wrote {out}: {len(series)}s, peak {peak} req/s")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--azure-invocations")
    ap.add_argument("--raw")
    ap.add_argument("--ts-col", default="timestamp")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    if args.azure_invocations:
        from_azure_invocations(args.azure_invocations, args.out)
    elif args.raw:
        from_raw(args.raw, args.ts_col, args.out)
    else:
        ap.error("pass --azure-invocations or --raw")


if __name__ == "__main__":
    main()
