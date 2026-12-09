"""Run the existing CPU manager benchmark as a small project demonstration."""

import argparse
import csv
import importlib
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone
from uuid import uuid4


MEASUREMENT_SCOPE = (
    "These are CPU source-harness manager-workflow measurements, including "
    "PyO3 overhead. They are not end-to-end GPU inference speedups."
)


def is_repository(path):
    return (path / "rust_kv_cache/benchmark_manager.py").is_file() and (
        path / "vllm/vllm/v1/core/kv_cache_manager.py"
    ).is_file()


def find_repository(explicit=None):
    """Develop installs and the portable script resolve from their source path."""
    configured = explicit or os.environ.get("RUST_ML_RUNTIME_ROOT")
    if configured:
        root = Path(configured).expanduser().resolve()
        if is_repository(root):
            return root
        raise ValueError(
            f"Not a complete project checkout: {root}. "
            "Run git submodule sync --recursive and "
            "git submodule update --init --recursive in the project checkout."
        )
    for location in (Path(__file__).resolve().parent, Path.cwd()):
        for root in (location, *location.parents):
            if is_repository(root):
                return root
    raise ValueError(
        "Cannot find the project and its pinned vLLM source. "
        "Use --repo PATH, set RUST_ML_RUNTIME_ROOT, or run the portable "
        "scripts/demo_kv.py from a complete recursive checkout."
    )


def check_extension():
    try:
        native = importlib.import_module("_rust_kv_cache")
    except ImportError as error:
        raise ValueError(
            "Cannot import _rust_kv_cache in this Python environment. "
            "Activate the intended virtual environment, then run "
            "python -m maturin develop --manifest-path "
            "rust_kv_cache/Cargo.toml --release --locked from the project root. "
            f"Import error: {error}"
        ) from error
    version = getattr(native, "__version__", None)
    api = getattr(native, "API_VERSION", None)
    profile = getattr(native, "BUILD_PROFILE", None)
    if version != "0.2.0" or api != 2:
        raise ValueError(
            f"Unexpected native extension: version={version}, API={api}. "
            "Rebuild this checkout; V2 requires version 0.2.0 and API 2."
        )
    pool_type = getattr(native, "NativeBlockPool", None)
    if pool_type is None or not hasattr(pool_type, "cached_prefix_bytes"):
        raise ValueError(
            "The native extension lacks the final V2 prefix method; rebuild it."
        )
    if profile != "release":
        print(
            f"WARNING: extension build profile is {profile!r}. "
            "Rebuild with --release before interpreting performance.",
            file=sys.stderr,
        )
    print(f"Native extension: version {version}, API {api}, profile {profile}")


def benchmark_command(root, output, full=False):
    blocks = ["1", "4", "8", "32", "128"] if full else ["1", "128"]
    return [
        sys.executable,
        "-B",
        str(root / "rust_kv_cache/benchmark_manager.py"),
        "--source-harness",
        "--blocks",
        *blocks,
        "--iterations",
        "300" if full else "20",
        "--warmups",
        "2" if full else "1",
        "--trials",
        "9" if full else "3",
        "--seed",
        "263",
        "--decode-steps",
        "2",
        "--output",
        str(output),
    ]


def print_summary(output):
    groups = {}
    with (output / "summary.csv").open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            key = (row["operation"], int(row["prompt_blocks"]))
            groups.setdefault(key, {})[row["backend"]] = float(
                row["median_ns_per_request_workflow"]
            )
    print("\nMedian time per complete request workflow (microseconds)")
    print(
        f"{'Workload':22} {'Blocks':>6} {'Python us':>12} {'Rust us':>12} {'Python/Rust':>12}"
    )
    if not groups:
        raise ValueError("The benchmark produced no summary rows.")
    for (operation, blocks), values in sorted(groups.items()):
        python_time = values["python"]
        rust_time = values["rust"]
        print(
            f"{operation:22} {blocks:6} {python_time / 1000:12.2f} "
            f"{rust_time / 1000:12.2f} {python_time / rust_time:11.2f}x"
        )
    print("A Python/Rust ratio above 1 means Rust took less time in this run.")
    print(f"Results directory: {output}")
    print(MEASUREMENT_SCOPE)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--quick",
        action="store_true",
        help="default: 1/128 blocks, 20 workflows, 1 warm-up, 3 trials",
    )
    mode.add_argument(
        "--full",
        action="store_true",
        help="1/4/8/32/128 blocks, 300 workflows, 2 warm-ups, 9 trials",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="new results directory; relative to your current directory",
    )
    parser.add_argument(
        "--repo",
        type=Path,
        help="project checkout (needed for a noneditable wheel used outside the checkout)",
    )
    args = parser.parse_args(argv)
    try:
        if not __debug__:
            raise ValueError(
                "Run Python without -O; the benchmark uses assertions for correctness checks."
            )
        root = find_repository(args.repo)
        output = args.output
        if output is None:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            output = (
                root
                / "benchmarks/results/rust-kv-cache-v2"
                / f"demo-{stamp}-{uuid4().hex[:8]}"
            )
        output = output.expanduser().resolve()
        if output.exists():
            raise ValueError(
                f"Results already exist: {output}. Choose a new --output directory."
            )
        check_extension()
        print(f"Python: {sys.executable}")
        print(f"Project: {root}")
        print(
            "Full CPU experiment"
            if args.full
            else "Quick demonstration: small sample, not a rigorous full experiment"
        )
        print(
            "16-token blocks; cold requests and warm shared-prefix reuse; two decode steps."
        )
        print(MEASUREMENT_SCOPE, flush=True)
        result = subprocess.run(benchmark_command(root, output, args.full), cwd=root)
        if result.returncode:
            print(
                f"Benchmark failed with exit code {result.returncode}.", file=sys.stderr
            )
            return result.returncode if result.returncode > 0 else 1
        print_summary(output)
        return 0
    except (OSError, ValueError, KeyError, csv.Error) as error:
        print(f"demo-kv: {error}", file=sys.stderr)
        return 1
