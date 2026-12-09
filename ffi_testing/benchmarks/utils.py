"""Code shared by every benchmark script.

Every benchmark follows the same shape:
  - a case is a (queue_size, mode, batch_size, input_layout) tuple
  - make_inputs(args) returns {case: d}, where `d` holds that case's inputs, prepared before any timing
  - run_case(case, d, cycles) runs one sample and returns {operation: elapsed_ns}
    (usually by calling run_simulation or run_fill_drain below)
  - main() calls start_run, calibrate, run_rounds, save_summary and finish_run

Mode functions all take `d`: a simulation is simulate(d) -> result, and a queue mode is a pair
enqueue(queue, d) and dequeue(queue, d) -> removed requests. Keys of `d` used here:
  d["requests"]        the (id, arrival_ms, duration_ms) tuples
  d["expected"]        the correct result as a list; d["expected_array"] when a mode returns a numpy array
  d["out"]             (optional) an output array, zeroed before every timed call
  d["fresh_batches"]   (optional) makes d["batches"] anew before every cycle, outside the timers
"""

from __future__ import annotations

import argparse
import csv
import gc
import hashlib
import importlib.machinery
import importlib.metadata
import json
import math
import os
import platform
import random
import statistics
import subprocess
import sys
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from time import get_clock_info, perf_counter_ns
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ffi_probe import PyRequestQueue


ROOT = Path(__file__).resolve().parents[1]

# Types shared by every benchmark
Request = tuple[int, int, int]                # (id, arrival_ms, duration_ms)
Record = tuple[int, int, int, int]            # (id, start_ms, finish_ms, wait_ms)
Case = tuple[int, str, int, str]              # (queue_size, mode, batch_size, input_layout)
CaseInputs = dict[str, Any]                   # `d`: one case's inputs
Inputs = dict[Case, CaseInputs]               # {case: d}
Times = dict[str, int]                        # {operation: elapsed ns}
Row = dict[str, Any]                          # one CSV row
RunCase = Callable[[Case, CaseInputs, int], Times]
Simulate = Callable[[CaseInputs], Any]        # returns a list of records or a numpy array
QueueMode = tuple[Callable[[], Any], Callable[[Any, CaseInputs], None], Callable[[Any, CaseInputs], Any]]


# ---- inputs ----

def make_requests(count: int) -> list[Request]:
    """The (id, arrival_ms, duration_ms) fixture every benchmark uses."""
    return [(index + 1000, (index * 17) % 100003, (index * 13) % 997) for index in range(count)]


def sliced_batches(requests: list[Request], batch_size: int) -> Iterator[list[Request]]:
    # Generator bodies run during iteration, so slices made this way inside a timer are timed.
    for start in range(0, len(requests), batch_size):
        yield requests[start:start + batch_size]


def make_rust_queue() -> PyRequestQueue:
    # The study runner imports these helpers before rebuilding the extension.
    # Loading the native module here avoids locking its .pyd during that build.
    from ffi_probe import PyRequestQueue

    return PyRequestQueue()


# ---- timing and checking ----

@contextmanager
def gc_off() -> Iterator[None]:
    """Turn off Python's cyclic garbage collector, so it can't pause in the middle of a measurement."""
    was_enabled = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if was_enabled:
            gc.enable()


def batch_sizes_for(count: int, batch_sizes: Iterable[int]) -> list[int]:
    """The batch sizes to test at one queue size: each requested size (capped at count), plus count itself."""
    return sorted({min(size, count) for size in batch_sizes} | {count})


def check(actual: Any, expected: Any, message: str) -> None:
    """Raise AssertionError(message) unless actual equals expected (Python values or numpy arrays)."""
    if hasattr(actual, "shape"):
        import numpy  # only the buffer benchmark returns arrays, so only it needs numpy
        equal = numpy.array_equal(actual, expected)
    else:
        equal = actual == expected
    if not equal:
        raise AssertionError(message)


def check_result(result: Any, d: CaseInputs, name: str) -> None:
    expected = d["expected_array"] if hasattr(result, "shape") else d["expected"]
    check(result, expected, f"{name} gave a wrong result")


def run_simulation(simulate: Simulate, d: CaseInputs, cycles: int, name: str) -> Times:
    """{"simulate": ns} for `cycles` calls of simulate(d), checking every result."""
    total_ns = 0
    with gc_off():
        for _ in range(cycles):
            if "out" in d:
                d["out"].fill(0)  # so a stale correct result from the last cycle can't hide a bug
            start = perf_counter_ns()
            result = simulate(d)
            total_ns += perf_counter_ns() - start
            check_result(result, d, name)
            del result  # destroy the output outside the timer
    return {"simulate": total_ns}


def run_fill_drain(make_queue: Callable[[], Any], enqueue: Callable[[Any, CaseInputs], None],
                   dequeue: Callable[[Any, CaseInputs], Any], d: CaseInputs, cycles: int, name: str) -> Times:
    """{"enqueue": ns, "dequeue": ns} for `cycles` rounds of filling an empty queue with every request and
    draining it again, checking every result."""
    enqueue_ns = dequeue_ns = 0
    with gc_off():
        for _ in range(cycles):
            queue = make_queue()
            if "fresh_batches" in d:
                d["batches"] = d["fresh_batches"]()
            start = perf_counter_ns()
            enqueue(queue, d)
            enqueue_ns += perf_counter_ns() - start
            check(len(queue), len(d["requests"]), f"{name} lost requests while enqueueing")

            if "out" in d:
                d["out"].fill(0)
            start = perf_counter_ns()
            removed = dequeue(queue, d)
            dequeue_ns += perf_counter_ns() - start
            check_result(removed, d, name)
            check(len(queue), 0, f"{name} left requests in the queue")
            del removed, queue  # destroy the outputs outside both timers
    return {"enqueue": enqueue_ns, "dequeue": dequeue_ns}


# ---- queue modes (used by benchmark_local_queue.py and benchmark_buffer.py) ----

# Every mode function takes one case's inputs `d` (see utils.py): d["requests"], plus d["batches"] and
# d["batch_size"] for the batch modes. Each is called once per timed phase, not once per request.

def enqueue_deque(queue: deque, d: CaseInputs) -> None:
    append = queue.append
    for request in d["requests"]:
        append(request)


def enqueue_deque_copy(queue: deque, d: CaseInputs) -> None:
    append = queue.append
    for id, arrival_ms, duration_ms in d["requests"]:
        append((id, arrival_ms, duration_ms))


def enqueue_rust(queue: PyRequestQueue, d: CaseInputs) -> None:
    enqueue = queue.enqueue
    for id, arrival_ms, duration_ms in d["requests"]:
        enqueue(id, arrival_ms, duration_ms)


def enqueue_deque_batch(queue: deque, d: CaseInputs) -> None:
    extend = queue.extend
    for batch in d["batches"]:
        extend(batch)


def enqueue_deque_batch_copy(queue: deque, d: CaseInputs) -> None:
    extend = queue.extend
    for batch in d["batches"]:
        extend([(id, arrival_ms, duration_ms) for id, arrival_ms, duration_ms in batch])


def enqueue_rust_batch(queue: PyRequestQueue, d: CaseInputs) -> None:
    enqueue = queue.enqueue_batch
    for batch in d["batches"]:
        enqueue(batch)


def dequeue_deque(queue: deque, d: CaseInputs) -> list[Request]:
    pop = queue.popleft
    return [pop() for _ in range(len(d["requests"]))]


def dequeue_deque_copy(queue: deque, d: CaseInputs) -> list[Request]:
    pop = queue.popleft
    removed = []
    for _ in range(len(d["requests"])):
        id, arrival_ms, duration_ms = pop()
        removed.append((id, arrival_ms, duration_ms))
    return removed


def dequeue_rust(queue: PyRequestQueue, d: CaseInputs) -> list[Request]:
    pop = queue.dequeue
    return [pop() for _ in range(len(d["requests"]))]


def dequeue_deque_batch(queue: deque, d: CaseInputs) -> list[Request]:
    pop = queue.popleft
    count, batch_size = len(d["requests"]), d["batch_size"]
    removed = []
    for start in range(0, count, batch_size):
        batch = [pop() for _ in range(min(batch_size, count - start))]
        removed.extend(batch)
    return removed


def dequeue_deque_batch_copy(queue: deque, d: CaseInputs) -> list[Request]:
    pop = queue.popleft
    count, batch_size = len(d["requests"]), d["batch_size"]
    removed = []
    for start in range(0, count, batch_size):
        batch = []
        for _ in range(min(batch_size, count - start)):
            id, arrival_ms, duration_ms = pop()
            batch.append((id, arrival_ms, duration_ms))
        removed.extend(batch)
    return removed


def dequeue_rust_batch(queue: PyRequestQueue, d: CaseInputs) -> list[Request]:
    pop = queue.dequeue_batch
    count, batch_size = len(d["requests"]), d["batch_size"]
    removed = []
    for start in range(0, count, batch_size):
        removed.extend(pop(min(batch_size, count - start)))
    return removed


# Buffer modes: d["array"] is the requests as an N x 3 uint64 array and d["out"] an empty one to pop into;
# d["array_batches"] / d["out_batches"] are those arrays cut into batches (views). The buffer modes differ only
# in which Rust methods they call and what each call passes, so they are made by these three builders.
# Like the other modes, each looks the method up once (push = queue.<method>), not once per call.

def view_per_call(push_name: str, pop_name: str) -> QueueMode:
    """One call per request, passing a one-row view of the array. Looping over an array makes a new view
    per request; that is part of what this way of calling costs, so it happens inside the timing."""
    def enqueue(queue: PyRequestQueue, d: CaseInputs) -> None:
        push = getattr(queue, push_name)
        for row in d["array"]:
            push(row)

    def dequeue(queue: PyRequestQueue, d: CaseInputs) -> Any:
        pop = getattr(queue, pop_name)
        for row in d["out"]:
            pop(row)
        return d["out"]
    return (make_rust_queue, enqueue, dequeue)


def index_per_call(push_name: str, pop_name: str) -> QueueMode:
    """One call per request, passing the whole array and the row number (no views)."""
    def enqueue(queue: PyRequestQueue, d: CaseInputs) -> None:
        push, array = getattr(queue, push_name), d["array"]
        for index in range(len(array)):
            push(array, index)

    def dequeue(queue: PyRequestQueue, d: CaseInputs) -> Any:
        pop, out = getattr(queue, pop_name), d["out"]
        for index in range(len(out)):
            pop(out, index)
        return out
    return (make_rust_queue, enqueue, dequeue)


def batch_per_call(push_name: str, pop_name: str) -> QueueMode:
    """One call per batch, passing views made in advance."""
    def enqueue(queue: PyRequestQueue, d: CaseInputs) -> None:
        push = getattr(queue, push_name)
        for batch in d["array_batches"]:
            push(batch)

    def dequeue(queue: PyRequestQueue, d: CaseInputs) -> Any:
        pop = getattr(queue, pop_name)
        for out in d["out_batches"]:
            pop(out)
        return d["out"]
    return (make_rust_queue, enqueue, dequeue)


QUEUE_MODES: dict[str, QueueMode] = {  # mode: (make an empty queue, enqueue, dequeue)
    "deque_single": (deque, enqueue_deque, dequeue_deque),
    "deque_copy_single": (deque, enqueue_deque_copy, dequeue_deque_copy),
    "rust_single": (make_rust_queue, enqueue_rust, dequeue_rust),
    "rust_buffer_single": view_per_call("enqueue_buffer", "dequeue_into"),
    "rust_unsafe_buffer_single": index_per_call("enqueue_row_unsafe", "dequeue_row_unsafe"),
    "deque_batch": (deque, enqueue_deque_batch, dequeue_deque_batch),
    "deque_copy_batch": (deque, enqueue_deque_batch_copy, dequeue_deque_batch_copy),
    "rust_batch": (make_rust_queue, enqueue_rust_batch, dequeue_rust_batch),
    "rust_buffer_batch": batch_per_call("enqueue_buffer", "dequeue_into"),
    "rust_unsafe_buffer_batch": batch_per_call("enqueue_buffer_unsafe", "dequeue_into_unsafe"),
}


def run_queue_case(case: Case, d: CaseInputs, cycles: int) -> Times:
    """run_case for every queue benchmark: fill/drain with the case's mode from QUEUE_MODES."""
    mode = case[1]
    return run_fill_drain(*QUEUE_MODES[mode], d, cycles, mode)


def timer_overhead_ns(repetitions: int = 10000) -> float:
    """Mean cost of one empty perf_counter_ns() pair, for reference (never subtracted)."""
    elapsed = 0
    for _ in range(repetitions):
        start = perf_counter_ns()
        elapsed += perf_counter_ns() - start
    return elapsed / repetitions


def calibrate(run_case: RunCase, inputs: Inputs, min_sample_ms: float) -> dict[Case, int]:
    """{case: cycles}: repeat each case enough times that one sample takes at least min_sample_ms
    (1 to 10,000 cycles). Cases with several operations are calibrated on the fastest one."""
    cycles = {}
    for case, case_inputs in inputs.items():
        one_run_ns = min(run_case(case, case_inputs, 1).values())
        cycles[case] = min(10000, max(1, math.ceil(min_sample_ms * 1e6 / max(one_run_ns, 1))))
    return cycles


def rounds(cases: Iterable[Case], warmups: int, trials: int, seed: int) -> Iterator[tuple[str, int, list[Case]]]:
    """Yield (stage, trial, shuffled cases) for each warm-up round, then each measured round."""
    rng = random.Random(seed)
    for round_index in range(warmups + trials):
        order = list(cases)
        rng.shuffle(order)  # a different order every round, so slow drift hits every case equally
        if round_index < warmups:
            yield "warmup", round_index + 1, order
        else:
            yield "measured", round_index - warmups + 1, order


def run_rounds(output: Path, run_case: RunCase, inputs: Inputs, cycles: dict[Case, int], args: argparse.Namespace,
               requests: Callable[[Case, CaseInputs, int], int] | None = None,
               extra_columns: Callable[[Case, CaseInputs, str, int], Row] | None = None) -> list[Row]:
    """Run every case in shuffled warm-up and measured rounds, saving raw.csv after each round.

    requests(case, case_inputs, cycles):                 requests in one sample (default: queue_size * cycles)
    extra_columns(case, case_inputs, operation, cycles): extra raw.csv columns for one row (optional)
    """
    rows = []
    for stage, trial, order in rounds(inputs, args.warmups, args.trials, args.seed):
        for order_index, case in enumerate(order):
            queue_size, mode, batch_size, input_layout = case
            case_inputs, case_cycles = inputs[case], cycles[case]
            total_requests = requests(case, case_inputs, case_cycles) if requests else queue_size * case_cycles
            for operation, elapsed_ns in run_case(case, case_inputs, case_cycles).items():
                row = {"stage": stage, "trial": trial, "order_index": order_index,
                       "queue_size": queue_size, "mode": mode, "batch_size": batch_size,
                       "input_layout": input_layout, "operation": operation,
                       "cycles": case_cycles, "total_requests": total_requests}
                if extra_columns:
                    row.update(extra_columns(case, case_inputs, operation, case_cycles))
                row.update(elapsed_ns=elapsed_ns, ns_per_request=elapsed_ns / total_requests)
                rows.append(row)
        write_csv(output / "raw.csv", rows)
        print(f"{stage} {trial}: {len(order)} cases checked and saved", flush=True)
    return rows


# ---- command line ----

def release_library_path() -> Path:
    """Where `maturin develop --release` puts the extension when CARGO_TARGET_DIR is ROOT/target/ffi-probe."""
    name = {"win32": "ffi_probe.dll", "darwin": "libffi_probe.dylib"}.get(sys.platform, "libffi_probe.so")
    return ROOT / "target/ffi-probe/release" / name


def add_size_args(parser: argparse.ArgumentParser, batch_sizes: list[int] | None = None) -> None:
    """--sizes and --min-sample-ms, plus --batch-sizes (with these defaults) for benchmarks with batches."""
    parser.add_argument("--sizes", type=int, nargs="+", default=[100, 1000, 10000, 100000])
    if batch_sizes:
        parser.add_argument("--batch-sizes", type=int, nargs="+", default=batch_sizes)
    parser.add_argument("--min-sample-ms", type=float, default=5.0,
                        help="Target time per sample (for the faster phase when there are two)")


def parse_args(parser: argparse.ArgumentParser, argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Add the options every benchmark has, parse, and check them. Lists of sizes must be positive and
    are sorted with duplicates removed; --min-sample-ms (if the benchmark has it) must be positive."""
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--trials", type=int, default=9)
    parser.add_argument("--seed", type=int, default=263)
    parser.add_argument("--output", required=True, help="A new directory; existing results are never overwritten")
    parser.add_argument("--release-library", default=str(release_library_path()))
    args = parser.parse_args(argv)
    if args.warmups < 1 or args.trials < 3:
        parser.error("Use at least one warm-up and three measured trials")
    for name, value in vars(args).items():
        if isinstance(value, list):
            if min(value) < 1:
                parser.error(f"--{name.replace('_', '-')} must be positive")
            setattr(args, name, sorted(set(value)))
    min_sample_ms = getattr(args, "min_sample_ms", 1)
    if not math.isfinite(min_sample_ms) or min_sample_ms <= 0:
        parser.error("--min-sample-ms must be finite and positive")
    return args


# ---- run setup and environment ----

def file_hash(path: Path | str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def loaded_extension_path() -> Path:
    # Benchmark children need the binary identity before constructing a queue.
    importlib.import_module("ffi_probe")
    for name, module in list(sys.modules.items()):
        if name == "ffi_probe" or name.startswith("ffi_probe."):
            path = getattr(module, "__file__", "")
            if path and any(path.endswith(suffix) for suffix in importlib.machinery.EXTENSION_SUFFIXES):
                return Path(path).resolve()
    raise RuntimeError("Cannot find the loaded ffi_probe native extension")


def command_output(command: list[str]) -> str | None:
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=15)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def environment(args: argparse.Namespace, extension: Path, release_library: Path,
                extra_sources: Iterable[str] = ()) -> dict[str, Any]:
    source_paths = [
        "rust_scheduler/src/lib.rs", "rust_scheduler/Cargo.toml",
        "ffi_probe/src/lib.rs", "ffi_probe/Cargo.toml", "ffi_probe/Cargo.lock",
        "ffi_probe/pyproject.toml", "ffi_probe/tests/test_queue.py",
        "benchmarks/utils.py", "benchmarks/tests/test_utils.py",
    ]
    source_paths.extend(extra_sources)
    clock = get_clock_info("perf_counter")
    try:
        maturin_version = importlib.metadata.version("maturin")
    except importlib.metadata.PackageNotFoundError:
        maturin_version = None
    cpu_model = None
    if sys.platform == "win32":
        cpu_model = command_output([
            "powershell.exe", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"
        ])
    return {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "command": [sys.executable, *sys.argv],
        "parameters": vars(args),
        "python": sys.version,
        "python_executable": sys.executable,
        "python_implementation": platform.python_implementation(),
        "gil_enabled": sys._is_gil_enabled() if hasattr(sys, "_is_gil_enabled") else None,
        "os": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_model": cpu_model,
        "logical_cpus": os.cpu_count(),
        "rustc": command_output(["rustc", "-Vv"]),
        "cargo": command_output(["cargo", "--version"]),
        "maturin": maturin_version,
        "git_head": None,
        "git_status": None,
        "clock": {"implementation": clock.implementation, "resolution_seconds": clock.resolution,
                  "monotonic": clock.monotonic, "adjustable": clock.adjustable},
        "empty_timer_pair_mean_ns": timer_overhead_ns(),
        "gc_policy": "Cyclic GC disabled during samples; reference counting remains active",
        "build_profile": "release (loaded extension hash matches supplied release artifact)",
        "extension_path": str(extension),
        "release_library": str(release_library),
        "extension_sha256": file_hash(extension),
        "release_library_sha256": file_hash(release_library),
        "build_environment": {name: os.environ.get(name) for name in (
            "RUSTFLAGS", "CARGO_ENCODED_RUSTFLAGS", "CARGO_PROFILE_RELEASE_OPT_LEVEL",
            "CARGO_PROFILE_RELEASE_DEBUG", "PYO3_PYTHON", "PYTHONHASHSEED")},
        "source_sha256": {path: file_hash(ROOT / path) for path in source_paths},
    }


def start_run(args: argparse.Namespace, extra_sources: Iterable[str] = (), **details: Any) -> tuple[Path, dict[str, Any]]:
    """Check that the loaded extension is the release build, make the new output directory, and save
    environment.json (plus any `details` about the workload). Returns (output directory, metadata)."""
    extension = loaded_extension_path()
    release_library = Path(args.release_library).resolve()
    if not release_library.is_file() or file_hash(extension) != file_hash(release_library):
        raise SystemExit("Loaded extension does not match the release library. Rebuild/install with --release first.")
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=False)
    metadata = environment(args, extension, release_library, extra_sources)
    metadata.update(details)
    write_json(output / "environment.json", metadata)
    return output, metadata


def finish_run(output: Path, metadata: dict[str, Any], rows: list[Row]) -> None:
    """Mark environment.json complete."""
    cases = {(row["queue_size"], row["mode"], row["batch_size"], row["input_layout"]) for row in rows}
    metadata.update(finished_utc=datetime.now(timezone.utc).isoformat(), case_count=len(cases),
                    raw_rows=len(rows), status="complete")
    write_json(output / "environment.json", metadata)
    print(f"Saved {len(rows)} raw rows from {len(cases)} cases to {output}")


# ---- results ----

def summarize(rows: list[Row]) -> list[Row]:
    """Median, quartiles and spread of ns_per_request for every case and operation, measured rounds only.
    Rows without batch_size/input_layout (the native Rust results) leave those columns empty."""
    grouped: dict[tuple[Any, ...], list[float]] = {}
    for row in rows:
        if row["stage"] != "measured":
            continue
        key = (row["queue_size"], row["mode"], row.get("batch_size", ""), row.get("input_layout", ""),
               row["operation"])
        grouped.setdefault(key, []).append(row["ns_per_request"])
    summary = []
    for key, values in sorted(grouped.items()):
        quartiles = statistics.quantiles(values, n=4, method="inclusive")
        mean = statistics.mean(values)
        stdev = statistics.stdev(values)
        summary.append({
            "queue_size": key[0], "mode": key[1], "batch_size": key[2],
            "input_layout": key[3], "operation": key[4], "trials": len(values),
            "median_ns_per_request": statistics.median(values),
            "q1_ns_per_request": quartiles[0], "q3_ns_per_request": quartiles[2],
            "iqr_ns_per_request": quartiles[2] - quartiles[0],
            "min_ns_per_request": min(values), "max_ns_per_request": max(values),
            "mean_ns_per_request": mean, "stdev_ns_per_request": stdev,
            "cv_percent": 100 * stdev / mean if mean else 0,
        })
    return summary


def save_summary(output: Path, rows: list[Row]) -> list[Row]:
    """Summarize the rows, save summary.csv, and return the summary."""
    summary = summarize(rows)
    write_csv(output / "summary.csv", summary)
    return summary


def by_case(summary: list[Row]) -> dict[Case, dict[str, Row]]:
    """{(queue_size, mode, batch_size, input_layout): {operation: summary row}}, sorted by case."""
    cases: dict[Case, dict[str, Row]] = {}
    for row in sorted(summary, key=lambda row: (row["queue_size"], row["mode"], row["batch_size"], row["input_layout"])):
        case = (row["queue_size"], row["mode"], row["batch_size"], row["input_layout"])
        cases.setdefault(case, {})[row["operation"]] = row
    return cases


def median_lookup(summary: list[Row], *fields: str) -> dict[tuple[Any, ...], float]:
    """{tuple of the given fields: median ns/request} for finding rows in a summary."""
    return {tuple(row[field] for field in fields): row["median_ns_per_request"] for row in summary}


def speedups(summary: list[Row], baselines: dict[str, list[str]], match: Sequence[str]) -> list[Row]:
    """comparisons.csv rows: for each mode listed in `baselines` ({mode: [baseline modes]}), baseline time /
    mode time. A row is compared with the baseline row that has the same `match` fields."""
    median = {tuple(row[field] for field in match) + (row["mode"],): row["median_ns_per_request"] for row in summary}
    output = []
    for row in summary:
        for baseline in baselines.get(row["mode"], ()):
            baseline_ns = median.get(tuple(row[field] for field in match) + (baseline,))
            if baseline_ns is not None:
                output.append({
                    "queue_size": row["queue_size"], "mode": row["mode"], "batch_size": row["batch_size"],
                    "input_layout": row["input_layout"], "operation": row["operation"], "baseline": baseline,
                    "baseline_ns_per_request": baseline_ns, "ns_per_request": row["median_ns_per_request"],
                    "baseline_over_mode": baseline_ns / row["median_ns_per_request"],
                })
    return output


def summary_header(title: str, *notes: str) -> list[str]:
    """The first lines of every summary.md."""
    return [f"# {title}", "",
            "Median [Q1, Q3] ns per request; lower is faster. Quartiles describe trials, not confidence intervals.",
            *notes]


def results_table(summary: list[Row], modes: Iterable[str], operations: Sequence[str], baseline: str | None = None,
                  size: str = "Requests", batch: str = "Batch") -> list[str]:
    """Markdown table with one row per case and one time column per operation, sorted by size, batch size,
    input layout, then the order of `modes`. The Input column appears only when there are several layouts.
    With `baseline`, adds baseline time / mode time for the first operation at the same size."""
    order = list(modes)
    cases = sorted((case for case in by_case(summary).items() if case[0][1] in order),
                   key=lambda item: (item[0][0], item[0][2], item[0][3], order.index(item[0][1])))
    show_layout = len({case[3] for case, _ in cases}) > 1
    median = median_lookup(summary, "queue_size", "mode", "operation")
    columns = [size, batch, *(["Input"] if show_layout else []), "Mode", *(op.capitalize() for op in operations)]
    if baseline:
        columns.append(f"{baseline} time / mode time")
    rows = []
    for (count, mode, batch_size, layout), ops in cases:
        row = [count, batch_size, *([layout] if show_layout else []), mode,
               *(format_cell(ops[operation]) for operation in operations)]
        if baseline:
            ratio = median[(count, baseline, operations[0])] / ops[operations[0]]["median_ns_per_request"]
            row.append(f"{ratio:.2f}x")
        rows.append(row)
    return markdown_table(columns, rows)


def format_cell(row: Row) -> str:
    """'median [Q1, Q3]' for a summary row (works on numbers or strings read back from a CSV)."""
    return (f"{float(row['median_ns_per_request']):.2f} "
            f"[{float(row['q1_ns_per_request']):.2f}, {float(row['q3_ns_per_request']):.2f}]")


TEXT_COLUMNS = {"Mode", "Input", "Operation"}


def markdown_table(columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    """Lines of a Markdown table. Text columns are left-aligned, everything else right-aligned."""
    lines = ["| " + " | ".join(columns) + " |",
             "| " + " | ".join("---" if column in TEXT_COLUMNS else "---:" for column in columns) + " |"]
    lines += ["| " + " | ".join(str(value) for value in row) + " |" for row in rows]
    return lines


def write_markdown(path: Path, lines: list[str]) -> None:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def read_csv(path: Path | str) -> list[Row]:
    with Path(path).open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def write_csv(path: Path | str, rows: list[Row]) -> None:
    with Path(path).open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def write_json(path: Path | str, data: Any) -> None:
    Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
