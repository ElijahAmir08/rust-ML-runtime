"""Run one real, offline vLLM inference A/B benchmark process.

Run Python and Rust in separate invocations with identical arguments. Pass the
Python outputs.json to the Rust run with --compare-to. This is an in-process
engine experiment so the actual pool class can be verified. No model download,
CPU-source harness, simulated model, or automatic GPU-idle estimate is used.
"""

import argparse
import csv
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

from benchmark_pool import checkout_metadata, extension_artifact


ROOT = Path(__file__).resolve().parents[1]


def digest_json(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def fixture(tokenizer, lengths, requests):
    """Prepare valid, exactly sized token inputs before measured generation."""
    base = tokenizer.encode(
        "Explain how a runtime manages memory and schedules requests. ",
        add_special_tokens=False,
    )
    if not base:
        raise RuntimeError("Tokenizer produced an empty base fixture")
    result = {}
    for length in lengths:
        prompts = []
        for index in range(requests):
            suffix = tokenizer.encode(
                f" Request number {index}.", add_special_tokens=False
            )
            tokens = (base * ((length // len(base)) + 1))[:length]
            suffix = suffix[-min(len(suffix), max(1, length // 4)) :]
            tokens[-len(suffix) :] = suffix
            assert len(tokens) == length
            prompts.append({"prompt_token_ids": tokens})
        result[str(length)] = prompts
    return result


def output_tokens(outputs):
    return [list(output.outputs[0].token_ids) for output in outputs]


def verify_pool(llm, backend):
    from vllm.v1.core.block_pool import BlockPool

    try:
        scheduler = llm.llm_engine.engine_core.engine_core.scheduler
        pool = scheduler.kv_cache_manager.block_pool
    except AttributeError as error:
        raise RuntimeError(
            "Cannot inspect the engine pool; this driver requires an in-process EngineCore"
        ) from error
    name = f"{type(pool).__module__}.{type(pool).__name__}"
    if backend == "rust":
        from _rust_kv_cache import NativeBlockPool
        from vllm.v1.core.rust_block_pool import RustBlockPool

        if type(pool) is not RustBlockPool or not isinstance(
            pool._native, NativeBlockPool
        ):
            raise RuntimeError(
                f"Rust was requested but the actual pool/native owner is not the Rust implementation: {name}"
            )
    if backend == "python" and type(pool) is not BlockPool:
        raise RuntimeError(f"Python was requested but the actual pool is {name}")
    return scheduler, pool, name


def reset_cache_if_needed(llm, cache_state):
    if cache_state == "cold" and not llm.reset_prefix_cache():
        raise RuntimeError(
            "Prefix cache could not be reset before the cold-cache trial"
        )


def profile_generation(torch, llm, scheduler, pool, prompts, sampling, output):
    """Separate instrumented run; its timings are not performance-trial data."""
    replacements = []

    def add_range(instance, name, label):
        original = getattr(instance, name)

        def wrapped(*args, **kwargs):
            with torch.profiler.record_function(label):
                return original(*args, **kwargs)

        setattr(instance, name, wrapped)
        replacements.append((instance, name, original))

    add_range(scheduler, "schedule", "kv_study:scheduler")
    add_range(scheduler.kv_cache_manager, "allocate_slots", "kv_study:allocate_slots")
    add_range(
        scheduler.kv_cache_manager,
        "get_computed_blocks",
        "kv_study:get_computed_blocks",
    )
    add_range(scheduler.kv_cache_manager, "free", "kv_study:free_request_blocks")
    for name in (
        "get_new_blocks",
        "free_blocks",
        "touch",
        "get_cached_block",
        "cache_full_blocks",
    ):
        add_range(pool, name, f"kv_study:pool:{name}")
    if hasattr(pool, "find_cached_prefix"):
        add_range(pool, "find_cached_prefix", "kv_study:pool:find_cached_prefix")
    activities = [
        torch.profiler.ProfilerActivity.CPU,
        torch.profiler.ProfilerActivity.CUDA,
    ]
    try:
        torch.cuda.synchronize()
        with torch.profiler.profile(
            activities=activities, record_shapes=False, with_stack=False
        ) as profiler:
            with torch.profiler.record_function("kv_study:offline_generation_batch"):
                llm.generate(prompts, sampling, use_tqdm=False)
                torch.cuda.synchronize()
        profiler.export_chrome_trace(str(output))
        ranges = []
        for item in profiler.key_averages():
            if item.key.startswith("kv_study:"):
                ranges.append(
                    {
                        "range": item.key,
                        "count": item.count,
                        "inclusive_cpu_us": item.cpu_time_total,
                        "self_cpu_us": item.self_cpu_time_total,
                    }
                )
        return ranges
    finally:
        for instance, name, original in reversed(replacements):
            setattr(instance, name, original)


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=["python", "rust"], required=True)
    parser.add_argument(
        "--model",
        type=Path,
        required=True,
        help="Existing local model directory; downloads are disabled",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--compare-to", type=Path, help="Python baseline outputs.json")
    parser.add_argument("--prompt-lengths", type=int, nargs="+", default=[16, 512])
    parser.add_argument("--requests", type=int, default=16)
    parser.add_argument("--output-tokens", type=int, default=32)
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--seed", type=int, default=263)
    parser.add_argument("--max-model-len", type=int, default=2048)
    parser.add_argument("--tensor-parallel-size", type=int, default=1)
    parser.add_argument("--gpu-memory-utilization", type=float, default=0.8)
    parser.add_argument(
        "--num-gpu-blocks-override",
        type=int,
        help="Optional fixed block-pool capacity for a controlled comparison",
    )
    parser.add_argument(
        "--attention-backend", help="Optional explicit vLLM backend, e.g. TRITON_ATTN"
    )
    parser.add_argument(
        "--prefix-caching", action=argparse.BooleanOptionalAction, default=True
    )
    parser.add_argument("--cache-state", choices=["cold", "warm"], default="cold")
    parser.add_argument("--eager", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument(
        "--profile",
        action="store_true",
        help="Export a separate instrumented CPU/CUDA timeline for each prompt length",
    )
    args = parser.parse_args()
    if not args.model.is_dir():
        parser.error("--model must be an existing local directory")
    if args.output.exists():
        parser.error(
            "Choose a new output directory; prior results will not be overwritten"
        )
    if (
        args.requests < 1
        or args.output_tokens < 1
        or args.warmups < 1
        or args.trials < 3
    ):
        parser.error(
            "Use positive request/output/warmup counts and at least three trials"
        )
    if not args.prompt_lengths or any(
        length < 4 or length + args.output_tokens > args.max_model_len
        for length in args.prompt_lengths
    ):
        parser.error(
            "Each prompt must be at least four tokens and fit max-model-len with the output"
        )
    if args.tensor_parallel_size < 1 or not 0 < args.gpu_memory_utilization < 1:
        parser.error("Invalid tensor parallelism or GPU memory utilization")
    if args.num_gpu_blocks_override is not None and args.num_gpu_blocks_override < 2:
        parser.error("A fixed pool must include a null block and a usable block")

    os.environ["VLLM_KV_CACHE_BACKEND"] = args.backend
    os.environ["VLLM_ENABLE_V1_MULTIPROCESSING"] = "0"
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["VLLM_NO_USAGE_STATS"] = "1"
    os.environ["DO_NOT_TRACK"] = "1"
    artifact = extension_artifact() if args.backend == "rust" else None
    if artifact is not None and artifact["native_api_version"] != 2:
        raise RuntimeError("Rebuild the V2 release extension before inference")
    sys.path.insert(0, str(ROOT / "vllm"))
    import torch

    if not torch.cuda.is_available():
        raise SystemExit(
            "A working CUDA/PyTorch/vLLM environment is required; no inference was run"
        )
    from vllm import LLM, SamplingParams

    model = args.model.resolve()
    llm = LLM(
        model=str(model),
        dtype="float16",
        seed=args.seed,
        tensor_parallel_size=args.tensor_parallel_size,
        gpu_memory_utilization=args.gpu_memory_utilization,
        max_model_len=args.max_model_len,
        max_num_seqs=args.requests,
        enable_prefix_caching=args.prefix_caching,
        enforce_eager=args.eager,
        disable_log_stats=True,
        attention_backend=args.attention_backend,
        num_gpu_blocks_override=args.num_gpu_blocks_override,
    )
    scheduler, pool, pool_class = verify_pool(llm, args.backend)
    inputs = fixture(
        llm.get_tokenizer(), sorted(set(args.prompt_lengths)), args.requests
    )
    sampling = SamplingParams(
        temperature=0, max_tokens=args.output_tokens, ignore_eos=True, seed=args.seed
    )
    configuration = {
        "model": str(model),
        "dtype": "float16",
        "attention_backend": args.attention_backend,
        "num_gpu_blocks_override": args.num_gpu_blocks_override,
        "actual_pool_blocks": pool.num_gpu_blocks,
        "seed": args.seed,
        "tensor_parallel_size": args.tensor_parallel_size,
        "gpu_memory_utilization": args.gpu_memory_utilization,
        "max_model_len": args.max_model_len,
        "requests": args.requests,
        "output_tokens": args.output_tokens,
        "prefix_caching": args.prefix_caching,
        "temperature": 0,
        "ignore_eos": True,
        "warmups": args.warmups,
        "trials": args.trials,
        "cache_state": args.cache_state,
        "enforce_eager": args.eager,
        "engine_multiprocessing": False,
        "input_sha256": digest_json(inputs),
    }
    baseline = None
    if args.compare_to:
        baseline = json.loads(args.compare_to.read_text(encoding="utf-8"))
        if baseline["configuration"] != configuration:
            raise RuntimeError("Baseline configuration or prepared token inputs differ")
        if baseline["backend"] != "python":
            raise RuntimeError("--compare-to must identify a Python baseline")
    records = []
    outputs_by_length = {}
    randomizer = random.Random(args.seed)
    lengths = list(inputs)
    randomizer.shuffle(lengths)
    for length in lengths:
        expected = None
        for trial in range(-args.warmups, args.trials):
            reset_cache_if_needed(llm, args.cache_state)
            torch.cuda.synchronize()
            started = perf_counter_ns()
            outputs = llm.generate(inputs[length], sampling, use_tqdm=False)
            torch.cuda.synchronize()
            elapsed = perf_counter_ns() - started
            tokens = output_tokens(outputs)
            if len(tokens) != args.requests or any(
                len(item) != args.output_tokens for item in tokens
            ):
                raise RuntimeError(
                    "Generation returned an unexpected request/token count"
                )
            if expected is None:
                expected = tokens
            elif tokens != expected:
                raise RuntimeError(
                    "Greedy output token IDs changed across trials; equivalence requires investigation"
                )
            if (
                baseline is not None
                and tokens != baseline["token_ids_by_prompt_length"][length]
            ):
                raise RuntimeError(
                    "Python and Rust generated different token IDs; performance comparison is invalid"
                )
            seconds = elapsed / 1e9
            records.append(
                {
                    "backend": args.backend,
                    "prompt_tokens": int(length),
                    "phase": "warmup" if trial < 0 else "measured",
                    "trial": trial,
                    "requests": args.requests,
                    "generated_tokens": sum(len(item) for item in tokens),
                    "batch_elapsed_ns": elapsed,
                    "batch_latency_ms": elapsed / 1e6,
                    "requests_per_second": args.requests / seconds,
                    "output_tokens_per_second": sum(len(item) for item in tokens)
                    / seconds,
                    "output_sha256": digest_json(tokens),
                }
            )
        outputs_by_length[length] = expected
        if pool.get_num_free_blocks() != pool.num_gpu_blocks - 1:
            raise RuntimeError("Finished batch left non-null blocks allocated")

    args.output.mkdir(parents=True)
    profile_ranges = {}
    if args.profile:
        for length in sorted(inputs):
            reset_cache_if_needed(llm, args.cache_state)
            profile_ranges[length] = profile_generation(
                torch,
                llm,
                scheduler,
                pool,
                inputs[length],
                sampling,
                args.output / f"trace-{args.backend}-prompt-{length}.json",
            )
    summaries = []
    for length in sorted(inputs, key=int):
        trials = [
            row
            for row in records
            if row["phase"] == "measured" and row["prompt_tokens"] == int(length)
        ]
        latency = [row["batch_latency_ms"] for row in trials]
        q1, _, q3 = statistics.quantiles(latency, n=4, method="inclusive")
        summaries.append(
            {
                "backend": args.backend,
                "prompt_tokens": int(length),
                "trials": len(trials),
                "median_batch_latency_ms": statistics.median(latency),
                "q1_batch_latency_ms": q1,
                "q3_batch_latency_ms": q3,
                "median_requests_per_second": statistics.median(
                    [row["requests_per_second"] for row in trials]
                ),
                "median_output_tokens_per_second": statistics.median(
                    [row["output_tokens_per_second"] for row in trials]
                ),
            }
        )
    write_csv(args.output / "raw.csv", records)
    write_csv(args.output / "summary.csv", summaries)
    result = {
        "backend": args.backend,
        "configuration": configuration,
        "token_ids_by_prompt_length": outputs_by_length,
        "cross_backend_equivalence": "passed exact token-ID comparison"
        if baseline
        else "not checked; use --compare-to in the other backend run",
    }
    (args.output / "outputs.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    model_files = {}
    for name in (
        "config.json",
        "generation_config.json",
        "tokenizer_config.json",
        "model.safetensors.index.json",
    ):
        path = model / name
        if path.is_file():
            model_files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    source_paths = [
        Path(__file__),
        ROOT / "rust_kv_cache/benchmark_pool.py",
        ROOT / "vllm/vllm/v1/kv_cache_interface.py",
        ROOT / "vllm/vllm/envs.py",
    ]
    for name in ("Cargo.toml", "Cargo.lock", "pyproject.toml"):
        source_paths.append(ROOT / "rust_kv_cache" / name)
    for name in (
        "rust_block_pool.py",
        "rust_kv_attestation.py",
        "block_pool.py",
        "kv_cache_utils.py",
        "kv_cache_coordinator.py",
        "single_type_kv_cache_manager.py",
        "kv_cache_manager.py",
    ):
        source_paths.append(ROOT / "vllm/vllm/v1/core" / name)
    source_paths.append(ROOT / "vllm/vllm/v1/core/sched/scheduler.py")
    source_paths.extend((ROOT / "rust_kv_cache/src").glob("*.rs"))
    sources = {}
    for path in source_paths:
        sources[str(path.relative_to(ROOT)).replace("\\", "/")] = hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
    environment = {
        **checkout_metadata(),
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "python": sys.version,
        "platform": platform.platform(),
        "torch": torch.__version__,
        "cuda": torch.version.cuda,
        "gpu_names": [
            torch.cuda.get_device_name(index)
            for index in range(torch.cuda.device_count())
        ],
        "gpu_memory_bytes": [
            torch.cuda.get_device_properties(index).total_memory
            for index in range(torch.cuda.device_count())
        ],
        "gpu_compute_capabilities": [
            list(torch.cuda.get_device_capability(index))
            for index in range(torch.cuda.device_count())
        ],
        "actual_pool_class": pool_class,
        "configuration": configuration,
        "pool_blocks": pool.num_gpu_blocks,
        "arguments": {
            **vars(args),
            "model": str(args.model),
            "output": str(args.output),
            "compare_to": str(args.compare_to) if args.compare_to else None,
        },
        "model_metadata_sha256": model_files,
        "source_sha256": sources,
        "scope": "real offline vLLM inference; in-process EngineCore; pretokenized synthetic shared-prefix input batches",
        "timing": "LLM.generate plus final CUDA synchronization; excludes model initialization, fixture tokenization, warmups, cache reset, validation, and profiling",
        "profile_ranges": profile_ranges,
        "profile_caveat": "Separate instrumented runs only; CPU ranges are inclusive and nested, so do not add them. Inspect CPU/CUDA timelines for overlap. Distributed worker GPU trace coverage must be verified.",
        "not_measured": [
            "TTFT",
            "inter-token latency",
            "HTTP serving latency",
            "GPU idle fraction",
        ],
        "uncertainty": "Q1-Q3 trial variability, not confidence intervals",
    }
    if args.backend == "rust":
        environment.update(artifact)
    (args.output / "environment.json").write_text(
        json.dumps(environment, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Verified pool: {pool_class}")
    print(result["cross_backend_equivalence"])
    print(f"Saved real inference results to {args.output}")
    print(
        "No TTFT, inter-token latency, or GPU idle percentage is inferred from batch timings."
    )


if __name__ == "__main__":
    main()
