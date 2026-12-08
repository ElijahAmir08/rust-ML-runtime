"""Count Python and PyO3 calls in a real manager CPU workflow.

This diagnostic uses the limited source harness. Profiled timings include
instrumentation overhead; use benchmark_manager.py for performance claims.
"""

import argparse
import cProfile
import json
from pathlib import Path
import pstats

from benchmark_manager import make_context, sample
from benchmark_pool import extension_artifact, source_hashes


def cumulative_seconds(row):
    return row["profiled_cumulative_seconds"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=["python", "rust"], required=True)
    parser.add_argument("--blocks", type=int, default=1)
    parser.add_argument("--iterations", type=int, default=300)
    parser.add_argument("--decode-steps", type=int, default=2)
    parser.add_argument(
        "--operation",
        choices=["cold_request", "warm_shared_prefix"],
        default="warm_shared_prefix",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.blocks < 1 or args.iterations < 1 or args.decode_steps < 0:
        parser.error("Use positive blocks/iterations and nonnegative decode steps")
    if args.output.exists():
        parser.error("Choose a new output path")
    context = make_context(
        args.backend,
        args.operation,
        args.blocks,
        max(4097, args.blocks + args.decode_steps + 3),
        args.iterations,
        args.decode_steps,
    )
    sample(context)
    profiler = cProfile.Profile()
    profiler.runcall(sample, context)
    calls = []
    for (filename, line, name), (_, count, own, cumulative, _) in pstats.Stats(
        profiler
    ).stats.items():
        calls.append(
            {
                "file": filename,
                "line": line,
                "function": name,
                "calls": count,
                "calls_per_workflow": count / args.iterations,
                "profiled_self_seconds": own,
                "profiled_cumulative_seconds": cumulative,
            }
        )
    native = [row for row in calls if "NativeBlockPool" in row["function"]]
    calls.sort(key=cumulative_seconds, reverse=True)
    result = {
        "arguments": {**vars(args), "output": str(args.output)},
        "scope": "limited CPU source harness; call counts include sample validation; no inference",
        "timing_warning": "cProfile adds overhead; these are diagnostic timings, not benchmark samples",
        "native_calls_per_workflow": sum(row["calls_per_workflow"] for row in native),
        "native_calls": native,
        "calls": calls,
        "source_sha256": source_hashes(),
        **extension_artifact(),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2)
        file.write("\n")
    print(
        f"Native calls per complete workflow: {result['native_calls_per_workflow']:.3f}"
    )
    for row in native:
        print(f"{row['calls_per_workflow']:7.3f}  {row['function']}")
    print(f"Saved diagnostic profile to {args.output}")


if __name__ == "__main__":
    main()
