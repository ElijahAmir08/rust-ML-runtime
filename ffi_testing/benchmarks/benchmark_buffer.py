"""How long does each method take to push a list of requests onto a queue and pop them all off again?

Compares the buffer strategy with the existing ones:
  - deque:       Python's collections.deque
  - rust:        the Rust queue through PyO3, converting every field of every (a, b, c) tuple (Elijah's)
  - rust_buffer: the Rust queue reading and writing numpy uint64 arrays directly (enqueue_buffer / dequeue_into)
  - rust_unsafe_buffer: cheaper buffer calls that skip the dtype check and PyO3's heap allocation; one request per
                        call passes the whole array and a row number instead of a one-row view
Each runs one call per request (*_single) or one call per batch (*_batch). Measured like the other benchmarks
(calibrated cycles, warm-ups, shuffled trials, cyclic GC off, median [Q1, Q3] ns per request).

Run from the project root with the ffi_probe venv (needs numpy):
  ffi_probe/.venv/bin/python -B benchmarks/benchmark_buffer.py --output benchmarks/results/<new folder>
"""
import argparse
from collections.abc import Sequence
from pathlib import Path

import numpy as np

import utils
from utils import CaseInputs, Inputs, Row


# The modes are in utils.QUEUE_MODES. Each case's inputs `d` (made by make_inputs, outside the timing):
#   d["requests"]       list of 3-number tuples
#   d["array"]          the same requests as an N x 3 uint64 array
#   d["out"]            an empty N x 3 uint64 array that the buffer modes pop into
#   d["batches"]        d["requests"] cut into batches of d["batch_size"] (list slices)
#   d["array_batches"]  d["array"] cut into batches (array views)
#   d["out_batches"]    d["out"] cut into batches (array views)
#   d["expected"]       what popping should give back (the requests in order), and d["expected_array"] as an array
SINGLE_MODES = ("deque_single", "rust_single", "rust_buffer_single", "rust_unsafe_buffer_single")
BATCH_MODES = ("deque_batch", "rust_batch", "rust_buffer_batch", "rust_unsafe_buffer_batch")


def make_case_inputs(count: int, batch_size: int) -> CaseInputs:
    """The inputs `d` described at the top."""
    requests = utils.make_requests(count)
    array = np.array(requests, dtype=np.uint64)
    out = np.zeros((count, 3), dtype=np.uint64)
    starts = range(0, count, batch_size)
    return {
        "requests": requests,
        "array": array,
        "out": out,
        "batch_size": batch_size,
        "batches": [requests[i:i + batch_size] for i in starts],
        "array_batches": [array[i:i + batch_size] for i in starts],
        "out_batches": [out[i:i + batch_size] for i in starts],
        "expected": requests,      # a queue gives back what went in, in the same order
        "expected_array": array,
    }


def make_inputs(args: argparse.Namespace) -> Inputs:
    """{case: d}. Cases with the same queue size and batch size share one `d`."""
    inputs = {}
    for count in args.sizes:
        for batch_size in utils.batch_sizes_for(count, args.batch_sizes):
            d = make_case_inputs(count, batch_size)
            for mode in BATCH_MODES:
                inputs[(count, mode, batch_size, "prepared")] = d
        for mode in SINGLE_MODES:
            inputs[(count, mode, 1, "prepared")] = d  # single modes don't use the batches
    return inputs


def comparisons(summary: list[Row]) -> list[Row]:
    baselines = {"rust_batch": ["deque_batch"], "rust_buffer_batch": ["deque_batch", "rust_batch"],
                 "rust_single": ["deque_single"], "rust_buffer_single": ["deque_single", "rust_single"]}
    for calls in ("single", "batch"):
        baselines[f"rust_unsafe_buffer_{calls}"] = [f"deque_{calls}", f"rust_{calls}", f"rust_buffer_{calls}"]
    return utils.speedups(summary, baselines, match=("queue_size", "batch_size", "operation"))


def write_summary(path: Path, summary: list[Row]) -> None:
    utils.write_markdown(path, [
        *utils.summary_header(
            "Push/pop: buffer vs tuple vs deque",
            "`*_batch`: one call per batch. `*_single`: one call per request. Buffer modes pop into a",
            "preallocated array; the others return Python lists of tuples. `unsafe_buffer` skips the dtype check",
            "and PyO3's heap allocation, and its one-request calls pass a row number instead of a one-row view."),
        "", *utils.results_table(summary, utils.QUEUE_MODES, ["enqueue", "dequeue"]),
    ])


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    utils.add_size_args(parser, batch_sizes=[1, 8, 64, 256])
    return utils.parse_args(parser, argv)


def main() -> None:
    args = parse_args()
    output, metadata = utils.start_run(
        args,
        extra_sources=["benchmarks/benchmark_buffer.py", "ffi_probe/tests/test_buffer.py"],
        numpy=np.__version__,
    )
    inputs = make_inputs(args)
    cycles = utils.calibrate(utils.run_queue_case, inputs, args.min_sample_ms)
    rows = utils.run_rounds(output, utils.run_queue_case, inputs, cycles, args)
    summary = utils.save_summary(output, rows)
    utils.write_csv(output / "comparisons.csv", comparisons(summary))
    write_summary(output / "summary.md", summary)
    utils.finish_run(output, metadata, rows)


if __name__ == "__main__":
    main()
