"""Compare equivalent FIFO simulations in Python, through queue calls, and in Rust."""

import argparse
import gc
import json
import math
import random
from pathlib import Path
from time import perf_counter_ns

from collections import deque
from datetime import datetime, timezone
from ffi_probe import PyRequestQueue, simulate_fifo

import benchmark_local_queue as common


U64_MAX = 2**64 - 1


def simulate_python(requests):
    """Reference for valid u64 fixtures; return all four fields for every record."""
    queue = deque(requests)
    records = []
    now_ms = 0
    while queue:
        id, arrival_ms, duration_ms = queue.popleft()
        start_ms = max(now_ms, arrival_ms)
        finish_ms = start_ms + duration_ms
        if finish_ms > U64_MAX:
            raise OverflowError("finish_ms exceeds u64")
        records.append((id, start_ms, finish_ms, start_ms - arrival_ms))
        now_ms = finish_ms
    return records


def simulate_hybrid(requests):
    """Keep timing arithmetic in Python while calling the Rust queue per item."""
    queue = PyRequestQueue()
    for id, arrival_ms, duration_ms in requests:
        queue.enqueue(id, arrival_ms, duration_ms)
    records = []
    now_ms = 0
    for _ in range(len(requests)):
        id, arrival_ms, duration_ms = queue.dequeue()
        start_ms = max(now_ms, arrival_ms)
        finish_ms = start_ms + duration_ms
        if finish_ms > U64_MAX:
            raise OverflowError("finish_ms exceeds u64")
        records.append((id, start_ms, finish_ms, start_ms - arrival_ms))
        now_ms = finish_ms
    return records


MODES = {
    "python_reference": simulate_python,
    "rust_queue_python_simulation": simulate_hybrid,
    "rust_bulk_simulation": simulate_fifo,
}


def run_sample(mode, requests, expected, cycles):
    simulate = MODES[mode]
    total_ns = 0
    gc_was_enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(cycles):
            start = perf_counter_ns()
            records = simulate(requests)
            total_ns += perf_counter_ns() - start
            if records != expected:
                raise AssertionError("Simulation changed record values or FIFO order")
            del records
    finally:
        if gc_was_enabled:
            gc.enable()
    return total_ns


def write_summary(path, summary):
    lines = ["# FIFO simulation measurements", "",
             "Median [Q1, Q3] ns/request for the complete call; lower is faster.",
             "Includes input loading, simulation, and complete Python output records.",
             "Quartiles describe trials, not confidence intervals.", "",
             "| Requests | Mode | Median [Q1, Q3] | CV (%) |",
             "| ---: | --- | ---: | ---: |"]
    for row in summary:
        lines.append(f"| {row['queue_size']} | {row['mode']} | "
                     f"{row['median_ns_per_request']:.2f} "
                     f"[{row['q1_ns_per_request']:.2f}, {row['q3_ns_per_request']:.2f}] | "
                     f"{row['cv_percent']:.2f} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_comparisons(path, summary):
    times = {}
    for row in summary:
        times[(row["queue_size"], row["mode"])] = row["median_ns_per_request"]
    rows = []
    for count in sorted(set(row["queue_size"] for row in summary)):
        python = times[(count, "python_reference")]
        hybrid = times[(count, "rust_queue_python_simulation")]
        bulk = times[(count, "rust_bulk_simulation")]
        rows.append({"queue_size": count, "python_over_rust_bulk": python / bulk,
                     "hybrid_over_rust_bulk": hybrid / bulk, "hybrid_over_python": hybrid / python})
    common.write_csv(path, rows)


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[100, 1000, 10000, 100000])
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--trials", type=int, default=9)
    parser.add_argument("--min-sample-ms", type=float, default=5.0)
    parser.add_argument("--seed", type=int, default=263)
    parser.add_argument("--output", required=True)
    parser.add_argument("--release-library", default=str(common.ROOT / "target/ffi-probe/release/ffi_probe.dll"))
    args = parser.parse_args()
    if min(args.sizes) < 1 or args.warmups < 1 or args.trials < 3:
        parser.error("Use positive sizes, at least one warm-up, and at least three trials")
    if not math.isfinite(args.min_sample_ms) or args.min_sample_ms <= 0:
        parser.error("--min-sample-ms must be finite and positive")
    args.sizes = sorted(set(args.sizes))
    return args


def main():
    args = parse_args()
    extension = common.loaded_extension_path()
    release_library = Path(args.release_library).resolve()
    if not release_library.is_file() or common.file_hash(extension) != common.file_hash(release_library):
        raise SystemExit("Rebuild and install the release extension before benchmarking")
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=False)
    metadata = common.environment(args, extension, release_library, extra_sources=[
        "benchmarks/benchmark_simulation.py", "benchmarks/tests/test_simulation_benchmark.py",
        "ffi_probe/tests/test_simulation.py",
    ])
    metadata["workload"] = "Full FIFO simulation: common Python inputs to complete Python records"
    metadata["timing_scope"] = {
        "included": ["queue construction/loading", "simulation", "output allocation/conversion", "function call"],
        "excluded": ["fixture generation", "record validation", "final output teardown"],
        "note": "All modes check finish overflow. Rust bulk also checks while loading before running the unchanged simulator. Numeric inputs are valid u64 fixtures.",
    }
    metadata_path = output / "environment.json"
    metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    inputs = {}
    expected = {}
    cases = []
    cycles = {}
    for count in args.sizes:
        inputs[count] = [(index + 1000, (index * 17) % 100003, (index * 13) % 997)
                         for index in range(count)]
        expected[count] = simulate_python(inputs[count])
        for mode in MODES:
            case = (count, mode)
            cases.append(case)
            elapsed = run_sample(mode, inputs[count], expected[count], 1)
            cycles[case] = min(10000, max(1, math.ceil(args.min_sample_ms * 1e6 / max(elapsed, 1))))
    metadata["calibration"] = [{"queue_size": count, "mode": mode, "cycles": cycles[(count, mode)]}
                               for count, mode in cases]
    rows = []
    rng = random.Random(args.seed)
    for round_index in range(args.warmups + args.trials):
        stage = "warmup" if round_index < args.warmups else "measured"
        trial = round_index + 1 if stage == "warmup" else round_index - args.warmups + 1
        order = cases.copy()
        rng.shuffle(order)
        for order_index, (count, mode) in enumerate(order):
            cycle_count = cycles[(count, mode)]
            elapsed = run_sample(mode, inputs[count], expected[count], cycle_count)
            rows.append({"stage": stage, "trial": trial, "order_index": order_index,
                         "queue_size": count, "mode": mode,
                         "batch_size": count if mode == "rust_bulk_simulation" else 1,
                         "input_layout": "complete_pipeline", "operation": "simulate",
                         "cycles": cycle_count, "total_requests": count * cycle_count,
                         "python_to_rust_calls": cycle_count * (1 if mode == "rust_bulk_simulation" else
                             2 * count + 1 if mode == "rust_queue_python_simulation" else 0),
                         "elapsed_ns": elapsed, "ns_per_request": elapsed / (count * cycle_count)})
        common.write_csv(output / "raw.csv", rows)
        print(f"{stage} {trial}: {len(cases)} simulation cases checked and saved", flush=True)
    summary = common.summarize(rows)
    common.write_csv(output / "summary.csv", summary)
    write_comparisons(output / "comparisons.csv", summary)
    write_summary(output / "summary.md", summary)
    metadata["finished_utc"] = datetime.now(timezone.utc).isoformat()
    metadata["raw_rows"] = len(rows)
    metadata["case_count"] = len(cases)
    metadata["status"] = "complete"
    metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(f"Saved simulation results to {output}")


if __name__ == "__main__":
    main()
