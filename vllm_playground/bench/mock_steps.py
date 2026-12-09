#!/usr/bin/env python3
"""Summarize the per-step CPU timing of a mock-GPU run (mock_steps.csv, written by mock_gpu.py).

    python3 bench/mock_steps.py results/<experiment>/<run>

Writes mock_steps_summary.csv and mock_steps_summary.md into that run folder. Standard library only.

Each row of mock_steps.csv is one engine step. Only steps inside a run's measured window (from the
*_summary.csv: start_unix + warmup, for steady_window_s seconds) that continue at least one request from the
previous step are used, so idle waits between arrivals are left out. With the model mocked:
  cycle_ms   = one whole engine step: scheduler + worker + output processing (time between steps)
  worker_ms  = the worker's part: input prep, GPU copies, bookkeeping
  engine_ms  = cycle_ms - worker_ms: scheduler, KV block manager, engine-core output handling
"""
import csv
import glob
import json
import os
import statistics
import sys
from collections import defaultdict

BUCKETS = [(1, 1), (2, 4), (5, 8), (9, 16), (17, 32), (33, 64), (65, 128), (129, 10**9)]


def bucket(num_reqs):
    for low, high in BUCKETS:
        if low <= num_reqs <= high:
            return f"{low}" if low == high else (f"{low}+" if high == 10**9 else f"{low}-{high}")
    return "0"


def percentile(values, p):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(p / 100 * (len(ordered) - 1))))]


def windows(run_dir):
    """(label, start, end) of each measured window in the run folder."""
    result = []
    for path in sorted(glob.glob(os.path.join(run_dir, "*_summary.csv"))):
        if path.endswith("mock_steps_summary.csv"):
            continue
        info_path = path.replace("_summary.csv", "_run_info.json")
        args = json.load(open(info_path)).get("args", {}) if os.path.exists(info_path) else {}
        warmup = float(args.get("warmup") or 0)
        with open(path, newline="") as f:
            for row in csv.DictReader(f):
                start = float(row["start_unix"]) + warmup
                label = (row.get("scenario") or row.get("start") or "replay", row.get("rate", ""), row.get("rep", ""))
                result.append((label, start, start + float(row["steady_window_s"])))
    return result


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    run_dir = sys.argv[1]
    with open(os.path.join(run_dir, "mock_steps.csv"), newline="") as f:
        steps = [row for row in csv.DictReader(f) if row["cycle_ms"] and int(row["num_continuing_reqs"]) > 0]
    groups = defaultdict(list)  # (scenario, rate, batch bucket) -> steps; repeats pooled
    for (scenario, rate, _rep), start, end in windows(run_dir):
        for row in steps:
            if start <= float(row["unix_time"]) < end:
                groups[(scenario, rate, bucket(int(row["num_reqs"])))].append(row)

    order = {name: i for i, name in enumerate(bucket(low) for low, _ in BUCKETS)}
    rows = []
    for (scenario, rate, size), group in sorted(groups.items(), key=lambda kv: (kv[0][0], float(kv[0][1] or 0), order.get(kv[0][2], 99))):
        cycle = [float(r["cycle_ms"]) for r in group]
        worker = [float(r["worker_ms"]) for r in group]
        engine = [c - w for c, w in zip(cycle, worker)]
        out = {"scenario": scenario, "rate": rate, "batch_reqs": size, "steps": len(group)}
        for name, values in (("cycle_ms", cycle), ("worker_ms", worker), ("engine_ms", engine)):
            out[f"{name}_p50"] = statistics.median(values)
            out[f"{name}_p90"] = percentile(values, 90)
            out[f"{name}_p99"] = percentile(values, 99)
        out["us_per_req_p50"] = statistics.median(1000 * c / int(r["num_reqs"]) for c, r in zip(cycle, group))
        out["us_per_token_p50"] = statistics.median(1000 * c / max(1, int(r["num_scheduled_tokens"])) for c, r in zip(cycle, group))
        rows.append(out)
    if not rows:
        sys.exit(f"{run_dir}: no busy steps inside any measured window")

    with open(os.path.join(run_dir, "mock_steps_summary.csv"), "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    lines = ["# Per-step CPU cost with the model mocked", "",
             "Busy steps in each run's measured window, repeats pooled. Times in ms per engine step (p50 / p90);",
             "cycle = whole step, worker = input prep + GPU copies + bookkeeping, engine = cycle - worker.", "",
             "| Scenario | Rate | Batch (requests) | Steps | Cycle ms | Worker ms | Engine ms | µs / request | µs / token |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for r in rows:
        lines.append(f"| {r['scenario']} | {r['rate']} | {r['batch_reqs']} | {r['steps']} | "
                     f"{r['cycle_ms_p50']:.2f} / {r['cycle_ms_p90']:.2f} | {r['worker_ms_p50']:.2f} / {r['worker_ms_p90']:.2f} | "
                     f"{r['engine_ms_p50']:.2f} / {r['engine_ms_p90']:.2f} | {r['us_per_req_p50']:.0f} | {r['us_per_token_p50']:.1f} |")
    with open(os.path.join(run_dir, "mock_steps_summary.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"{len(rows)} rows -> {os.path.join(run_dir, 'mock_steps_summary.md')}")


if __name__ == "__main__":
    main()
