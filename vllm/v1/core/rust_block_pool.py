# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: Copyright contributors to the vLLM project
"""Experimental Rust-owned BlockPool bookkeeping for plain full attention.

The scheduler and single-type managers still own requests and GPU block tables.
Canonical Python block views expose Rust state without maintaining a second copy
of reference counts, hashes, or free-list membership.
"""

from collections.abc import Iterable, Sequence

from vllm.v1.core.block_pool import BlockPool
from vllm.v1.core.kv_cache_utils import (
    BlockHashListWithBlockSize,
    KVCacheBlock,
)
from vllm.v1.kv_cache_interface import FullAttentionSpec


class RustKVCacheBlock(KVCacheBlock):
    """A stable Python object whose mutable block metadata lives in Rust."""

    __slots__ = ("_pool", "_id")

    def __init__(self, pool, block_id: int):
        # Do not call the dataclass initializer: its field assignments would
        # overwrite the already initialized native pool.
        self._pool = pool
        self._id = block_id

    @property
    def block_id(self):
        return self._id

    @property
    def is_null(self):
        return self._id == 0

    @property
    def ref_cnt(self):
        return self._pool._native.ref_count(self.block_id)

    @ref_cnt.setter
    def ref_cnt(self, value):
        self._pool._native.set_ref_count(self.block_id, value)

    @property
    def _block_hash(self):
        return self._pool._native.block_hash(self.block_id)

    @_block_hash.setter
    def _block_hash(self, value):
        if value is None:
            self._pool._native.reset_block_hash(self.block_id)
        else:
            self._pool._native.set_block_hash(self.block_id, value)

    @property
    def prev_free_block(self):
        native = self._pool._native
        if not native.is_free(self.block_id):
            return None
        previous, _ = native.neighbors(self.block_id)
        if previous is None:
            return self._pool.free_block_queue.fake_free_list_head
        return self._pool.blocks[previous]

    @property
    def next_free_block(self):
        native = self._pool._native
        if not native.is_free(self.block_id):
            return None
        _, following = native.neighbors(self.block_id)
        if following is None:
            return self._pool.free_block_queue.fake_free_list_tail
        return self._pool.blocks[following]


class _FreeListSentinel(KVCacheBlock):
    __slots__ = ("_queue", "_head")

    def __init__(self, queue, head):
        self._queue = queue
        self._head = head
        self.block_id = -1
        self.ref_cnt = 0
        self._block_hash = None
        self.is_null = False

    @property
    def next_free_block(self):
        if not self._head:
            return None
        ids = self._queue._pool._native.free_ids()
        if not ids:
            return self._queue.fake_free_list_tail
        return self._queue._pool.blocks[ids[0]]

    @property
    def prev_free_block(self):
        if self._head:
            return None
        ids = self._queue._pool._native.free_ids()
        if not ids:
            return self._queue.fake_free_list_head
        return self._queue._pool.blocks[ids[-1]]


class _NativeFreeQueue:
    """Compatibility/debug view; hot pool operations stay in a native call."""

    def __init__(self, pool):
        self._pool = pool
        self.fake_free_list_head = _FreeListSentinel(self, True)
        self.fake_free_list_tail = _FreeListSentinel(self, False)

    @property
    def num_free_blocks(self):
        return self._pool._native.get_num_free_blocks()

    def popleft(self):
        return self.popleft_n(1)[0]

    def popleft_n(self, count):
        return [self._pool.blocks[i] for i in self._pool._native.popleft_n(count)]

    def remove(self, block):
        self._pool._native.remove(self._pool._ids([block])[0])

    def append(self, block):
        self.append_n([block])

    def append_n(self, blocks):
        self._pool._native.append_n(self._pool._ids(blocks))

    def get_all_free_blocks(self):
        return [self._pool.blocks[i] for i in self._pool._native.free_ids()]


class _NativeHashMap:
    def __init__(self, pool):
        self._pool = pool

    def __len__(self):
        return self._pool._native.cache_len()

    def get_one_block(self, key):
        block_id = self._pool._native.cache_get(key)
        return None if block_id is None else self._pool.blocks[block_id]

    def insert(self, key, block):
        self._pool._native.cache_insert(key, self._pool._ids([block])[0])

    def pop(self, key, block_id):
        removed = self._pool._native.cache_pop(key, block_id)
        return None if removed is None else self._pool.blocks[removed]

    @property
    def _cache(self):
        # Derived inspection snapshot, never an independently mutable cache.
        result = {}
        for key, ids, expanded in self._pool._native.cache_snapshot():
            if expanded:
                result[key] = {i: self._pool.blocks[i] for i in ids}
            else:
                result[key] = self._pool.blocks[ids[0]]
        return result


class RustBlockPool(BlockPool):
    """BlockPool API backed by one persistent native owner of block state."""

    def __init__(
        self,
        num_gpu_blocks: int,
        enable_caching: bool,
        hash_block_size: int,
        enable_kv_cache_events: bool = False,
        metrics_collector=None,
    ):
        if enable_kv_cache_events or metrics_collector is not None:
            raise ValueError(
                "Rust KV cache does not support events or residency metrics"
            )
        if not isinstance(num_gpu_blocks, int) or num_gpu_blocks <= 0:
            raise ValueError("num_gpu_blocks must be a positive integer")
        try:
            from _rust_kv_cache import API_VERSION, NativeBlockPool
        except ImportError as error:
            raise RuntimeError(
                "Rust KV cache requested but _rust_kv_cache is unavailable; "
                "build rust_kv_cache with maturin --release or select python"
            ) from error
        if API_VERSION != 2:
            raise RuntimeError("Rust KV V2 requires a rebuilt API_VERSION=2 extension")
        if not callable(getattr(NativeBlockPool, "cached_prefix_bytes", None)):
            raise RuntimeError(
                "Rebuild the V2 extension to include cached_prefix_bytes"
            )
        self.num_gpu_blocks = num_gpu_blocks
        self.enable_caching = enable_caching
        self.hash_block_size = hash_block_size
        self.enable_kv_cache_events = False
        self.metrics_collector = None
        self.kv_event_queue = []
        self._native = NativeBlockPool(num_gpu_blocks, enable_caching)
        self.blocks = [RustKVCacheBlock(self, i) for i in range(num_gpu_blocks)]
        self.null_block = self.blocks[0]
        self.free_block_queue = _NativeFreeQueue(self)
        self.cached_block_hash_to_block = _NativeHashMap(self)

    def _ids(self, blocks):
        ids = []
        for block in blocks:
            if not isinstance(block, RustKVCacheBlock) or block._pool is not self:
                raise ValueError("Block does not belong to this Rust pool")
            # The constructor creates the canonical views and block_id is
            # read-only, so no per-operation pool-list lookup is needed.
            ids.append(block._id)
        return ids

    def _id(self, block):
        if not isinstance(block, RustKVCacheBlock) or block._pool is not self:
            raise ValueError("Block does not belong to this Rust pool")
        return block._id

    def get_new_blocks(self, num_blocks: int):
        if type(num_blocks) is int:
            if num_blocks == 1:
                return [self.blocks[self._native.get_one_block()]]
            if num_blocks == 0:
                return []
        return [self.blocks[i] for i in self._native.get_new_blocks(num_blocks)]

    def touch(self, blocks: Sequence[KVCacheBlock]):
        if not blocks:
            return
        if len(blocks) == 1:
            self._native.touch_one(self._id(blocks[0]))
            return
        self._native.touch(self._ids(blocks))

    def free_blocks(self, ordered_blocks: Iterable[KVCacheBlock]):
        if isinstance(ordered_blocks, (list, tuple)) and len(ordered_blocks) == 1:
            self._native.free_one(self._id(ordered_blocks[0]))
            return
        ids = self._ids(ordered_blocks)
        if len(ids) == 1:
            self._native.free_one(ids[0])
        elif ids:
            self._native.free_blocks(ids)

    def get_cached_block(self, block_hash, kv_cache_group_ids):
        if len(kv_cache_group_ids) == 1:
            block_id = self._native.first_cached(block_hash, kv_cache_group_ids[0])
            return None if block_id is None else [self.blocks[block_id]]
        ids = self._native.get_cached_block(block_hash, kv_cache_group_ids)
        return None if ids is None else [self.blocks[i] for i in ids]

    def find_cached_prefix(self, block_hashes, max_blocks, group_ids):
        limit = min(max_blocks, len(block_hashes))
        if limit <= 0:
            return tuple([] for _ in group_ids)
        if type(block_hashes) is list and len(group_ids) == 1 and limit > 1:
            # Borrow the Python bytes inside one native scan. A first miss
            # stops before copying or inspecting the rest of a cold prefix.
            ids = self._native.cached_prefix_bytes(block_hashes, limit, group_ids[0])
            return ([self.blocks[i] for i in ids],)
        if len(group_ids) == 1:
            first = self._native.first_cached(block_hashes[0], group_ids[0])
            if first is None:
                return ([],)
            if limit == 1:
                return ([self.blocks[first]],)
            ids = self._native.find_cached_prefix(
                block_hashes[1:limit], limit - 1, group_ids[0]
            )
            return ([self.blocks[first], *[self.blocks[i] for i in ids]],)
        # A cold request often misses immediately. Probe one hash before
        # converting the remaining candidates, then batch the useful scan.
        groups = self._native.cached_prefix([block_hashes[0]], group_ids, 1)
        if groups and groups[0] and limit > 1:
            remaining = self._native.cached_prefix(
                block_hashes[1:limit], group_ids, limit - 1
            )
            for matched, more in zip(groups, remaining):
                matched.extend(more)
        return tuple([self.blocks[i] for i in group] for group in groups)

    def common_prefix_count(self, blocks, num_requests):
        return self._native.common_prefix_count(self._ids(blocks), num_requests)

    def count_evictable(self, blocks):
        if not blocks:
            return 0
        if len(blocks) == 1:
            return int(self._native.is_evictable(self._id(blocks[0])))
        return self._native.count_evictable(self._ids(blocks))

    def cache_full_blocks(
        self,
        request,
        blocks,
        num_cached_blocks,
        num_full_blocks,
        block_size,
        kv_cache_group_id,
    ):
        if num_cached_blocks >= num_full_blocks:
            return
        assert len(request.block_hashes) >= num_full_blocks
        hashes = request.block_hashes
        if block_size != self.hash_block_size:
            assert block_size % self.hash_block_size == 0
            hashes = BlockHashListWithBlockSize(
                hashes, self.hash_block_size, block_size
            )
        if num_full_blocks - num_cached_blocks == 1:
            block = blocks[num_cached_blocks]
            if not block.is_null:
                self._native.cache_hash_one(
                    self._id(block), hashes[num_cached_blocks], kv_cache_group_id
                )
            return
        ids = []
        raw_hashes = []
        for index in range(num_cached_blocks, num_full_blocks):
            block = blocks[index]
            if block.is_null:
                continue
            ids.append(self._id(block))
            raw_hashes.append(hashes[index])
        self._native.cache_hashes(ids, raw_hashes, kv_cache_group_id)

    def _maybe_evict_cached_block(self, block):
        return bool(self._native.evict_blocks(self._ids([block])))

    def evict_blocks(self, block_ids):
        self._native.evict_blocks(list(block_ids))

    def reset_prefix_cache(self):
        return self._native.reset_prefix_cache()

    def get_num_free_blocks(self):
        return self._native.get_num_free_blocks()

    def get_usage(self):
        return self._native.get_usage()


def create_rust_block_pool(
    num_gpu_blocks,
    enable_caching,
    hash_block_size,
    enable_kv_cache_events=False,
    metrics_collector=None,
    *,
    kv_cache_config,
    use_eagle,
    dcp_world_size,
    pcp_world_size,
):
    groups = kv_cache_config.kv_cache_groups
    if len(groups) != 1 or type(groups[0].kv_cache_spec) is not FullAttentionSpec:
        raise ValueError("Rust KV cache requires one plain FullAttentionSpec group")
    spec = groups[0].kv_cache_spec
    if spec.sliding_window is not None or spec.attention_chunk_size is not None:
        raise ValueError("Rust KV cache does not support sliding or chunked attention")
    if use_eagle or dcp_world_size != 1 or pcp_world_size != 1:
        raise ValueError("Rust KV cache does not support EAGLE or context parallelism")
    if hash_block_size != spec.block_size:
        raise ValueError(
            "Rust KV cache requires matching hash and attention block sizes"
        )
    return RustBlockPool(
        num_gpu_blocks,
        enable_caching,
        hash_block_size,
        enable_kv_cache_events,
        metrics_collector,
    )
