# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: Copyright contributors to the vLLM project
"""Rust backend tests for a normal vLLM Python environment.

These use actual vLLM imports and Request hashing, not the optional standalone
CPU source harness in the parent class project. They require the Rust extension.
"""

import pytest
import torch

from vllm import envs
from vllm.sampling_params import SamplingParams
from vllm.utils.hashing import sha256
from vllm.v1.core.block_pool import BlockPool
from vllm.v1.core.kv_cache_manager import KVCacheManager
from vllm.v1.core.kv_cache_utils import get_request_block_hasher, init_none_hash
from vllm.v1.core.rust_block_pool import RustBlockPool
from vllm.v1.kv_cache_interface import (
    FullAttentionSpec,
    KVCacheConfig,
    KVCacheGroupSpec,
)
from vllm.v1.request import Request

pytest.importorskip("_rust_kv_cache", reason="Build the optional Rust KV backend first")

pytestmark = pytest.mark.cpu_test


def make_config():
    return KVCacheConfig(
        num_blocks=33,
        kv_cache_tensors=[],
        kv_cache_groups=[
            KVCacheGroupSpec(
                ["layer"],
                FullAttentionSpec(
                    block_size=4, num_kv_heads=1, head_size=1, dtype=torch.float32
                ),
            )
        ],
    )


def make_request(request_id, count):
    sampling_params = SamplingParams(max_tokens=8)
    sampling_params.update_from_generation_config({}, eos_token_id=100)
    return Request(
        request_id=request_id,
        prompt_token_ids=list(range(count)),
        sampling_params=sampling_params,
        pooling_params=None,
        block_hasher=get_request_block_hasher(4, sha256),
    )


def snapshot(manager):
    pool = manager.block_pool
    return (
        [block.block_id for block in pool.free_block_queue.get_all_free_blocks()],
        [block.ref_cnt for block in pool.blocks],
        [block.block_hash for block in pool.blocks],
        pool.get_num_free_blocks(),
        len(pool.cached_block_hash_to_block),
    )


@pytest.mark.parametrize("enable_caching", [False, True])
def test_manager_allocate_free_matches_python(monkeypatch, enable_caching):
    init_none_hash(sha256)
    managers = []
    for backend in ("python", "rust"):
        monkeypatch.setenv("VLLM_KV_CACHE_BACKEND", backend)
        managers.append(KVCacheManager(make_config(), 128, 4, enable_caching))
    assert type(managers[0].block_pool) is BlockPool
    assert type(managers[1].block_pool) is RustBlockPool
    for step in range(12):
        request = make_request(str(step), 12)
        for manager in managers:
            blocks = manager.allocate_slots(request, 12)
            assert blocks is not None
            for block in blocks.blocks[0]:
                assert block is manager.block_pool.blocks[block.block_id]
        assert snapshot(managers[0]) == snapshot(managers[1])
        for manager in managers:
            manager.free(request)
        assert snapshot(managers[0]) == snapshot(managers[1])


def test_prefix_sharing_and_recomputation_match_python(monkeypatch):
    init_none_hash(sha256)
    managers = []
    for backend in ("python", "rust"):
        monkeypatch.setenv("VLLM_KV_CACHE_BACKEND", backend)
        managers.append(KVCacheManager(make_config(), 128, 4))
    first = make_request("first", 12)
    second = make_request("second", 12)
    for manager in managers:
        manager.allocate_slots(first, 12)
        hits, tokens = manager.get_computed_blocks(second)
        assert tokens == 8  # Full-prompt hits still require the last token.
        assert (
            manager.allocate_slots(
                second, 4, num_new_computed_tokens=tokens, new_computed_blocks=hits
            )
            is not None
        )
        assert manager.get_num_common_prefix_blocks("first") == [2]
    assert snapshot(managers[0]) == snapshot(managers[1])
    for request in (first, second):
        for manager in managers:
            manager.free(request)
        assert snapshot(managers[0]) == snapshot(managers[1])


def test_compound_prefix_lookup_stops_at_missing_hash(monkeypatch):
    init_none_hash(sha256)
    for backend in ("python", "rust"):
        monkeypatch.setenv("VLLM_KV_CACHE_BACKEND", backend)
        manager = KVCacheManager(make_config(), 128, 4)
        manager.allocate_slots(make_request("first", 20), 20)
        manager.block_pool.evict_blocks({2})
        hits, tokens = manager.get_computed_blocks(make_request("second", 20))
        assert tokens == 4
        assert hits.get_block_ids() == ([1],)


@pytest.mark.parametrize(
    "flags",
    [
        {"use_eagle": True},
        {"dcp_world_size": 2},
        {"pcp_world_size": 2},
        {"enable_kv_cache_events": True},
    ],
)
def test_unsupported_rust_settings_fail_before_use(monkeypatch, flags):
    monkeypatch.setenv("VLLM_KV_CACHE_BACKEND", "rust")
    with pytest.raises(ValueError):
        KVCacheManager(make_config(), 128, 4, **flags)


def test_default_backend_is_original_python(monkeypatch):
    monkeypatch.delenv("VLLM_KV_CACHE_BACKEND", raising=False)
    manager = KVCacheManager(make_config(), 128, 4)
    assert type(manager.block_pool) is BlockPool


def test_backend_flag_is_registered_and_validated(monkeypatch):
    assert "VLLM_KV_CACHE_BACKEND" in envs.environment_variables
    getter = envs.environment_variables["VLLM_KV_CACHE_BACKEND"]
    monkeypatch.delenv("VLLM_KV_CACHE_BACKEND", raising=False)
    assert getter() == "python"
    monkeypatch.setenv("VLLM_KV_CACHE_BACKEND", "rust")
    assert getter() == "rust"
    monkeypatch.setenv("VLLM_KV_CACHE_BACKEND", "invalid")
    with pytest.raises(ValueError):
        getter()
