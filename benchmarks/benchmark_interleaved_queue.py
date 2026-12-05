"""Compare interleaved queue calls at maintained queue depths, without vLLM."""

import argparse
import gc
import json
import random
import sys
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter_ns

import benchmark_local_queue as common
from ffi_probe import PyRequestQueue


MODES = ("deque_single", "rust_single", "deque_batch", "rust_batch")


def make_cases(depths, burst_sizes):
    cases = []
    for depth in depths:
        actual_sizes = sorted(set(min(size, depth) for size in burst_sizes))
        for burst_size in actual_sizes:
            for mode in MODES:
                cases.append((depth, mode, burst_size, "interleaved_prepared"))
    return cases


def make_fixture(depth, burst_size, cycles, tail_size=None):
    if depth < 1 or burst_size < 1 or burst_size > depth or cycles < 1:
        raise ValueError("Depth, burst size, and cycles must be positive; burst size cannot exceed depth")
    if tail_size is None:
        tail_size = burst_size
    if tail_size < 1 or tail_size > burst_size:
        raise ValueError("Tail size must be between one and the burst size")

    total_requests = (cycles - 1) * burst_size + tail_size
    sequence = [(index + 1000, (index * 17) % 100003, (index * 13) % 997)
                for index in range(depth + total_requests)]
    initial = sequence[:depth]
    incoming = list(common.sliced_batches(sequence[depth:], burst_size))
    expected = list(common.sliced_batches(sequence[:total_requests], burst_size))
    return {
        "initial": initial,
        "incoming_batches": incoming,
        "expected_batches": expected,
        "final_queue": sequence[total_requests:],
        "total_requests": total_requests,
    }


def run_sample(case, fixture):
    depth, mode, burst_size, layout = case
    if mode not in MODES:
        raise ValueError("Unknown benchmark mode")
    rust = mode.startswith("rust_")
    batched = mode.endswith("_batch")
    queue = PyRequestQueue() if rust else deque()

    # Initial population and method lookup are outside the timers.
    if rust:
        queue.enqueue_batch(fixture["initial"])
        enqueue = queue.enqueue_batch if batched else queue.enqueue
        dequeue = queue.dequeue_batch if batched else queue.dequeue
    else:
        queue.extend(fixture["initial"])
        enqueue = queue.extend if batched else queue.append
        dequeue = queue.popleft
    if len(queue) != depth:
        raise AssertionError("Initial queue depth is incorrect")

    enqueue_ns = 0
    dequeue_ns = 0
    gc_was_enabled = gc.isenabled()
    gc.disable()
    try:
        for batch, expected in zip(fixture["incoming_batches"], fixture["expected_batches"]):
            count = len(batch)
            if rust and batched:
                start = perf_counter_ns()
                removed = dequeue(count)
                dequeue_ns += perf_counter_ns() - start
            else:
                # Deque has no native batch-pop method. Both single modes
                # and the deque batch baseline collect outputs in a Python loop.
                start = perf_counter_ns()
                removed = [dequeue() for _ in range(count)]
                dequeue_ns += perf_counter_ns() - start

            if batched:
                start = perf_counter_ns()
                enqueue(batch)
                enqueue_ns += perf_counter_ns() - start
            elif rust:
                start = perf_counter_ns()
                for id, arrival_ms, duration_ms in batch:
                    enqueue(id, arrival_ms, duration_ms)
                enqueue_ns += perf_counter_ns() - start
            else:
                start = perf_counter_ns()
                for request in batch:
                    enqueue(request)
                enqueue_ns += perf_counter_ns() - start

            # Check the entire result and maintained depth after timing.
            if removed != expected:
                raise AssertionError("Interleaved dequeue changed FIFO order or request fields")
            if len(queue) != depth:
                raise AssertionError("Interleaved operations changed the maintained queue depth")
            del removed

        # Verify requests left in the long-lived queue, outside both timers.
        if rust:
            remaining = queue.dequeue_batch(depth)
        else:
            remaining = [dequeue() for _ in range(depth)]
        if remaining != fixture["final_queue"] or len(queue) != 0:
            raise AssertionError("Final queue contents are incorrect")
    finally:
        if gc_was_enabled:
            gc.enable()
    return enqueue_ns, dequeue_ns


def sample_rows(case, fixture, times, stage, trial, order_index):
    depth, mode, burst_size, layout = case
    count = fixture["total_requests"]
    enqueue_calls = len(fixture["incoming_batches"]) if mode.endswith("_batch") else count
    dequeue_calls = len(fixture["incoming_batches"]) if mode == "rust_batch" else count
    call_counts = (enqueue_calls, dequeue_calls, enqueue_calls + dequeue_calls)
    rows = []
    for operation, elapsed, calls in zip(("enqueue", "dequeue", "paired"), (*times, sum(times)), call_counts):
        rows.append({
            "stage": stage, "trial": trial, "order_index": order_index,
            "queue_size": depth, "mode": mode, "batch_size": burst_size,
            "input_layout": layout, "operation": operation,
            "cycles": len(fixture["incoming_batches"]), "total_requests": count,
            "queue_api_calls": calls,
            "elapsed_ns": elapsed, "ns_per_request": elapsed / count,
        })
    return rows


def timer_diagnostic(repetitions=10000):
    elapsed = 0
    for _ in range(repetitions):
        start = perf_counter_ns()
        elapsed += perf_counter_ns() - start
    return elapsed / repetitions


def comparisons(summary):
    lookup = {}
    for row in summary:
        key = (row["queue_size"], row["mode"], row["batch_size"], row["operation"])
        lookup[key] = row["median_ns_per_request"]
    output = []
    for row in summary:
        if not row["mode"].startswith("rust_"):
            continue
        baseline = row["mode"].replace("rust_", "deque_", 1)
        key = (row["queue_size"], baseline, row["batch_size"], row["operation"])
        output.append({
            "queue_size": row["queue_size"], "mode": row["mode"],
            "batch_size": row["batch_size"], "operation": row["operation"],
            "rust_median_ns_per_request": row["median_ns_per_request"],
            "deque_median_ns_per_request": lookup[key],
            "deque_over_rust": lookup[key] / row["median_ns_per_request"],
        })
    return output


def write_markdown(path, summary):
    lines = [
        "# Interleaved queue measurements", "",
        "Median [Q1, Q3] ns/request; lower is faster.",
        "Queue size means maintained depth. Batch size means the remove/add burst size.",
        "Paired is the sum of timed enqueue and dequeue phases per remove/add pair; it is not full trace wall time.",
        "Each burst has separate clocks. Timer overhead is included and can be substantial for burst size one.",
        "Quartiles describe trial variability, not confidence intervals.", "",
        "| Depth | Mode | Burst | Enqueue | Dequeue | Paired |",
        "| ---: | --- | ---: | ---: | ---: | ---: |",
    ]
    groups = {}
    for row in summary:
        key = (row["queue_size"], row["mode"], row["batch_size"])
        groups.setdefault(key, {})[row["operation"]] = row
    for key, operations in sorted(groups.items()):
        values = []
        for operation in ("enqueue", "dequeue", "paired"):
            row = operations[operation]
            values.append(f"{row['median_ns_per_request']:.2f} "
                          f"[{row['q1_ns_per_request']:.2f}, {row['q3_ns_per_request']:.2f}]")
        lines.append(f"| {key[0]} | {key[1]} | {key[2]} | {values[0]} | {values[1]} | {values[2]} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--depths", type=int, nargs="+", default=[64, 1024, 10000])
    parser.add_argument("--burst-sizes", type=int, nargs="+", default=[1, 8, 32])
    parser.add_argument("--cycles", type=int, default=2000)
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--trials", type=int, default=9)
    parser.add_argument("--seed", type=int, default=263)
    parser.add_argument("--output", required=True)
    library = "ffi_probe.dll" if sys.platform == "win32" else "libffi_probe.so"
    if sys.platform == "darwin":
        library = "libffi_probe.dylib"
    parser.add_argument("--release-library", default=str(common.ROOT / "target/ffi-probe/release" / library))
    args = parser.parse_args(argv)
    if min(args.depths + args.burst_sizes) < 1 or args.cycles < 1:
        parser.error("Depths, bursts, and cycles must be positive")
    if args.warmups < 1 or args.trials < 3:
        parser.error("Use at least one warm-up and three measured trials")
    args.depths = sorted(set(args.depths))
    args.burst_sizes = sorted(set(args.burst_sizes))
    return args


def main():
    args = parse_args()
    extension = common.loaded_extension_path()
    release_library = Path(args.release_library).resolve()
    if not release_library.is_file() or common.file_hash(extension) != common.file_hash(release_library):
        raise SystemExit("Loaded extension does not match the release library. Rebuild/install with --release first.")
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=False)
    metadata = common.environment(args, extension, release_library, extra_sources=(
        "benchmarks/benchmark_interleaved_queue.py", "benchmarks/tests/test_interleaved_queue.py",
    ))
    metadata["workload"] = {
        "name": "interleaved_prepared",
        "queue_size_column": "Maintained depth after each remove/add cycle",
        "batch_size_column": "Number removed, then added, per cycle",
        "timed": "Per-burst enqueue/dequeue API calls, loops, conversion and output construction",
        "excluded": "Initial population, fixtures, checks, method lookup and output destruction",
        "paired_definition": "Sum of timed enqueue and dequeue phases per remove/add pair, not full wall time",
        "input_layout": "Incoming bursts and expected outputs prepared before measurement",
        "timer_warning": "Each burst is timed separately; timer overhead is included, with no subtraction",
        "scope": "Single-threaded warm maintained-depth toy requests; not a vLLM workload",
    }
    metadata["empty_timer_pair_mean_ns"] = timer_diagnostic()
    metadata_path = output / "environment.json"
    metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    cases = make_cases(args.depths, args.burst_sizes)
    fixtures = {}
    for depth, mode, burst_size, layout in cases:
        key = (depth, burst_size)
        if key not in fixtures:
            fixtures[key] = make_fixture(depth, burst_size, args.cycles)
    metadata["case_count"] = len(cases)
    metadata["total_requests_per_case"] = [
        {"depth": depth, "burst_size": burst, "requests": fixture["total_requests"]}
        for (depth, burst), fixture in sorted(fixtures.items())
    ]
    rows = []
    rng = random.Random(args.seed)
    for round_index in range(args.warmups + args.trials):
        stage = "warmup" if round_index < args.warmups else "measured"
        trial = round_index + 1 if stage == "warmup" else round_index - args.warmups + 1
        order = cases.copy()
        rng.shuffle(order)
        for order_index, case in enumerate(order):
            fixture = fixtures[(case[0], case[2])]
            times = run_sample(case, fixture)
            rows.extend(sample_rows(case, fixture, times, stage, trial, order_index))
        common.write_csv(output / "raw.csv", rows)
        print(f"{stage} {trial}: {len(cases)} maintained-depth cases checked and saved", flush=True)

    summary = common.summarize(rows)
    common.write_csv(output / "summary.csv", summary)
    common.write_csv(output / "comparisons.csv", comparisons(summary))
    write_markdown(output / "summary.md", summary)
    metadata["finished_utc"] = datetime.now(timezone.utc).isoformat()
    metadata["status"] = "complete"
    metadata["raw_rows"] = len(rows)
    metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(f"Saved {len(rows)} raw rows and {len(summary)} summaries to {output}")


if __name__ == "__main__":
    main()
