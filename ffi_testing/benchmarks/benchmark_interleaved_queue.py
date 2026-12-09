"""Compare interleaved queue calls at maintained queue depths, without vLLM."""

import argparse
from collections import deque
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from time import perf_counter_ns

from ffi_probe import PyRequestQueue

import utils
from utils import Case, CaseInputs, Inputs, Row, Times


MODES = ("deque_single", "rust_single", "deque_batch", "rust_batch")


def make_fixture(depth: int, burst_size: int, cycles: int, tail_size: int | None = None) -> CaseInputs:
    if depth < 1 or burst_size < 1 or burst_size > depth or cycles < 1:
        raise ValueError("Depth, burst size, and cycles must be positive; burst size cannot exceed depth")
    if tail_size is None:
        tail_size = burst_size
    if tail_size < 1 or tail_size > burst_size:
        raise ValueError("Tail size must be between one and the burst size")

    total_requests = (cycles - 1) * burst_size + tail_size
    sequence = utils.make_requests(depth + total_requests)
    initial = sequence[:depth]
    incoming = list(utils.sliced_batches(sequence[depth:], burst_size))
    expected = list(utils.sliced_batches(sequence[:total_requests], burst_size))
    return {
        "initial": initial,
        "incoming_batches": incoming,
        "expected_batches": expected,
        "final_queue": sequence[total_requests:],
        "total_requests": total_requests,
    }


def make_inputs(args: argparse.Namespace) -> Inputs:
    """{case: fixture}. Fixtures are made here, outside every timer; modes at the same depth and burst
    size share one."""
    inputs = {}
    for depth in args.depths:
        for burst_size in sorted({min(size, depth) for size in args.burst_sizes}):
            fixture = make_fixture(depth, burst_size, args.cycles)
            for mode in MODES:
                inputs[(depth, mode, burst_size, "interleaved_prepared")] = fixture
    return inputs


def run_case(case: Case, fixture: CaseInputs, cycles: int) -> Times:
    """{"enqueue", "dequeue", "paired"} ns for one pass over the fixture's bursts (the fixture sets the
    number of cycles), checking every result."""
    depth, mode, burst_size, layout = case
    if mode not in MODES:
        raise ValueError("Unknown benchmark mode")
    rust = mode.startswith("rust_")
    batched = mode.endswith("_batch")
    queue: Any = PyRequestQueue() if rust else deque()

    # Initial population and method lookup are outside the timers.
    if rust:
        queue.enqueue_batch(fixture["initial"])
        enqueue = queue.enqueue_batch if batched else queue.enqueue
        dequeue = queue.dequeue_batch if batched else queue.dequeue
    else:
        queue.extend(fixture["initial"])
        enqueue = queue.extend if batched else queue.append
        dequeue = queue.popleft
    utils.check(len(queue), depth, "Initial queue depth is incorrect")

    enqueue_ns = 0
    dequeue_ns = 0
    with utils.gc_off():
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
            utils.check(removed, expected, "Interleaved dequeue changed FIFO order or request fields")
            utils.check(len(queue), depth, "Interleaved operations changed the maintained queue depth")
            del removed

        # Verify requests left in the long-lived queue, outside both timers.
        if rust:
            remaining = queue.dequeue_batch(depth)
        else:
            remaining = [dequeue() for _ in range(depth)]
        utils.check(remaining, fixture["final_queue"], "Final queue contents are incorrect")
        utils.check(len(queue), 0, "Final queue contents are incorrect")
    return {"enqueue": enqueue_ns, "dequeue": dequeue_ns, "paired": enqueue_ns + dequeue_ns}


def total_requests(case: Case, fixture: CaseInputs, cycles: int) -> int:
    return fixture["total_requests"]


def api_calls(case: Case, fixture: CaseInputs, operation: str, cycles: int) -> Row:
    """raw.csv column: queue method calls in one sample."""
    depth, mode, burst_size, layout = case
    bursts, count = len(fixture["incoming_batches"]), fixture["total_requests"]
    enqueue_calls = bursts if mode.endswith("_batch") else count
    dequeue_calls = bursts if mode == "rust_batch" else count  # deque has no batch pop
    calls = {"enqueue": enqueue_calls, "dequeue": dequeue_calls, "paired": enqueue_calls + dequeue_calls}
    return {"queue_api_calls": calls[operation]}


def comparisons(summary: list[Row]) -> list[Row]:
    baselines = {"rust_single": ["deque_single"], "rust_batch": ["deque_batch"]}
    return utils.speedups(summary, baselines, match=("queue_size", "batch_size", "operation"))


def write_summary(path: Path, summary: list[Row]) -> None:
    utils.write_markdown(path, [
        *utils.summary_header(
            "Interleaved queue measurements",
            "Depth is the maintained queue depth. Burst is how many requests are removed, then added, per cycle.",
            "Paired is the sum of timed enqueue and dequeue phases per remove/add pair; it is not full trace wall time.",
            "Each burst has separate clocks. Timer overhead is included and can be substantial for burst size one."),
        "", *utils.results_table(summary, MODES, ["enqueue", "dequeue", "paired"], size="Depth", batch="Burst"),
    ])


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--depths", type=int, nargs="+", default=[64, 1024, 10000])
    parser.add_argument("--burst-sizes", type=int, nargs="+", default=[1, 8, 32])
    parser.add_argument("--cycles", type=int, default=2000, help="Remove/add bursts per sample")
    args = utils.parse_args(parser, argv)
    if args.cycles < 1:
        parser.error("--cycles must be positive")
    return args


def main() -> None:
    args = parse_args()
    output, metadata = utils.start_run(
        args,
        extra_sources=["benchmarks/benchmark_interleaved_queue.py", "benchmarks/tests/test_interleaved_queue.py"],
        workload={
            "name": "interleaved_prepared",
            "queue_size_column": "Maintained depth after each remove/add cycle",
            "batch_size_column": "Number removed, then added, per cycle",
            "timed": "Per-burst enqueue/dequeue API calls, loops, conversion and output construction",
            "excluded": "Initial population, fixtures, checks, method lookup and output destruction",
            "paired_definition": "Sum of timed enqueue and dequeue phases per remove/add pair, not full wall time",
            "input_layout": "Incoming bursts and expected outputs prepared before measurement",
            "timer_warning": "Each burst is timed separately; timer overhead is included, with no subtraction",
            "scope": "Single-threaded warm maintained-depth toy requests; not a vLLM workload",
        },
    )
    inputs = make_inputs(args)
    cycles = {case: len(fixture["incoming_batches"]) for case, fixture in inputs.items()}  # fixed, not calibrated
    rows = utils.run_rounds(output, run_case, inputs, cycles, args, requests=total_requests, extra_columns=api_calls)
    summary = utils.save_summary(output, rows)
    utils.write_csv(output / "comparisons.csv", comparisons(summary))
    write_summary(output / "summary.md", summary)
    utils.finish_run(output, metadata, rows)


if __name__ == "__main__":
    main()
