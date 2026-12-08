# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: Copyright contributors to the vLLM project
"""Opt-in startup evidence from the process that constructs the actual pool.

No per-request instrumentation or metrics schema changes are required. The
comparison helper gives each server run a separate attestation directory.
"""

import hashlib
import importlib.machinery
import json
import os
import sys
import uuid
from pathlib import Path


def read_git_head(root):
    """Read a checkout/worktree revision without requiring a Git executable."""
    try:
        git_dir = Path(root) / ".git"
        if git_dir.is_file():
            pointer = git_dir.read_text(encoding="utf-8").strip()
            if not pointer.startswith("gitdir: "):
                return None
            git_dir = (Path(root) / pointer[8:]).resolve()
        common = git_dir
        if (git_dir / "commondir").is_file():
            common = (git_dir / (git_dir / "commondir").read_text().strip()).resolve()
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head if len(head) == 40 else None
        ref = head[5:]
        for directory in (git_dir, common):
            if (directory / ref).is_file():
                return (directory / ref).read_text(encoding="utf-8").strip()
        for directory in (git_dir, common):
            packed = directory / "packed-refs"
            if packed.is_file():
                for line in packed.read_text(encoding="utf-8").splitlines():
                    if line.endswith(" " + ref):
                        return line.split(" ", 1)[0]
    except OSError:
        pass
    return None


def native_metadata():
    import _rust_kv_cache

    binaries = {}
    for name, module in tuple(sys.modules.items()):
        if name != "_rust_kv_cache" and not name.startswith("_rust_kv_cache."):
            continue
        location = getattr(module, "__file__", None)
        if location is None or not any(
            location.endswith(suffix)
            for suffix in importlib.machinery.EXTENSION_SUFFIXES
        ):
            continue
        if getattr(module, "NativeBlockPool", None) is _rust_kv_cache.NativeBlockPool:
            binaries[Path(location).resolve()] = module
    if len(binaries) != 1:
        raise RuntimeError("Cannot identify the loaded Rust KV native binary")
    binary, module = next(iter(binaries.items()))
    return {
        "extension": str(binary),
        "extension_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "build_profile": module.BUILD_PROFILE,
        "native_api_version": module.API_VERSION,
        "native_version": module.__version__,
    }


def pool_metadata(pool, backend):
    import vllm
    from vllm.v1.core.block_pool import BlockPool

    if backend == "python":
        if type(pool) is not BlockPool:
            raise RuntimeError("Python was requested but the original pool is absent")
    elif backend == "rust":
        from vllm.v1.core.rust_block_pool import RustBlockPool

        if type(pool) is not RustBlockPool:
            raise RuntimeError("Rust was requested but the Rust pool is absent")
    else:
        raise ValueError("Backend must be python or rust")

    vllm_root = Path(__file__).resolve().parents[3]
    source = getattr(vllm, "__file__", None)
    runtime_paths = [
        "vllm/envs.py",
        "vllm/v1/kv_cache_interface.py",
        "vllm/v1/core/block_pool.py",
        "vllm/v1/core/kv_cache_manager.py",
        "vllm/v1/core/kv_cache_utils.py",
        "vllm/v1/core/kv_cache_coordinator.py",
        "vllm/v1/core/single_type_kv_cache_manager.py",
        "vllm/v1/core/rust_block_pool.py",
        "vllm/v1/core/rust_kv_attestation.py",
        "vllm/v1/core/sched/scheduler.py",
    ]
    result = {
        "attestation_format": 1,
        "backend": backend,
        "pool_class": f"{type(pool).__module__}.{type(pool).__name__}",
        "pid": os.getpid(),
        "python_executable": sys.executable,
        "vllm_source": str(Path(source).resolve()) if source else None,
        "parent_commit": read_git_head(vllm_root.parent),
        "vllm_commit": read_git_head(vllm_root),
        "runtime_source_sha256": {
            "vllm/" + relative: hashlib.sha256(
                (vllm_root / relative).read_bytes()
            ).hexdigest()
            for relative in runtime_paths
        },
        "configuration": {
            "num_gpu_blocks": pool.num_gpu_blocks,
            "enable_caching": pool.enable_caching,
            "hash_block_size": pool.hash_block_size,
        },
    }
    if backend == "rust":
        from _rust_kv_cache import NativeBlockPool

        if type(pool._native) is not NativeBlockPool:
            raise RuntimeError("Rust pool has an unexpected native owner")
        result["native_owner_class"] = (
            f"{type(pool._native).__module__}.{type(pool._native).__name__}"
        )
        result.update(native_metadata())
    return result


def write_backend_attestation(pool, backend):
    """Write once at construction; inability to write is an explicit error."""
    destination = os.environ.get("VLLM_KV_CACHE_ATTESTATION_DIR")
    if not destination:
        return None
    directory = Path(destination)
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / f"pool-{os.getpid()}-{uuid.uuid4().hex}.json"
    with output.open("x", encoding="utf-8") as file:
        json.dump(pool_metadata(pool, backend), file, indent=2)
        file.write("\n")
    return output
