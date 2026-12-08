# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: Copyright contributors to the vLLM project
"""Rust backend tests for a normal vLLM Python environment.

These use actual vLLM imports and Request hashing, not the optional standalone
CPU source harness in the parent class project. They require the Rust extension.
"""

import json
import os
from pathlib import Path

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


@pytest.fixture(autouse=True)
def isolate_attestation_output(monkeypatch):
    # A user's server-output directory must not receive unrelated test records.
    monkeypatch.delenv("VLLM_KV_CACHE_ATTESTATION_DIR", raising=False)


def make_config(num_blocks=33):
    return KVCacheConfig(
        num_blocks=num_blocks,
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


def make_request(request_id, count, prompt_logprobs=None):
    sampling_params = SamplingParams(max_tokens=8, prompt_logprobs=prompt_logprobs)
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


@pytest.mark.parametrize("enable_caching", [False, True])
def test_real_request_decode_hashes_cross_block_boundaries(monkeypatch, enable_caching):
    """Exercise actual Request token appends and hash updates, not fixtures."""
    init_none_hash(sha256)
    managers = []
    requests = []
    for backend in ("python", "rust"):
        monkeypatch.setenv("VLLM_KV_CACHE_BACKEND", backend)
        managers.append(KVCacheManager(make_config(), 128, 4, enable_caching))
        requests.append(make_request("decode", 3))
    for manager, request in zip(managers, requests):
        assert manager.allocate_slots(request, 3) is not None
        request.num_computed_tokens = 3
    for token in range(8):
        for manager, request in zip(managers, requests):
            request.append_output_token_ids(100 + token)
            assert manager.allocate_slots(request, 1) is not None
            request.num_computed_tokens += 1
        assert requests[0].block_hashes == requests[1].block_hashes
        assert snapshot(managers[0]) == snapshot(managers[1])
    assert requests[0].num_tokens == 11
    assert len(requests[0].block_hashes) == 2
    for manager, request in zip(managers, requests):
        assert len(manager.get_block_ids(request.request_id)[0]) == 3
        manager.free(request)
    assert snapshot(managers[0]) == snapshot(managers[1])


def test_free_cached_prefix_hits_are_reserved_before_new_allocation(monkeypatch):
    init_none_hash(sha256)
    for backend in ("python", "rust"):
        monkeypatch.setenv("VLLM_KV_CACHE_BACKEND", backend)
        manager = KVCacheManager(make_config(num_blocks=3), 128, 4)
        first = make_request("first", 8)
        assert manager.allocate_slots(first, 8) is not None
        manager.free(first)
        before = snapshot(manager)
        second = make_request("second", 12)
        hits, tokens = manager.get_computed_blocks(second)
        assert tokens == 8
        assert (
            manager.allocate_slots(
                second, 4, num_new_computed_tokens=tokens, new_computed_blocks=hits
            )
            is None
        )
        assert snapshot(manager) == before


def test_prompt_logprobs_request_skips_existing_prefix_cache(monkeypatch):
    init_none_hash(sha256)
    for backend in ("python", "rust"):
        monkeypatch.setenv("VLLM_KV_CACHE_BACKEND", backend)
        manager = KVCacheManager(make_config(), 128, 4)
        assert manager.allocate_slots(make_request("first", 12), 12) is not None
        second = make_request("logprobs", 12, prompt_logprobs=1)
        assert second.skip_reading_prefix_cache
        hits, tokens = manager.get_computed_blocks(second)
        assert tokens == 0
        assert hits is manager.empty_kv_cache_blocks


def test_lookahead_slots_are_not_cached_as_finalized_tokens(monkeypatch):
    init_none_hash(sha256)
    managers = []
    for backend in ("python", "rust"):
        monkeypatch.setenv("VLLM_KV_CACHE_BACKEND", backend)
        manager = KVCacheManager(make_config(), 128, 4)
        request = make_request("lookahead", 12)
        assert manager.allocate_slots(request, 12, num_lookahead_tokens=8) is not None
        blocks = manager.get_blocks(request.request_id).blocks[0]
        assert len(blocks) == 5
        assert all(block.block_hash is not None for block in blocks[:3])
        assert all(block.block_hash is None for block in blocks[3:])
        managers.append(manager)
    assert snapshot(managers[0]) == snapshot(managers[1])


def test_reset_only_succeeds_after_actual_requests_are_freed(monkeypatch):
    init_none_hash(sha256)
    managers = []
    for backend in ("python", "rust"):
        monkeypatch.setenv("VLLM_KV_CACHE_BACKEND", backend)
        manager = KVCacheManager(make_config(), 128, 4)
        request = make_request("reset", 12)
        assert manager.allocate_slots(request, 12) is not None
        before = snapshot(manager)
        assert manager.reset_prefix_cache() is False
        assert snapshot(manager) == before
        manager.free(request)
        assert manager.reset_prefix_cache() is True
        assert len(manager.block_pool.cached_block_hash_to_block) == 0
        managers.append(manager)
    assert snapshot(managers[0]) == snapshot(managers[1])


@pytest.mark.parametrize("backend", ["python", "rust"])
def test_actual_manager_records_selected_pool_attestation(
    monkeypatch, tmp_path, backend
):
    import vllm

    monkeypatch.setenv("VLLM_KV_CACHE_BACKEND", backend)
    monkeypatch.setenv("VLLM_KV_CACHE_ATTESTATION_DIR", str(tmp_path))
    manager = KVCacheManager(make_config(), 128, 4)
    files = list(tmp_path.glob("pool-*.json"))
    assert len(files) == 1
    proof = json.loads(files[0].read_text(encoding="utf-8"))
    assert proof["backend"] == backend
    assert proof["pid"] == os.getpid()
    assert (
        proof["pool_class"]
        == f"{type(manager.block_pool).__module__}.{type(manager.block_pool).__name__}"
    )
    assert Path(proof["vllm_source"]).resolve() == Path(vllm.__file__).resolve()
    assert proof["configuration"] == {
        "num_gpu_blocks": 33,
        "enable_caching": True,
        "hash_block_size": 4,
    }
    if backend == "rust":
        from _rust_kv_cache import NativeBlockPool

        assert type(manager.block_pool._native) is NativeBlockPool
        assert proof["native_owner_class"].endswith(".NativeBlockPool")
        assert proof["native_api_version"] == 2
        assert proof["build_profile"] == "release"
        assert Path(proof["extension"]).is_file()
        assert len(proof["extension_sha256"]) == 64
    else:
        assert "extension" not in proof
        assert "native_owner_class" not in proof
