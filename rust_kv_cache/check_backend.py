"""Check the real server environment before a Rust/Python comparison.

This uses normal vLLM imports and a small CPU manager allocation check. It does
not run a model or inspect a separately running server's pool. Use the same
Python executable and modified checkout as the workload server.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

from benchmark_pool import extension_artifact


ROOT = Path(__file__).resolve().parents[1]


def check_source(module_file):
    expected = ROOT / "vllm/vllm/__init__.py"
    if Path(module_file).resolve() != expected.resolve():
        raise RuntimeError(f"Wrong vLLM source imported: {module_file}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=["python", "rust"], required=True)
    parser.add_argument("--require-cuda", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output is not None and args.output.exists():
        parser.error("Choose a new output path; previous records are not overwritten")
    if not (3, 10) <= sys.version_info[:2] < (3, 14):
        parser.error("This vLLM checkout requires Python >=3.10,<3.14")

    os.environ["VLLM_KV_CACHE_BACKEND"] = args.backend
    # Do not force a source path here. An old installed wheel must fail this
    # check rather than passing while the vllm server still imports old code.
    import torch
    import vllm

    check_source(vllm.__file__)
    from vllm.sampling_params import SamplingParams
    from vllm.utils.hashing import sha256
    from vllm.v1.core.block_pool import BlockPool
    from vllm.v1.core.kv_cache_manager import KVCacheManager
    from vllm.v1.core.kv_cache_utils import get_request_block_hasher, init_none_hash
    from vllm.v1.kv_cache_interface import (
        FullAttentionSpec,
        KVCacheConfig,
        KVCacheGroupSpec,
    )
    from vllm.v1.request import Request

    cuda_available = torch.cuda.is_available()
    if args.require_cuda and not cuda_available:
        raise RuntimeError(
            "CUDA is unavailable; run this check on the allocated GPU node"
        )

    artifact = extension_artifact() if args.backend == "rust" else {}
    if args.backend == "rust":
        import _rust_kv_cache

        if getattr(_rust_kv_cache, "API_VERSION", None) != 2:
            raise RuntimeError(
                "Rebuild the V2 release extension: API_VERSION must be 2"
            )
    config = KVCacheConfig(
        num_blocks=33,
        kv_cache_tensors=[],
        kv_cache_groups=[
            KVCacheGroupSpec(
                ["backend-check"],
                FullAttentionSpec(
                    block_size=16, num_kv_heads=1, head_size=1, dtype=torch.float16
                ),
            )
        ],
    )
    manager = KVCacheManager(config, 128, 16, enable_caching=True, log_stats=True)
    pool = manager.block_pool
    if args.backend == "rust":
        from _rust_kv_cache import NativeBlockPool
        from vllm.v1.core.rust_block_pool import RustBlockPool

        if type(pool) is not RustBlockPool or not isinstance(
            pool._native, NativeBlockPool
        ):
            raise RuntimeError(
                "Rust was requested but the native pool was not selected"
            )
    elif type(pool) is not BlockPool:
        raise RuntimeError(
            "Python was requested but the original pool was not selected"
        )

    init_none_hash(sha256)
    requests = []
    for request_id in ("backend-check-first", "backend-check-shared"):
        sampling = SamplingParams(max_tokens=4)
        sampling.update_from_generation_config({}, eos_token_id=100)
        requests.append(
            Request(
                request_id=request_id,
                prompt_token_ids=list(range(33)),
                sampling_params=sampling,
                pooling_params=None,
                block_hasher=get_request_block_hasher(16, sha256),
            )
        )
    first, second = requests
    if manager.allocate_slots(first, 33) is None:
        raise RuntimeError("Initial allocation unexpectedly failed")
    computed, hit_tokens = manager.get_computed_blocks(second)
    if hit_tokens != 32:
        raise RuntimeError(f"Expected a 32-token prefix hit, got {hit_tokens}")
    if manager.allocate_slots(second, 1, hit_tokens, computed) is None:
        raise RuntimeError("Shared-prefix allocation unexpectedly failed")
    for blocks in computed.blocks:
        for block in blocks:
            if block is not pool.blocks[block.block_id] or block.ref_cnt != 2:
                raise RuntimeError("Block identity or shared reference count mismatch")
    manager.free(first)
    manager.free(second)
    if pool.get_num_free_blocks() != 32 or pool.get_usage() != 0:
        raise RuntimeError("Blocks were not fully released")

    from vllm.v1.core.rust_kv_attestation import pool_metadata

    proof = pool_metadata(pool, args.backend)

    source_files = [
        Path(__file__).resolve(),
        ROOT / "rust_kv_cache/src/lib.rs",
        ROOT / "rust_kv_cache/Cargo.toml",
        ROOT / "rust_kv_cache/Cargo.lock",
        ROOT / "rust_kv_cache/pyproject.toml",
        ROOT / "vllm/vllm/v1/core/block_pool.py",
        ROOT / "vllm/vllm/v1/core/kv_cache_manager.py",
        ROOT / "vllm/vllm/v1/core/kv_cache_utils.py",
        ROOT / "vllm/vllm/v1/core/kv_cache_coordinator.py",
        ROOT / "vllm/vllm/v1/core/single_type_kv_cache_manager.py",
        ROOT / "vllm/vllm/v1/core/rust_block_pool.py",
        ROOT / "vllm/vllm/v1/core/rust_kv_attestation.py",
        ROOT / "vllm/vllm/v1/core/sched/scheduler.py",
        ROOT / "vllm/vllm/v1/kv_cache_interface.py",
        ROOT / "vllm/vllm/envs.py",
    ]
    result = {
        "backend": args.backend,
        "status": "normal-import manager preflight passed",
        "python_executable": sys.executable,
        "python_version": sys.version,
        "vllm_source": str(Path(vllm.__file__).resolve()),
        "vllm_version": vllm.__version__,
        "pool_class": f"{type(pool).__module__}.{type(pool).__name__}",
        "torch": torch.__version__,
        "torch_cuda": torch.version.cuda,
        "cuda_available": cuda_available,
        "gpu_names": [
            torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())
        ]
        if cuda_available
        else [],
        "source_sha256": {
            path.relative_to(ROOT).as_posix(): hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in source_files
        },
        **artifact,
        "checks": [
            "source path",
            "selected pool",
            "allocation",
            "prefix sharing",
            "release",
        ],
        "scope": "CPU manager preflight only; no model execution or running-server inspection",
        **proof,
    }
    encoded = json.dumps(result, indent=2) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as file:
            file.write(encoded)
    print(encoded, end="")


if __name__ == "__main__":
    main()
