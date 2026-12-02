"""Run benchmark_buffer.py several times, each run as a separate Python process with its own seed, and report
the mean and standard deviation (SD) across runs of each run's median ns per request.

Like run_experiments.py: runs the tests first, records file hashes, and checks that no source or the extension
changed during the study. Any other options go to benchmark_buffer.py, e.g. --batch-sizes 1 8 64 256 1024.

Run from the project root with the ffi_probe venv:
  ffi_probe/.venv/bin/python -B benchmarks/run_buffer_study.py --output benchmarks/results/<new folder>
Writes run-01/ ... run-NN/ (one benchmark_buffer.py output each), logs/, study-summary.csv, study-summary.md and
suite.json.
"""
import argparse
import statistics
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import utils
from utils import ROOT, Row

SOURCES = ["benchmarks/benchmark_buffer.py", "benchmarks/utils.py", "benchmarks/run_buffer_study.py",
           "ffi_probe/src/lib.rs", "rust_scheduler/src/lib.rs", "ffi_probe/tests/test_buffer.py"]
KEY = ("queue_size", "mode", "batch_size", "operation")


def run(name: str, command: list[str], output: Path) -> None:
    """Run a command from the project root, saving its output to logs/<name>.txt. Raises if it fails."""
    print(f"Starting {name}", flush=True)
    with (output / "logs" / f"{name}.txt").open("w", encoding="utf-8") as log:
        subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=True)


def hashes() -> dict[str, str]:
    paths = [ROOT / name for name in SOURCES] + [utils.release_library_path()]
    return {str(path.relative_to(ROOT)): utils.file_hash(path) for path in paths}


def combine(run_dirs: list[Path]) -> list[Row]:
    """One row per case: mean and SD across runs of the runs' median ns per request."""
    medians: dict[tuple[str, ...], list[float]] = {}
    for run_dir in run_dirs:
        for row in utils.read_csv(run_dir / "summary.csv"):
            medians.setdefault(tuple(row[column] for column in KEY), []).append(float(row["median_ns_per_request"]))
    rows = []
    for key, values in medians.items():
        mean, sd = statistics.mean(values), statistics.stdev(values) if len(values) > 1 else 0.0
        rows.append({**dict(zip(KEY, key)), "runs": len(values), "mean_ns_per_request": mean,
                     "sd_ns_per_request": sd, "sd_percent": 100 * sd / mean,
                     "min_ns_per_request": min(values), "max_ns_per_request": max(values)})
    order = list(utils.QUEUE_MODES)  # modes in the same order as the other summaries
    return sorted(rows, key=lambda row: (int(row["queue_size"]), int(row["batch_size"]), order.index(row["mode"]),
                                         row["operation"]))


def write_summary(path: Path, rows: list[Row], runs: int) -> None:
    cell = {(row["queue_size"], row["mode"], row["batch_size"], row["operation"]):
            f"{row['mean_ns_per_request']:.2f} ± {row['sd_ns_per_request']:.2f}" for row in rows}
    table = [(size, batch, mode, cell[(size, mode, batch, "enqueue")], cell[(size, mode, batch, "dequeue")])
             for size, mode, batch, operation in cell if operation == "enqueue"]
    utils.write_markdown(path, [
        f"# Push/pop study: {runs} runs of benchmark_buffer.py", "",
        f"Each run is a separate process with its own seed. Cells: mean ± SD across the {runs} runs of each run's",
        "median ns per request; lower is faster. Per-run details are in run-NN/summary.md.", "",
        *utils.markdown_table(["Requests", "Batch", "Mode", "Enqueue", "Dequeue"], table),
    ])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, required=True, help="New directory for the study")
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--first-seed", type=int, default=263, help="Run k uses seed first-seed + k - 1")
    args, benchmark_options = parser.parse_known_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    output = args.output if args.output.is_absolute() else Path.cwd() / args.output
    (output / "logs").mkdir(parents=True, exist_ok=False)

    python = sys.executable
    suite: dict[str, Any] = {"started_utc": datetime.now(timezone.utc).isoformat(), "status": "running",
                             "runs": args.runs, "first_seed": args.first_seed, "benchmark_options": benchmark_options,
                             "python": python, "sha256": hashes()}
    utils.write_json(output / "suite.json", suite)
    try:
        run("python-tests", [python, "-B", "-m", "unittest", "discover", "-s", "ffi_probe/tests"], output)
        run("benchmark-tests", [python, "-B", "-m", "unittest", "discover", "-s", "benchmarks/tests"], output)
        run_dirs = []
        for k in range(1, args.runs + 1):
            run_dir = output / f"run-{k:02d}"
            run(f"run-{k:02d}", [python, "-B", "benchmarks/benchmark_buffer.py", "--seed", str(args.first_seed + k - 1),
                                 "--output", str(run_dir), *benchmark_options], output)
            run_dirs.append(run_dir)
        if hashes() != suite["sha256"]:
            raise RuntimeError("a source file or the extension changed during the study")
        rows = combine(run_dirs)
        utils.write_csv(output / "study-summary.csv", rows)
        write_summary(output / "study-summary.md", rows, args.runs)
        suite["status"] = "complete"
        print(f"Study complete: {output / 'study-summary.md'}", flush=True)
    except (subprocess.CalledProcessError, RuntimeError) as error:
        suite["status"] = "failed"
        suite["error"] = str(error)
        print(f"Study stopped: {error} (see {output / 'logs'})", file=sys.stderr)
    finally:
        suite["finished_utc"] = datetime.now(timezone.utc).isoformat()
        utils.write_json(output / "suite.json", suite)


if __name__ == "__main__":
    main()
