"""Compare actual Python BlockPool code with its Rust-backed adapter.

Use --source-harness only where full vLLM cannot import. That mode loads CPU
definitions from the checkout, but does not test normal imports or inference.
All measurements include the Python-facing interface and PyO3 conversions.
"""

import argparse
import csv
import gc
import hashlib
import importlib.machinery
import json
import platform
import random
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter_ns
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
OPERATIONS = (
    "allocate",
    "free",
    "touch",
    "cache_store",
    "evict",
    "cache_lookup_hit",
    "cache_lookup_miss",
    "prefix_scan",
    "prefix_scan_first_miss",
    "prefix_scan_partialhit",
    "compound",
)


def extension_artifact():
    """Identify the loaded binary, not Maturin's Python package initializer."""
    import _rust_kv_cache

    candidates = {}
    for name, module in tuple(sys.modules.items()):
        if name != "_rust_kv_cache" and not name.startswith("_rust_kv_cache."):
            continue
        location = getattr(module, "__file__", None)
        if location is None:
            continue
        path = Path(location).resolve()
        if not any(
            str(path).endswith(suffix)
            for suffix in importlib.machinery.EXTENSION_SUFFIXES
        ):
            continue
        if getattr(module, "NativeBlockPool", None) is _rust_kv_cache.NativeBlockPool:
            candidates[path] = (name, module)
    if len(candidates) != 1:
        raise RuntimeError(
            "Could not identify exactly one loaded _rust_kv_cache native binary"
        )
    binary, (module_name, native_module) = next(iter(candidates.items()))
    profile = getattr(
        native_module, "BUILD_PROFILE", getattr(_rust_kv_cache, "BUILD_PROFILE", None)
    )
    if profile != "release":
        raise RuntimeError(
            "Benchmarking requires BUILD_PROFILE=release; rebuild the extension with maturin --release"
        )
    result = {
        "extension": str(binary),
        "extension_module": module_name,
        "extension_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "build_profile": profile,
        "native_api_version": getattr(native_module, "API_VERSION", 1),
        "native_version": getattr(native_module, "__version__", "0.1.0"),
    }
    wrapper = Path(_rust_kv_cache.__file__).resolve()
    if wrapper != binary:
        result["wrapper"] = str(wrapper)
        result["wrapper_sha256"] = hashlib.sha256(wrapper.read_bytes()).hexdigest()
    return result


def load_implementations(source_harness):
    if source_harness:
        from test_support import load_rust_adapter, load_source_environment

        env = load_source_environment()
        adapter = load_rust_adapter()
        return (
            env.pool.BlockPool,
            adapter.RustBlockPool,
            env.single.FullAttentionManager,
            env.interface.FullAttentionSpec,
            "float32",
        )

    sys.path.insert(0, str(ROOT / "vllm"))
    import torch
    from vllm.v1.core.block_pool import BlockPool
    from vllm.v1.core.rust_block_pool import RustBlockPool
    from vllm.v1.core.single_type_kv_cache_manager import FullAttentionManager
    from vllm.v1.kv_cache_interface import FullAttentionSpec

    return (
        BlockPool,
        RustBlockPool,
        FullAttentionManager,
        FullAttentionSpec,
        torch.float32,
    )


def snapshot(pool):
    """Inspect state outside timers, including order and cached metadata."""
    return {
        "free": [
            block.block_id for block in pool.free_block_queue.get_all_free_blocks()
        ],
        "references": [block.ref_cnt for block in pool.blocks],
        "hashes": [block.block_hash for block in pool.blocks],
        "nulls": [block.is_null for block in pool.blocks],
        "free_count": pool.get_num_free_blocks(),
        "cache_keys": len(pool.cached_block_hash_to_block),
        "usage": pool.get_usage(),
    }


def make_context(
    pool_class, pool_size, batch, operation, manager_class, spec_class, dtype
):
    block_size = 16
    pool = pool_class(pool_size, True, block_size)
    hashes = [
        hashlib.sha256(f"fixture-{index}".encode()).digest() for index in range(batch)
    ]
    misses = [
        hashlib.sha256(f"missing-{index}".encode()).digest() for index in range(batch)
    ]
    request = SimpleNamespace(block_hashes=hashes)
    spec = spec_class(block_size=block_size, num_kv_heads=1, head_size=1, dtype=dtype)
    context = {
        "pool": pool,
        "batch": batch,
        "operation": operation,
        "hashes": hashes,
        "misses": misses,
        "request": request,
        "block_size": block_size,
        "manager_class": manager_class,
        "spec": spec,
    }
    context["scan_hashes"] = hashes
    context["prefix_count"] = batch
    if operation == "prefix_scan_first_miss":
        context["scan_hashes"] = [misses[0], *hashes[1:]]
        context["prefix_count"] = 0
    elif operation == "prefix_scan_partialhit":
        middle = batch // 2
        context["scan_hashes"] = [
            *hashes[:middle],
            misses[middle],
            *hashes[middle + 1 :],
        ]
        context["prefix_count"] = middle
    if operation in (
        "touch",
        "cache_lookup_hit",
        "cache_lookup_miss",
    ) or operation.startswith("prefix_scan"):
        blocks = pool.get_new_blocks(batch)
        pool.cache_full_blocks(request, blocks, 0, batch, block_size, 0)
        pool.free_blocks(blocks)
        context["blocks"] = blocks
    return context


def prefix_scan(context, backend):
    pool = context["pool"]
    if backend == "rust":
        return pool.find_cached_prefix(context["scan_hashes"], context["batch"], [0])
    return context["manager_class"].find_longest_cache_hit(
        block_hashes=context["scan_hashes"],
        max_length=context["batch"] * context["block_size"],
        kv_cache_group_ids=[0],
        block_pool=pool,
        kv_cache_spec=context["spec"],
        use_eagle=False,
        alignment_tokens=context["block_size"],
    )


def run_sample(context, backend, iterations):
    """Phase cases use one clock interval per call; compound uses one per sample."""
    pool = context["pool"]
    batch = context["batch"]
    operation = context["operation"]
    elapsed = 0
    gc_was_enabled = gc.isenabled()
    gc.disable()
    try:
        if operation == "compound":
            started = perf_counter_ns()
            for _ in range(iterations):
                blocks = pool.get_new_blocks(batch)
                pool.cache_full_blocks(
                    context["request"], blocks, 0, batch, context["block_size"], 0
                )
                pool.free_blocks(blocks)
            elapsed = perf_counter_ns() - started
            # In this complete-operation case, intermediate output destruction
            # stays in the loop; destruction of the last list is outside it.
            del blocks
        else:
            for _ in range(iterations):
                if operation == "allocate":
                    started = perf_counter_ns()
                    blocks = pool.get_new_blocks(batch)
                    elapsed += perf_counter_ns() - started
                    pool.free_blocks(blocks)
                    del blocks
                elif operation == "free":
                    blocks = pool.get_new_blocks(batch)
                    started = perf_counter_ns()
                    pool.free_blocks(blocks)
                    elapsed += perf_counter_ns() - started
                    del blocks
                elif operation == "touch":
                    started = perf_counter_ns()
                    pool.touch(context["blocks"])
                    elapsed += perf_counter_ns() - started
                    pool.free_blocks(context["blocks"])
                elif operation == "cache_store":
                    blocks = pool.get_new_blocks(batch)
                    started = perf_counter_ns()
                    pool.cache_full_blocks(
                        context["request"], blocks, 0, batch, context["block_size"], 0
                    )
                    elapsed += perf_counter_ns() - started
                    pool.free_blocks(blocks)
                    del blocks
                elif operation == "evict":
                    blocks = pool.get_new_blocks(batch)
                    pool.cache_full_blocks(
                        context["request"], blocks, 0, batch, context["block_size"], 0
                    )
                    ids = {block.block_id for block in blocks}
                    started = perf_counter_ns()
                    pool.evict_blocks(ids)
                    elapsed += perf_counter_ns() - started
                    assert all(block.block_hash is None for block in blocks)
                    pool.free_blocks(blocks)
                    del blocks
                elif operation in ("cache_lookup_hit", "cache_lookup_miss"):
                    hashes = (
                        context["hashes"]
                        if operation == "cache_lookup_hit"
                        else context["misses"]
                    )
                    result = []
                    started = perf_counter_ns()
                    for block_hash in hashes:
                        result.append(pool.get_cached_block(block_hash, [0]))
                    elapsed += perf_counter_ns() - started
                    if operation == "cache_lookup_hit":
                        assert all(item is not None for item in result)
                        assert all(
                            item[0] is block
                            for item, block in zip(result, context["blocks"])
                        )
                    else:
                        assert all(item is None for item in result)
                    del result
                elif operation.startswith("prefix_scan"):
                    started = perf_counter_ns()
                    result = prefix_scan(context, backend)
                    elapsed += perf_counter_ns() - started
                    assert len(result[0]) == context["prefix_count"]
                    assert all(
                        actual is expected
                        for actual, expected in zip(
                            result[0], context["blocks"][: context["prefix_count"]]
                        )
                    )
                    del result
                else:
                    raise ValueError(f"Unknown operation: {operation}")
    finally:
        if gc_was_enabled:
            gc.enable()
    assert pool.get_num_free_blocks() == pool.num_gpu_blocks - 1
    return elapsed


def summarize(rows):
    groups = {}
    for row in rows:
        if row["phase"] == "measured":
            key = (row["operation"], row["batch_size"], row["backend"])
            groups.setdefault(key, []).append(row["ns_per_block"])
    summaries = []
    for (operation, batch, backend), samples in sorted(groups.items()):
        q1, _, q3 = statistics.quantiles(samples, n=4, method="inclusive")
        mean = statistics.mean(samples)
        stdev = statistics.stdev(samples)
        summaries.append(
            {
                "operation": operation,
                "batch_size": batch,
                "backend": backend,
                "trials": len(samples),
                "median_ns_per_block": statistics.median(samples),
                "q1_ns_per_block": q1,
                "q3_ns_per_block": q3,
                "min_ns_per_block": min(samples),
                "max_ns_per_block": max(samples),
                "mean_ns_per_block": mean,
                "stdev_ns_per_block": stdev,
                "cv_percent": 100 * stdev / mean if mean else 0,
            }
        )
    return summaries


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def source_hashes():
    paths = [Path(__file__), ROOT / "rust_kv_cache/test_support.py"]
    for name in ("Cargo.toml", "Cargo.lock", "pyproject.toml"):
        paths.append(ROOT / "rust_kv_cache" / name)
    paths.extend((ROOT / "rust_kv_cache/src").glob("*.rs"))
    for name in (
        "block_pool.py",
        "kv_cache_utils.py",
        "kv_cache_coordinator.py",
        "single_type_kv_cache_manager.py",
        "kv_cache_manager.py",
        "rust_block_pool.py",
        "rust_kv_attestation.py",
    ):
        paths.append(ROOT / "vllm/vllm/v1/core" / name)
    paths.append(ROOT / "vllm/vllm/v1/kv_cache_interface.py")
    paths.append(ROOT / "vllm/vllm/v1/core/sched/scheduler.py")
    paths.append(ROOT / "vllm/vllm/envs.py")
    return {
        str(path.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        for path in paths
        if path.is_file()
    }


def checkout_metadata():
    from vllm.v1.core.rust_kv_attestation import read_git_head

    return {
        "parent_commit": read_git_head(ROOT),
        "vllm_commit": read_git_head(ROOT / "vllm"),
        "python_executable": sys.executable,
        "revision_note": "Source hashes also identify uncommitted experimental edits",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-harness", action="store_true")
    parser.add_argument("--pool-blocks", type=int, default=4097)
    parser.add_argument("--batches", type=int, nargs="+", default=[1, 8, 32, 128])
    parser.add_argument("--iterations", type=int, default=500)
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--trials", type=int, default=9)
    parser.add_argument("--seed", type=int, default=263)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.iterations < 1 or args.warmups < 1 or args.trials < 3:
        parser.error("Use positive iterations/warmups and at least three trials")
    if args.pool_blocks < 2 or any(
        batch < 1 or batch >= args.pool_blocks for batch in args.batches
    ):
        parser.error("Each batch must fit the pool after reserving block 0")
    if args.output.exists():
        parser.error(
            "Choose a new output directory; existing measurements are not overwritten"
        )

    python_pool, rust_pool, manager, spec, dtype = load_implementations(
        args.source_harness
    )
    artifact = extension_artifact()
    randomizer = random.Random(args.seed)
    cases = [
        (operation, batch)
        for operation in OPERATIONS
        for batch in sorted(set(args.batches))
    ]
    randomizer.shuffle(cases)
    clock_samples = []
    for _ in range(1000):
        started = perf_counter_ns()
        clock_samples.append(perf_counter_ns() - started)
    rows = []
    for operation, batch in cases:
        contexts = {
            "python": make_context(
                python_pool, args.pool_blocks, batch, operation, manager, spec, dtype
            ),
            "rust": make_context(
                rust_pool, args.pool_blocks, batch, operation, manager, spec, dtype
            ),
        }
        assert snapshot(contexts["python"]["pool"]) == snapshot(
            contexts["rust"]["pool"]
        )
        # An identical untimed preflight exercises each complete operation path.
        run_sample(contexts["python"], "python", 3)
        run_sample(contexts["rust"], "rust", 3)
        assert snapshot(contexts["python"]["pool"]) == snapshot(
            contexts["rust"]["pool"]
        )
        for trial in range(-args.warmups, args.trials):
            backends = ["python", "rust"]
            randomizer.shuffle(backends)
            for backend in backends:
                elapsed = run_sample(contexts[backend], backend, args.iterations)
                rows.append(
                    {
                        "operation": operation,
                        "batch_size": batch,
                        "backend": backend,
                        "phase": "warmup" if trial < 0 else "measured",
                        "trial": trial,
                        "iterations": args.iterations,
                        "elapsed_ns": elapsed,
                        "input_blocks": batch * args.iterations,
                        "ns_per_block": elapsed / (batch * args.iterations),
                    }
                )
            assert snapshot(contexts["python"]["pool"]) == snapshot(
                contexts["rust"]["pool"]
            )
        del contexts
        gc.collect()
    summaries = summarize(rows)
    args.output.mkdir(parents=True)
    write_csv(args.output / "raw.csv", rows)
    write_csv(args.output / "summary.csv", summaries)
    metadata = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "python": sys.version,
        "platform": platform.platform(),
        "processor": platform.processor(),
        "source_harness": args.source_harness,
        "scope": "CPU bookkeeping only; no GPU inference, normal-import validation, request hashing, or tensors"
        if args.source_harness
        else "Python-facing BlockPool component microbenchmark; no inference",
        **artifact,
        **checkout_metadata(),
        "source_sha256": source_hashes(),
        "arguments": {**vars(args), "output": str(args.output)},
        "correctness": "identical initial state, per-case preflight, and post-trial state comparisons passed",
        "timing": "per-call intervals except compound (one interval around repeated allocate/cache/free cycles); includes Python/PyO3 conversions and output allocation",
        "exclusions": "pool construction, prepared input hashes/lists, cleanup for isolated phases, validation, and final returned-list destruction",
        "compound": "includes all repeated allocate/cache/free operations and intermediate list destruction; normalized per block cycle, not per individual sub-operation",
        "fixture": "reused SHA-256 bytes prepared outside timing; one full-attention cache group; cached-store/compound reuse hash keys and can create duplicate cached IDs",
        "normalization": "ns_per_block divides by iterations times configured batch. Prefix scans count input candidates, not only examined hashes; first-miss scans may stop after one lookup. Multiply by batch for time per complete scan.",
        "gc": "cyclic collection disabled per sample and restored; reference counting remains active",
        "empty_timer_median_ns": statistics.median(clock_samples),
        "timer_diagnostic_subtracted": False,
        "uncertainty": "Q1-Q3 across measured trials; not confidence intervals",
    }
    (args.output / "environment.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Saved {len(rows)} raw rows and {len(summaries)} summaries to {args.output}")
    print("Python/Rust median time ratios (greater than 1 means less time for Rust):")
    by_case = {}
    for row in summaries:
        by_case.setdefault((row["operation"], row["batch_size"]), {})[
            row["backend"]
        ] = row["median_ns_per_block"]
    for (operation, batch), values in sorted(by_case.items()):
        print(
            f"{operation:20} batch={batch:3}: {values['python'] / values['rust']:.3f}x"
        )


if __name__ == "__main__":
    main()
