"""Limited CPU source harness for environments that cannot import full vLLM.

The allocator, free queue, pool, coordinator, cache specs and manager definitions
are compiled unchanged from the checked-out vLLM source. Only imports/package
initializers are bypassed. Lightweight prehashed requests and a dtype placeholder
are inputs: this harness does not test request hashing, tensors, CUDA, model
execution, the normal vLLM import path, or inference performance.

Use only in a dedicated test/benchmark process. Synthetic package entries in
sys.modules intentionally prevent heavyweight vLLM initialization.
"""

import ast
import copy
import hashlib
import importlib
import itertools
import logging
import math
import os
import sys
import types
from abc import ABC, abstractmethod
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any, Literal, NewType, TypeAlias, overload


ROOT = Path(__file__).resolve().parents[1]
VLLM_SOURCE = ROOT / "vllm" / "vllm"
LOADED_SOURCE_SHA256 = {}
_ENVIRONMENT = None


def _unavailable(*args, **kwargs):
    raise RuntimeError("This dependency is outside the limited CPU source harness")


def _dtype_size(dtype):
    return 4


def _package(name, path):
    module = types.ModuleType(name)
    module.__path__ = [str(path)]
    sys.modules[name] = module
    return module


def _defined_names(node):
    if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
        return {node.name}
    if isinstance(node, ast.Assign):
        return {target.id for target in node.targets if isinstance(target, ast.Name)}
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return {node.target.id}
    return set()


def _load_definitions(name, relative, namespace, selected=None):
    path = VLLM_SOURCE / relative
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    definitions = []
    for node in tree.body:
        names = _defined_names(node)
        if names and (selected is None or names.intersection(selected)):
            definitions.append(node)
    future = ast.ImportFrom(
        module="__future__", names=[ast.alias(name="annotations")], level=0
    )
    code = ast.fix_missing_locations(
        ast.Module(body=[future, *definitions], type_ignores=[])
    )
    module = types.ModuleType(name)
    module.__dict__.update(namespace)
    module.__dict__.update({"__name__": name, "__file__": str(path)})
    sys.modules[name] = module
    exec(compile(code, str(path), "exec"), module.__dict__)
    logger = module.__dict__.get("logger")
    if isinstance(logger, logging.Logger):
        logger.addHandler(logging.NullHandler())
        logger.propagate = False
        logger.setLevel(logging.CRITICAL)
    LOADED_SOURCE_SHA256[relative.as_posix()] = hashlib.sha256(
        path.read_bytes()
    ).hexdigest()
    return module


def _public(module):
    return {
        name: value for name, value in vars(module).items() if not name.startswith("__")
    }


class PrehashedRequest:
    """Minimal request input, deliberately not a replacement for vLLM Request."""

    def __init__(self, request_id, token_count, block_size, prefix=b"shared"):
        self.request_id = request_id
        self.num_tokens = token_count
        self.num_computed_tokens = 0
        self.num_preemptions = 0
        self.skip_reading_prefix_cache = False
        self.block_hashes = [
            hashlib.sha256(prefix + index.to_bytes(4, "big")).digest()
            for index in range(token_count // block_size)
        ]


def load_source_environment():
    """Load real CPU definitions once, without importing vLLM's initializer."""
    global _ENVIRONMENT
    if _ENVIRONMENT is not None:
        return _ENVIRONMENT

    for name, relative in [
        ("vllm", ""),
        ("vllm.v1", "v1"),
        ("vllm.v1.core", "v1/core"),
        ("vllm.v1.metrics", "v1/metrics"),
    ]:
        _package(name, VLLM_SOURCE / relative)

    envs = types.ModuleType("vllm.envs")
    envs.VLLM_KV_EVENTS_USE_INT_BLOCK_HASHES = False
    sys.modules["vllm.envs"] = envs
    logger_module = types.ModuleType("vllm.logger")
    logger_module.init_logger = logging.getLogger
    sys.modules["vllm.logger"] = logger_module
    metrics_module = types.ModuleType("vllm.v1.core.kv_cache_metrics")
    metrics_module.KVCacheMetricsCollector = object
    sys.modules[metrics_module.__name__] = metrics_module
    common = {
        "ABC": ABC,
        "abstractmethod": abstractmethod,
        "Callable": Callable,
        "Iterable": Iterable,
        "Iterator": Iterator,
        "Sequence": Sequence,
        "Any": Any,
        "Literal": Literal,
        "NewType": NewType,
        "TypeAlias": TypeAlias,
        "overload": overload,
        "dataclass": dataclass,
        "field": field,
        "fields": fields,
        "replace": replace,
        "defaultdict": defaultdict,
        "itertools": itertools,
        "copy": copy,
        "lcm": math.lcm,
        "prod": math.prod,
        "envs": envs,
        "os": os,
        "init_logger": logging.getLogger,
        "logger": logging.getLogger("kv_source_harness"),
        "torch": types.SimpleNamespace(dtype=object, float32="float32"),
        "get_dtype_size": _dtype_size,
        "VllmConfig": object,
        "Request": PrehashedRequest,
        "KVCacheMetricsCollector": object,
        "KVCacheEvent": object,
        "MEDIUM_GPU": "GPU",
        "AllBlocksCleared": _unavailable,
        "BlockRemoved": _unavailable,
        "BlockStored": _unavailable,
        "generate_block_hash_extra_keys": _unavailable,
    }
    math_utils = _load_definitions(
        "vllm.utils.math_utils", Path("utils/math_utils.py"), common, {"cdiv"}
    )
    common["cdiv"] = math_utils.cdiv
    utils = _load_definitions(
        "vllm.v1.core.kv_cache_utils",
        Path("v1/core/kv_cache_utils.py"),
        common,
        {
            "BlockHash",
            "BlockHashWithGroupId",
            "ExternalBlockHash",
            "make_block_hash_with_group_id",
            "get_block_hash",
            "get_group_id",
            "maybe_convert_block_hash",
            "KVCacheBlock",
            "FreeKVCacheBlockQueue",
            "BlockHashListWithBlockSize",
            "BlockHashList",
        },
    )
    namespace = {**common, **_public(utils)}
    interface = _load_definitions(
        "vllm.v1.kv_cache_interface", Path("v1/kv_cache_interface.py"), namespace
    )
    namespace.update(_public(interface))
    pool = _load_definitions(
        "vllm.v1.core.block_pool",
        Path("v1/core/block_pool.py"),
        namespace,
        {"BlockHashToBlockMap", "BlockPool"},
    )
    namespace.update(_public(pool))
    single = _load_definitions(
        "vllm.v1.core.single_type_kv_cache_manager",
        Path("v1/core/single_type_kv_cache_manager.py"),
        namespace,
    )
    namespace.update(_public(single))
    coordinator = _load_definitions(
        "vllm.v1.core.kv_cache_coordinator",
        Path("v1/core/kv_cache_coordinator.py"),
        namespace,
    )
    namespace.update(_public(coordinator))
    stats = _load_definitions(
        "vllm.v1.metrics.stats",
        Path("v1/metrics/stats.py"),
        namespace,
        {"BaseCacheStats", "PrefixCacheStats"},
    )
    namespace.update(_public(stats))
    manager = _load_definitions(
        "vllm.v1.core.kv_cache_manager",
        Path("v1/core/kv_cache_manager.py"),
        namespace,
        {"KVCacheBlocks", "KVCacheManager"},
    )
    _ENVIRONMENT = types.SimpleNamespace(
        utils=utils,
        interface=interface,
        pool=pool,
        single=single,
        coordinator=coordinator,
        manager=manager,
    )
    return _ENVIRONMENT


def load_rust_adapter():
    load_source_environment()
    module = importlib.import_module("vllm.v1.core.rust_block_pool")
    path = Path(module.__file__)
    LOADED_SOURCE_SHA256["v1/core/rust_block_pool.py"] = hashlib.sha256(
        path.read_bytes()
    ).hexdigest()
    return module


def full_attention_config(num_blocks=33, block_size=4):
    env = load_source_environment()
    spec = env.interface.FullAttentionSpec(
        block_size=block_size, num_kv_heads=1, head_size=1, dtype="float32"
    )
    return env.interface.KVCacheConfig(
        num_blocks=num_blocks,
        kv_cache_tensors=[],
        kv_cache_groups=[env.interface.KVCacheGroupSpec(["layer"], spec)],
    )


def pool_snapshot(pool):
    """Observable state; do not use this diagnostic inside timed operations."""
    hashes = [block.block_hash for block in pool.blocks]
    first_by_key = []
    for key in sorted({key for key in hashes if key is not None}):
        block = pool.cached_block_hash_to_block.get_one_block(key)
        first_by_key.append((key, None if block is None else block.block_id))
    cache_entries = []
    for key, value in sorted(pool.cached_block_hash_to_block._cache.items()):
        if isinstance(value, dict):
            cache_entries.append((key, tuple(value), True))
        else:
            cache_entries.append((key, (value.block_id,), False))
    links = []
    for block in pool.blocks:
        previous = block.prev_free_block
        following = block.next_free_block
        links.append(
            (
                None if previous is None else previous.block_id,
                None if following is None else following.block_id,
            )
        )
    return {
        "free_ids": [
            block.block_id for block in pool.free_block_queue.get_all_free_blocks()
        ],
        "counts": [block.ref_cnt for block in pool.blocks],
        "hashes": hashes,
        "null": [block.is_null for block in pool.blocks],
        "free_count": pool.get_num_free_blocks(),
        "usage": pool.get_usage(),
        "cache_count": len(pool.cached_block_hash_to_block),
        "cache_first": first_by_key,
        "cache_entries": cache_entries,
        "links": links,
    }


def load_original_test_functions(relative, names, replacements=None):
    """Compile selected original test bodies without their heavyweight imports."""
    env = load_source_environment()
    namespace = {**_public(env.utils), **_public(env.pool)}
    try:
        import pytest

        namespace["pytest"] = pytest
    except ImportError:
        pass
    if replacements:
        namespace.update(replacements)
    source_path = ROOT / "vllm" / relative
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(source_path))
    functions = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            if node.decorator_list:
                raise ValueError(
                    "Only undecorated, fixture-free source tests are loaded"
                )
            functions.append(node)
    if {node.name for node in functions} != set(names):
        raise ValueError("A requested original source test was not found")
    exec(
        compile(
            ast.fix_missing_locations(ast.Module(body=functions, type_ignores=[])),
            str(source_path),
            "exec",
        ),
        namespace,
    )
    return {name: namespace[name] for name in names}
