"""Build, test, and run the independent queue study"""

import argparse
import math
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import utils
from utils import ROOT, Row


SOURCES = [
    "rust_scheduler/src/lib.rs", "rust_scheduler/Cargo.toml", "rust_scheduler/Cargo.lock",
    "rust_scheduler/examples/benchmark_native.rs",
    "ffi_probe/src/lib.rs", "ffi_probe/Cargo.toml", "ffi_probe/Cargo.lock", "ffi_probe/pyproject.toml",
    "ffi_probe/tests/test_queue.py", "ffi_probe/tests/test_simulation.py",
    "benchmarks/benchmark_local_queue.py", "benchmarks/benchmark_simulation.py",
    "benchmarks/benchmark_interleaved_queue.py", "benchmarks/run_experiments.py",
    "benchmarks/tests/test_local_queue.py", "benchmarks/tests/test_simulation_benchmark.py",
    "benchmarks/tests/test_interleaved_queue.py",
    "benchmarks/tests/test_run_experiments.py",
    "benchmarks/utils.py", "benchmarks/tests/test_utils.py",
]


def run_command(name: str, command: list[str], output: Path, environment: dict[str, str],
                manifest: dict[str, Any]) -> None:
    log_path = output / "logs" / f"{name}.txt"
    record: dict[str, Any] = {"name": name, "command": command, "log": str(log_path.relative_to(output))}
    manifest["commands"].append(record)
    print(f"Starting {name}", flush=True)
    with log_path.open("w", encoding="utf-8") as log:
        with subprocess.Popen(command, cwd=ROOT, env=environment, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace") as process:
            for line in process.stdout or ():
                log.write(line)
                print(line.rstrip(), flush=True)
            record["exit_code"] = process.wait()
    if record["exit_code"] != 0:
        raise RuntimeError(f"{name} failed; see {log_path}")


def save_native_results(log_path: Path, directory: Path, compiler: str) -> dict[str, int]:
    # The simplified Rust program prints CSV instead of writing result files.
    rows = utils.read_csv(log_path)
    if not rows:
        raise ValueError("Native benchmark returned no samples")
    groups: dict[tuple[int, str], list[Row]] = {}
    modes = {"enqueue": "rust_native_queue", "dequeue": "rust_native_queue",
             "simulate_fifo": "rust_native_simulation"}
    for row in rows:
        for field in ("queue_size", "trial", "cycles", "elapsed_ns"):
            row[field] = int(row[field])
        row["ns_per_request"] = float(row["ns_per_request"])
        if (row["queue_size"] < 1 or row["cycles"] < 1 or row["trial"] < 1
                or row["elapsed_ns"] < 0 or row["stage"] not in ("warmup", "measured")
                or row["operation"] not in modes):
            raise ValueError("Invalid native sample")
        row["total_items"] = row["queue_size"] * row["cycles"]
        if not math.isclose(row["ns_per_request"], row["elapsed_ns"] / row["total_items"],
                            rel_tol=1e-12):
            raise ValueError("Native sample has incorrect ns/request")
        row["mode"] = modes[row["operation"]]
        key = (row["queue_size"], row["operation"])
        groups.setdefault(key, []).append(row)

    parameters: dict[str, int] | None = None
    sizes = sorted(set(row["queue_size"] for row in rows))
    for count in sizes:
        for operation in modes:
            samples = groups.get((count, operation), [])
            warmups = sorted(row["trial"] for row in samples if row["stage"] == "warmup")
            trials = sorted(row["trial"] for row in samples if row["stage"] == "measured")
            if (not warmups or len(trials) < 3 or warmups != list(range(1, len(warmups) + 1))
                    or trials != list(range(1, len(trials) + 1))):
                raise ValueError("Native output has missing or duplicate trials")
            settings = {"warmups": len(warmups), "trials": len(trials)}
            if parameters is not None and parameters != settings:
                raise ValueError("Native cases have different trial counts")
            parameters = settings
    if parameters is None:
        raise ValueError("Native benchmark returned no samples")
    summary = utils.summarize(rows)

    directory.mkdir()
    utils.write_csv(directory / "raw.csv", rows)
    utils.write_csv(directory / "summary.csv", summary)
    utils.write_markdown(directory / "summary.md", [
        "# Native Rust measurements", "",
        "Median [Q1, Q3] ns/request. Warm-ups are excluded; quartiles are not confidence intervals.",
        "Queue phases include growth/output allocation. Simulation excludes queue preload.",
        "No Python/PyO3 is included. Settings come from the Rust source constants.", "",
        *utils.markdown_table(["Requests", "Operation", "Time"],
                              [(row["queue_size"], row["operation"], utils.format_cell(row)) for row in summary]),
    ])
    (directory / "environment.txt").write_text(
        f"status=complete\nbenchmark=simplified benchmark_native\nbuild_profile=release\n"
        f"os={platform.platform()}\narchitecture={platform.machine()}\nlogical_cpus={os.cpu_count()}\n"
        f"clock=std::time::Instant\nsizes={sizes}\nwarmups={parameters['warmups']}\n"
        f"trials={parameters['trials']}\nrepetitions=fixed work per sample, configured in Rust\n"
        f"source_and_binary_hashes=../suite.json\nrustc:\n{compiler}\n",
        encoding="utf-8")
    return parameters


def write_overview(output: Path, repetitions: int, quick: bool) -> None:
    lines = ["# Independent queue study results", "",
             "This is a local numeric queue/simulation study, not an inference benchmark.",
             "Entries are median [Q1, Q3] ns/request unless stated otherwise.",
             "Each run is a separate process. Quartiles are not confidence intervals.", ""]
    if quick:
        lines.extend(["**Quick smoke run: use full defaults for report measurements.**", ""])
    lines.extend(["Native runs use the constants in benchmark_native.rs, including during --quick.", ""])
    for run in range(1, repetitions + 1):
        lines.extend([f"## Process set {run}", ""])
        queue = utils.read_csv(output / f"queue-{run}/summary.csv")
        count = max(int(row["queue_size"]) for row in queue)
        shown_batches = (min(256, count), min(1024, count))
        queue_table = [(row["mode"], row["batch_size"], row["input_layout"], row["operation"], utils.format_cell(row))
                       for row in queue if int(row["queue_size"]) == count and (
                           row["input_layout"] == "individual"
                           or (row["input_layout"] == "prepared" and int(row["batch_size"]) in shown_batches))]
        simulation_table = [(row["queue_size"], row["mode"], utils.format_cell(row))
                            for row in utils.read_csv(output / f"simulation-{run}/summary.csv")]
        native_table = [(row["queue_size"], row["operation"], utils.format_cell(row))
                        for row in utils.read_csv(output / f"native-{run}/summary.csv")]
        interleaved = utils.read_csv(output / f"interleaved-{run}/summary.csv")
        depth = max(int(row["queue_size"]) for row in interleaved)
        interleaved_table = [(row["mode"], row["batch_size"], utils.format_cell(row)) for row in interleaved
                             if int(row["queue_size"]) == depth and row["operation"] == "paired"]
        lines.extend([
            f"### Fill/drain queue, {count:,} requests", "",
            *utils.markdown_table(["Mode", "Batch", "Input", "Operation", "Time"], queue_table),
            "", "### Full simulation pipeline", "",
            "Includes input loading, computation, and complete Python output records.", "",
            *utils.markdown_table(["Requests", "Mode", "Time"], simulation_table),
            "", "### Native Rust diagnostic", "",
            "Queue phases include native result allocation. Simulation excludes queue preload.",
            "These scopes differ from the complete Python-facing pipeline; do not subtract them as exact FFI overhead.", "",
            *utils.markdown_table(["Requests", "Operation", "Time"], native_table),
            "", f"### Interleaved queue, maintained depth {depth:,}", "",
            "Paired time is enqueue + dequeue time per remove/add pair, not whole-trace wall time.",
            "Separate per-burst clock reads particularly affect burst size one; no timer cost is subtracted.", "",
            *utils.markdown_table(["Mode", "Burst", "Paired time"], interleaved_table),
            "",
        ])
    lines.extend(["## Files", "",
                  "Each workload directory contains raw samples, summary CSV/Markdown, and environment information.",
                  "suite.json records exact commands, source hashes, binary hashes, and overall status.",
                  "logs/ contains the release build, tests, and each run's output.", ""])
    utils.write_markdown(output / "study-summary.md", lines)


def main() -> int:
    # Windows consoles may otherwise reject the build tool's Unicode output.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="New directory inside the project")
    parser.add_argument("--repetitions", type=int, default=2)
    parser.add_argument("--quick", action="store_true", help="Small smoke workloads, not report measurements")
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    output = Path(args.output)
    if not output.is_absolute():
        output = ROOT / output
    output = output.resolve()
    if ROOT not in output.parents:
        parser.error("Choose an output directory inside this project")
    project_environment = (ROOT / "ffi_probe/.venv").resolve()
    if Path(sys.prefix).resolve() != project_environment or project_environment not in Path(sys.executable).resolve().parents:
        parser.error("Run with the project's ffi_probe/.venv Python interpreter")
    output.mkdir(parents=True, exist_ok=False)
    (output / "logs").mkdir()
    manifest = {"started_utc": datetime.now(timezone.utc).isoformat(), "status": "running",
                "quick": args.quick, "repetitions": args.repetitions, "python": sys.executable,
                "source_sha256": {name: utils.file_hash(ROOT / name) for name in SOURCES}, "commands": []}
    manifest_path = output / "suite.json"
    utils.write_json(manifest_path, manifest)
    environment = os.environ.copy()
    environment["VIRTUAL_ENV"] = sys.prefix
    environment["PYO3_PYTHON"] = sys.executable
    environment["CARGO_NET_OFFLINE"] = "true"
    environment["CARGO_TARGET_DIR"] = str(ROOT / "target/ffi-probe")
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONIOENCODING"] = "utf-8"
    python = sys.executable
    native = ROOT / "target/native-simple/release/examples/benchmark_native.exe"
    if sys.platform != "win32":
        native = native.with_suffix("")
    try:
        run_command("build-extension", [python, "-m", "maturin", "develop", "--manifest-path",
                    "ffi_probe/Cargo.toml", "--release", "--locked", "--offline"], output, environment, manifest)
        run_command("rust-tests", ["cargo", "test", "--manifest-path", "rust_scheduler/Cargo.toml",
                    "--all-targets", "--release", "--locked", "--offline", "--target-dir", "target/native-simple"], output, environment, manifest)
        run_command("python-tests", [python, "-B", "-m", "unittest", "discover", "-s", "ffi_probe/tests", "-v"], output, environment, manifest)
        run_command("benchmark-tests", [python, "-B", "-m", "unittest", "discover", "-s", "benchmarks/tests", "-v"], output, environment, manifest)
        run_command("build-native", ["cargo", "build", "--manifest-path", "rust_scheduler/Cargo.toml",
                    "--example", "benchmark_native", "--release", "--locked", "--offline", "--target-dir", "target/native-simple"], output, environment, manifest)
        compiler = subprocess.run(["rustc", "-Vv"], cwd=ROOT, env=environment, check=True,
                                  capture_output=True, text=True, encoding="utf-8").stdout.strip()
        release_library = utils.release_library_path()
        manifest["binary_sha256"] = {str(path.relative_to(ROOT)): utils.file_hash(path) for path in (native, release_library)}
        for run in range(1, args.repetitions + 1):
            seed = str(262 + run)
            queue_options = ["--sizes", "17", "103", "--batch-sizes", "1", "8", "--warmups", "1",
                             "--trials", "3", "--min-sample-ms", "0.2"] if args.quick else []
            simulation_options = ["--sizes", "17", "103", "--warmups", "1", "--trials", "3", "--min-sample-ms", "0.2"] if args.quick else []
            interleaved_options = ["--depths", "17", "103", "--burst-sizes", "1", "8", "--cycles", "20",
                                   "--warmups", "1", "--trials", "3"] if args.quick else []
            run_command(f"queue-{run}", [python, "-B", "benchmarks/benchmark_local_queue.py", "--seed", seed,
                        "--output", str(output / f"queue-{run}"), *queue_options], output, environment, manifest)
            run_command(f"simulation-{run}", [python, "-B", "benchmarks/benchmark_simulation.py", "--seed", seed,
                        "--release-library", str(release_library), "--output", str(output / f"simulation-{run}"),
                        *simulation_options], output, environment, manifest)
            run_command(f"native-{run}", [str(native)], output, environment, manifest)
            parameters = save_native_results(output / f"logs/native-{run}.txt", output / f"native-{run}", compiler)
            manifest.setdefault("workload_parameters", {})[f"native-{run}"] = parameters
            run_command(f"interleaved-{run}", [python, "-B", "benchmarks/benchmark_interleaved_queue.py", "--seed", seed,
                        "--output", str(output / f"interleaved-{run}"), *interleaved_options], output, environment, manifest)
        for name, digest in manifest["source_sha256"].items():
            if utils.file_hash(ROOT / name) != digest:
                raise RuntimeError(f"Source changed during the study: {name}")
        for name, digest in manifest["binary_sha256"].items():
            if utils.file_hash(ROOT / name) != digest:
                raise RuntimeError(f"Binary changed during the study: {name}")
        write_overview(output, args.repetitions, args.quick)
        manifest["status"] = "complete"
        print(f"Study completed: {output / 'study-summary.md'}", flush=True)
    except Exception as error:
        manifest["status"] = "failed"
        manifest["error"] = str(error)
        print(f"Study stopped: {error}", file=sys.stderr)
    finally:
        manifest["finished_utc"] = datetime.now(timezone.utc).isoformat()
        utils.write_json(manifest_path, manifest)
    return 0 if manifest["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
