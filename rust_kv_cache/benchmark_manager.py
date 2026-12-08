"""Measure actual KVCacheManager CPU workflows through both pool backends.

This deliberately requires the limited source harness. It executes the real
manager/coordinator/single-type/pool method bodies with prehashed request inputs,
not model inference, request hashing, tensors, or normal vLLM package imports.
"""

import argparse
import gc
import hashlib
import json
import os
import platform
import random
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter_ns

from benchmark_pool import (
    checkout_metadata,
    extension_artifact,
    source_hashes,
    write_csv,
)
from test_support import (
    PrehashedRequest,
    full_attention_config,
    load_rust_adapter,
    load_source_environment,
    pool_snapshot,
)


ROOT = Path(__file__).resolve().parents[1]


def make_context(backend, operation, blocks, pool_blocks, iterations, decode_steps):
    source = load_source_environment()
    adapter = load_rust_adapter()
    previous = os.environ.get("VLLM_KV_CACHE_BACKEND")
    os.environ["VLLM_KV_CACHE_BACKEND"] = backend
    try:
        manager = source.manager.KVCacheManager(
            full_attention_config(pool_blocks, 16),
            max_model_len=(blocks + decode_steps + 2) * 16,
            hash_block_size=16,
            enable_caching=True,
        )
    finally:
        if previous is None:
            os.environ.pop("VLLM_KV_CACHE_BACKEND", None)
        else:
            os.environ["VLLM_KV_CACHE_BACKEND"] = previous
    pool = manager.block_pool
    if backend == "rust":
        from _rust_kv_cache import NativeBlockPool

        if type(pool) is not adapter.RustBlockPool or not isinstance(
            pool._native, NativeBlockPool
        ):
            raise RuntimeError(
                "Rust manager workflow did not select the exact Rust adapter and native owner"
            )
    elif type(pool) is not source.pool.BlockPool:
        raise RuntimeError(
            "Python manager workflow did not select the original BlockPool"
        )
    prompt_tokens = blocks * 16 + (1 if operation == "warm_shared_prefix" else 0)
    requests = []
    for index in range(iterations):
        prefix = (
            b"warm-common"
            if operation == "warm_shared_prefix"
            else f"cold-{index}".encode()
        )
        # Future decode-token hashes are prepared as fixtures; token hashing is
        # outside this bookkeeping measurement, just as prompt hashing is.
        request = PrehashedRequest(str(index), prompt_tokens + decode_steps, 16, prefix)
        request.num_tokens = prompt_tokens
        requests.append(request)
    if operation == "warm_shared_prefix":
        seed = PrehashedRequest("seed", blocks * 16, 16, b"warm-common")
        allocated = manager.allocate_slots(seed, seed.num_tokens)
        assert allocated is not None
        manager.free(seed)
    return {
        "manager": manager,
        "requests": requests,
        "operation": operation,
        "blocks": blocks,
        "prompt_tokens": prompt_tokens,
        "decode_steps": decode_steps,
    }


def sample(context):
    manager = context["manager"]
    if context["operation"] == "cold_request":
        if not manager.reset_prefix_cache():
            raise RuntimeError("Cold-case cache reset failed outside timing")
    outputs = []
    gc_was_enabled = gc.isenabled()
    gc.disable()
    try:
        started = perf_counter_ns()
        for request in context["requests"]:
            request.num_tokens = context["prompt_tokens"]
            request.num_computed_tokens = 0
            manager.new_step_starts()
            computed, hit_tokens = manager.get_computed_blocks(request)
            allocated = manager.allocate_slots(
                request,
                request.num_tokens - hit_tokens,
                num_new_computed_tokens=hit_tokens,
                new_computed_blocks=computed,
            )
            if allocated is None:
                raise RuntimeError(
                    "Unexpected allocation failure in a fitting workflow"
                )
            initial_ids = manager.get_block_ids(request.request_id)
            common_counts = [manager.get_num_common_prefix_blocks(request.request_id)]
            request.num_computed_tokens = request.num_tokens
            decode_ids = []
            for _ in range(context["decode_steps"]):
                request.num_tokens += 1
                manager.new_step_starts()
                added = manager.allocate_slots(request, 1)
                if added is None:
                    raise RuntimeError("Unexpected decode allocation failure")
                decode_ids.append(added.get_block_ids(allow_none=True))
                common_counts.append(
                    manager.get_num_common_prefix_blocks(request.request_id)
                )
                request.num_computed_tokens += 1
            manager.free(request)
            outputs.append((hit_tokens, initial_ids, decode_ids, common_counts))
        elapsed = perf_counter_ns() - started
    finally:
        if gc_was_enabled:
            gc.enable()
    expected_hits = (
        context["blocks"] * 16 if context["operation"] == "warm_shared_prefix" else 0
    )
    assert all(output[0] == expected_hits for output in outputs)
    assert (
        manager.block_pool.get_num_free_blocks()
        == manager.block_pool.num_gpu_blocks - 1
    )
    return elapsed, outputs


def summarize(rows):
    groups = {}
    for row in rows:
        if row["phase"] == "measured":
            key = (row["operation"], row["prompt_blocks"], row["backend"])
            groups.setdefault(key, []).append(row["ns_per_request_workflow"])
    summaries = []
    for (operation, blocks, backend), values in sorted(groups.items()):
        q1, _, q3 = statistics.quantiles(values, n=4, method="inclusive")
        mean = statistics.mean(values)
        stdev = statistics.stdev(values)
        summaries.append(
            {
                "operation": operation,
                "prompt_blocks": blocks,
                "backend": backend,
                "trials": len(values),
                "median_ns_per_request_workflow": statistics.median(values),
                "q1_ns_per_request_workflow": q1,
                "q3_ns_per_request_workflow": q3,
                "min_ns_per_request_workflow": min(values),
                "max_ns_per_request_workflow": max(values),
                "mean_ns_per_request_workflow": mean,
                "stdev_ns_per_request_workflow": stdev,
                "cv_percent": 100 * stdev / mean if mean else 0,
            }
        )
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-harness", action="store_true")
    parser.add_argument("--blocks", type=int, nargs="+", default=[8, 32, 128])
    parser.add_argument("--pool-blocks", type=int, default=4097)
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--decode-steps", type=int, default=2)
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--trials", type=int, default=9)
    parser.add_argument("--seed", type=int, default=263)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.source_harness:
        parser.error(
            "This CPU workflow driver requires --source-harness; use benchmark_inference.py for real inference"
        )
    if (
        args.iterations < 1
        or args.decode_steps < 1
        or args.warmups < 1
        or args.trials < 3
    ):
        parser.error(
            "Use positive iterations/decode/warmup counts and at least three trials"
        )
    if any(
        blocks < 1 or blocks + (args.decode_steps // 16) + 3 >= args.pool_blocks
        for blocks in args.blocks
    ):
        parser.error("The pool must fit a prompt, decode growth, and reserved block 0")
    if args.output.exists():
        parser.error("Choose a new output directory; measurements are not overwritten")
    artifact = extension_artifact()
    randomizer = random.Random(args.seed)
    cases = [
        (operation, blocks)
        for operation in ("cold_request", "warm_shared_prefix")
        for blocks in sorted(set(args.blocks))
    ]
    randomizer.shuffle(cases)
    rows = []
    for operation, blocks in cases:
        contexts = {
            backend: make_context(
                backend,
                operation,
                blocks,
                args.pool_blocks,
                args.iterations,
                args.decode_steps,
            )
            for backend in ("python", "rust")
        }
        assert pool_snapshot(contexts["python"]["manager"].block_pool) == pool_snapshot(
            contexts["rust"]["manager"].block_pool
        )
        # Complete untimed preflight, including the higher-level output shape.
        _, python_outputs = sample(contexts["python"])
        _, rust_outputs = sample(contexts["rust"])
        assert python_outputs == rust_outputs
        assert pool_snapshot(contexts["python"]["manager"].block_pool) == pool_snapshot(
            contexts["rust"]["manager"].block_pool
        )
        del python_outputs, rust_outputs
        for trial in range(-args.warmups, args.trials):
            order = ["python", "rust"]
            randomizer.shuffle(order)
            outputs = {}
            for backend in order:
                elapsed, outputs[backend] = sample(contexts[backend])
                rows.append(
                    {
                        "operation": operation,
                        "prompt_blocks": blocks,
                        "backend": backend,
                        "phase": "warmup" if trial < 0 else "measured",
                        "trial": trial,
                        "iterations": args.iterations,
                        "decode_steps": args.decode_steps,
                        "elapsed_ns": elapsed,
                        "ns_per_request_workflow": elapsed / args.iterations,
                    }
                )
            assert outputs["python"] == outputs["rust"]
            assert pool_snapshot(
                contexts["python"]["manager"].block_pool
            ) == pool_snapshot(contexts["rust"]["manager"].block_pool)
            del outputs
        del contexts
        gc.collect()
    summaries = summarize(rows)
    args.output.mkdir(parents=True)
    write_csv(args.output / "raw.csv", rows)
    write_csv(args.output / "summary.csv", summaries)
    hashes = source_hashes()
    hashes[str(Path(__file__).resolve().relative_to(ROOT)).replace("\\", "/")] = (
        hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    )
    metadata = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "python": sys.version,
        "platform": platform.platform(),
        "processor": platform.processor(),
        "source_harness": True,
        "scope": "actual KVCacheManager/coordinator/single-type/pool CPU method definitions with prehashed lightweight requests; no normal vLLM import, real Request hashing, GPU tensors, or inference",
        "arguments": {**vars(args), "output": str(args.output)},
        "actual_pool_classes": ["BlockPool", "RustBlockPool"],
        **artifact,
        **checkout_metadata(),
        "source_sha256": hashes,
        "correctness": "complete output equivalence and pool state equality after preflight and each trial passed",
        "workload": "one active request at a time; prefix caching enabled; each workflow does prefix lookup, prefill allocation, full initial ID export, common-prefix counts, decode allocations/new-ID exports, and request free",
        "cold_request": "unique hash prefixes per request; all cache hashes reset outside each sample; persistent pool/free order across iterations and samples",
        "warm_shared_prefix": "a seeded cached prefix is reused; prompt has one uncached token after the shared full blocks; final physical tail blocks are still allocated/freed",
        "timing": "one interval around all request workflows; includes caller token-count updates, Python loops/output collection, manager calls, native work, conversions, and intermediate destruction",
        "exclusions": "manager/pool construction, prepared future token hashes, warm-prefix seeding, cold cache reset, state/output validation, and final output destruction",
        "gc": "cyclic collection disabled per sample and restored; normal reference counting remains active",
        "normalization": "elapsed time divided by complete request workflows, not token count or individual pool calls",
        "uncertainty": "Q1-Q3 trial variability, not confidence intervals",
    }
    (args.output / "environment.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )
    lookup = {}
    for row in summaries:
        lookup.setdefault((row["operation"], row["prompt_blocks"]), {})[
            row["backend"]
        ] = row["median_ns_per_request_workflow"]
    print(
        f"Saved {len(rows)} raw rows and {len(summaries)} workflow summaries to {args.output}"
    )
    for (operation, blocks), values in sorted(lookup.items()):
        print(
            f"{operation:20} blocks={blocks:3}: Python/Rust {values['python'] / values['rust']:.3f}x"
        )
    print("These are CPU source-harness workflows, not inference speedups.")


if __name__ == "__main__":
    main()
