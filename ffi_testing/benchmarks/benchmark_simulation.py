"""Compare equivalent FIFO simulations in Python, through queue calls, and in Rust."""

import argparse
from collections import deque
from collections.abc import Sequence
from pathlib import Path

from ffi_probe import PyRequestQueue, simulate_fifo

import utils
from utils import Case, CaseInputs, Inputs, Record, Request, Row, Simulate, Times


U64_MAX = 2**64 - 1


def simulate_python(requests: list[Request]) -> list[Record]:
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


def simulate_hybrid(requests: list[Request]) -> list[Record]:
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


MODES: dict[str, Simulate] = {  # each takes one case's inputs `d` (see utils.py)
    "python_reference": lambda d: simulate_python(d["requests"]),
    "rust_queue_python_simulation": lambda d: simulate_hybrid(d["requests"]),
    "rust_bulk_simulation": lambda d: simulate_fifo(d["requests"]),
}


def make_inputs(args: argparse.Namespace) -> Inputs:
    """{case: d}. Requests and the expected records are made here, outside every timer."""
    inputs = {}
    for count in args.sizes:
        requests = utils.make_requests(count)
        d = {"requests": requests, "expected": simulate_python(requests)}
        for mode in MODES:
            batch_size = count if mode == "rust_bulk_simulation" else 1
            inputs[(count, mode, batch_size, "complete_pipeline")] = d
    return inputs


def run_case(case: Case, d: CaseInputs, cycles: int) -> Times:
    mode = case[1]
    return utils.run_simulation(MODES[mode], d, cycles, mode)


def rust_calls(case: Case, d: CaseInputs, operation: str, cycles: int) -> Row:
    """raw.csv column: explicit Python-to-Rust calls in one sample."""
    count, mode, batch_size, layout = case
    calls = {"python_reference": 0, "rust_queue_python_simulation": 2 * count + 1, "rust_bulk_simulation": 1}
    return {"python_to_rust_calls": cycles * calls[mode]}


def comparisons(summary: list[Row]) -> list[Row]:
    baselines = {"rust_queue_python_simulation": ["python_reference"],
                 "rust_bulk_simulation": ["python_reference", "rust_queue_python_simulation"]}
    return utils.speedups(summary, baselines, match=("queue_size", "operation"))


def write_summary(path: Path, summary: list[Row]) -> None:
    utils.write_markdown(path, [
        *utils.summary_header("FIFO simulation measurements",
                              "Times are for the complete call: input loading, simulation, and complete Python output records."),
        "", *utils.results_table(summary, MODES, ["simulate"], baseline="python_reference"),
    ])


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    utils.add_size_args(parser)
    return utils.parse_args(parser, argv)


def main() -> None:
    args = parse_args()
    output, metadata = utils.start_run(
        args,
        extra_sources=["benchmarks/benchmark_simulation.py", "benchmarks/tests/test_simulation_benchmark.py",
                       "ffi_probe/tests/test_simulation.py"],
        workload="Full FIFO simulation: common Python inputs to complete Python records",
        timing_scope={
            "included": ["queue construction/loading", "simulation", "output allocation/conversion", "function call"],
            "excluded": ["fixture generation", "record validation", "final output teardown"],
            "note": "All modes check finish overflow. Rust bulk also checks while loading before running the unchanged simulator. Numeric inputs are valid u64 fixtures.",
        },
    )
    inputs = make_inputs(args)
    cycles = utils.calibrate(run_case, inputs, args.min_sample_ms)
    rows = utils.run_rounds(output, run_case, inputs, cycles, args, extra_columns=rust_calls)
    summary = utils.save_summary(output, rows)
    utils.write_csv(output / "comparisons.csv", comparisons(summary))
    write_summary(output / "summary.md", summary)
    utils.finish_run(output, metadata, rows)


if __name__ == "__main__":
    main()
