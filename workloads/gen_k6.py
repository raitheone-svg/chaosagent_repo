"""Turn a normalized intensity.csv into a k6 ramping-arrival-rate script.

  python3 -I workloads/gen_k6.py datasets/azure/intensity.csv 300 workloads/surge.js
                                  <intensity.csv>            <peak_rps> <out.js>
peak_rps = saturation factor kappa: calibrate so peaks push the system toward,
not past, collapse.
"""
from __future__ import annotations

import csv
import sys


def main():
    if len(sys.argv) != 4:
        print(__doc__); sys.exit(1)
    intensity, peak, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    vals = []
    with open(intensity, newline="") as f:
        for row in csv.DictReader(f):
            vals.append(float(row["intensity"]))
    # 10-second stages keep the script compact
    stages = []
    for i in range(0, len(vals), 10):
        tgt = max(1, int(vals[i] * peak))
        stages.append(f'    {{ duration: "10s", target: {tgt} }},')
    script = (
        'import http from "k6/http";\n'
        'export const options = {\n'
        '  scenarios: { surge: {\n'
        '    executor: "ramping-arrival-rate", startRate: 1, timeUnit: "1s",\n'
        '    preAllocatedVUs: 200, maxVUs: 1000,\n'
        '    stages: [\n' + "\n".join(stages) + '\n    ]\n'
        '  } }\n};\n'
        'export default function () { http.get(__ENV.TARGET_URL || "http://localhost:8080/"); }\n'
    )
    with open(out, "w") as f:
        f.write(script)
    print(f"wrote {out} with {len(stages)} stages, peak {peak} rps")


if __name__ == "__main__":
    main()
