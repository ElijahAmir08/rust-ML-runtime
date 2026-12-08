"""Real KVCacheManager/coordinator/full-attention CPU-path equivalence.

Requests are prehashed fixtures, not real model requests. No GPU inference is run.
"""

import os
import sys
import unittest
from unittest.mock import patch

from rust_kv_cache.test_support import (
    PrehashedRequest,
    full_attention_config,
    load_rust_adapter,
    load_source_environment,
    pool_snapshot,
)


def manager_snapshot(manager):
    groups = []
    for single in manager.coordinator.single_type_managers:
        groups.append(
            {
                "requests": {
                    request_id: [block.block_id for block in blocks]
                    for request_id, blocks in single.req_to_blocks.items()
                },
                "cached_counts": dict(single.num_cached_block),
                "new_ids": list(single.new_block_ids),
            }
        )
    return {"pool": pool_snapshot(manager.block_pool), "groups": groups}


class ManagerDifferentialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = load_source_environment()
        cls.adapter = load_rust_adapter()

    def make_manager(self, backend, caching=True, blocks=33, **kwargs):
        with patch.dict(os.environ, {"VLLM_KV_CACHE_BACKEND": backend}):
            return self.env.manager.KVCacheManager(
                full_attention_config(blocks),
                max_model_len=256,
                hash_block_size=4,
                enable_caching=caching,
                **kwargs,
            )

    def make_pair(self, caching=True, blocks=33):
        return [
            self.make_manager(backend, caching, blocks)
            for backend in ("python", "rust")
        ]

    def assert_same(self, managers):
        self.assertEqual(manager_snapshot(managers[0]), manager_snapshot(managers[1]))

    def allocate(self, managers, request, count, **kwargs):
        results = [
            manager.allocate_slots(request, count, **kwargs) for manager in managers
        ]
        ids = [None if result is None else result.get_block_ids() for result in results]
        self.assertEqual(ids[0], ids[1])
        self.assert_same(managers)
        return results

    def test_selector_default_python_and_explicit_rust(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VLLM_KV_CACHE_BACKEND", None)
            original = self.env.manager.KVCacheManager(
                full_attention_config(),
                256,
                4,
            )
        self.assertIs(type(original.block_pool), self.env.pool.BlockPool)
        rust = self.make_manager("rust")
        self.assertIs(type(rust.block_pool), self.adapter.RustBlockPool)

    def test_repeated_prefill_decode_free_steps(self):
        for caching in (False, True):
            with self.subTest(caching=caching):
                managers = self.make_pair(caching)
                request = PrehashedRequest("one", 40, 4)
                for count in (3, 1, 4, 8, 1, 7, 8, 8):
                    for manager in managers:
                        manager.new_step_starts()
                    self.allocate(managers, request, count)
                    request.num_computed_tokens += count
                    self.assertEqual(
                        managers[0].get_block_ids("one"),
                        managers[1].get_block_ids("one"),
                    )
                for manager in managers:
                    manager.free(request)
                self.assert_same(managers)
                for manager in managers:
                    manager.free(request)  # Abort/free before allocation is a no-op.
                self.assert_same(managers)

    def test_prefix_hit_sharing_common_prefix_and_reverse_free(self):
        managers = self.make_pair(blocks=17)
        first = PrehashedRequest("first", 12, 4)
        self.allocate(managers, first, 12)
        second = PrehashedRequest("second", 12, 4)
        hits = [manager.get_computed_blocks(second) for manager in managers]
        self.assertEqual([hit[1] for hit in hits], [8, 8])
        for manager, (blocks, tokens) in zip(managers, hits):
            manager.allocate_slots(
                second, 4, num_new_computed_tokens=tokens, new_computed_blocks=blocks
            )
        self.assert_same(managers)
        for manager in managers:
            self.assertEqual(manager.get_num_common_prefix_blocks("first"), [2])
            self.assertEqual(manager.block_pool.blocks[1].ref_cnt, 2)
            self.assertEqual(manager.block_pool.blocks[2].ref_cnt, 2)
        for request in (first, second):
            for manager in managers:
                manager.free(request)
            self.assert_same(managers)
        self.assertEqual(
            pool_snapshot(managers[0].block_pool)["free_ids"][-4:], [3, 4, 2, 1]
        )

    def test_free_cached_hits_count_against_capacity(self):
        managers = self.make_pair(blocks=3)
        first = PrehashedRequest("first", 8, 4)
        self.allocate(managers, first, 8)
        for manager in managers:
            manager.free(first)
        second = PrehashedRequest("second", 12, 4)
        before = [manager_snapshot(manager) for manager in managers]
        for manager in managers:
            hits, tokens = manager.get_computed_blocks(second)
            self.assertEqual(tokens, 8)
            self.assertIsNone(
                manager.allocate_slots(
                    second,
                    4,
                    num_new_computed_tokens=tokens,
                    new_computed_blocks=hits,
                )
            )
        self.assert_same(managers)
        self.assertEqual(before, [manager_snapshot(manager) for manager in managers])

    def test_delayed_external_cache_commit_and_zeroing_id_drain(self):
        managers = self.make_pair(blocks=9)
        request = PrehashedRequest("external", 12, 4)
        self.allocate(
            managers,
            request,
            0,
            num_external_computed_tokens=8,
            delay_cache_blocks=True,
        )
        for manager in managers:
            self.assertEqual(manager.get_block_ids(request.request_id), ([1, 2],))
            self.assertEqual(len(manager.block_pool.cached_block_hash_to_block), 0)
            self.assertEqual(manager.take_new_block_ids(), [1, 2])
            self.assertEqual(manager.take_new_block_ids(), [])
            manager.cache_blocks(request, 8)
        self.assert_same(managers)
        for manager in managers:
            self.assertEqual(len(manager.block_pool.cached_block_hash_to_block), 2)

    def test_skip_prefix_read_and_last_token_recomputation(self):
        managers = self.make_pair()
        first = PrehashedRequest("first", 12, 4)
        self.allocate(managers, first, 12)
        second = PrehashedRequest("second", 12, 4)
        for manager in managers:
            hit, tokens = manager.get_computed_blocks(second)
            self.assertEqual(tokens, 8)  # Not 12: final token must be recomputed.
            self.assertEqual(hit.get_block_ids(), ([1, 2],))
        second.skip_reading_prefix_cache = True
        for manager in managers:
            hit, tokens = manager.get_computed_blocks(second)
            self.assertEqual(tokens, 0)
            self.assertIs(hit, manager.empty_kv_cache_blocks)

    def test_shared_empty_result_and_zero_token_error(self):
        for manager in self.make_pair():
            request = PrehashedRequest("one", 3, 4)
            with self.assertRaises(ValueError):
                manager.allocate_slots(request, 0)
            empty = manager.get_blocks("never-allocated")
            self.assertIs(empty, manager.empty_kv_cache_blocks)
            self.assertIsNone(empty.get_block_ids(allow_none=True))

    def test_compound_prefix_lookup_stops_at_first_missing_block(self):
        managers = self.make_pair()
        first = PrehashedRequest("first", 20, 4)
        self.allocate(managers, first, 20)
        for manager in managers:
            manager.block_pool.evict_blocks({2})
            hit, tokens = manager.get_computed_blocks(PrehashedRequest("second", 20, 4))
            self.assertEqual(tokens, 4)
            self.assertEqual(hit.get_block_ids(), ([1],))
        self.assert_same(managers)

    def test_compound_prefix_lookup_obeys_partial_block_and_zero_limits(self):
        managers = self.make_pair()
        self.allocate(managers, PrehashedRequest("first", 20, 4), 20)
        for count, expected in ((1, 0), (4, 0), (5, 4), (8, 4), (9, 8)):
            with self.subTest(tokens=count):
                for manager in managers:
                    hit, tokens = manager.get_computed_blocks(
                        PrehashedRequest("probe", count, 4)
                    )
                    self.assertEqual(tokens, expected)
                    self.assertEqual(
                        hit.get_block_ids(), (list(range(1, expected // 4 + 1)),)
                    )
        self.assert_same(managers)

    def test_prefix_hit_statistics_and_reset_match_python(self):
        managers = [
            self.make_manager(backend, log_stats=True) for backend in ("python", "rust")
        ]
        request = PrehashedRequest("one", 12, 4)
        self.allocate(managers, request, 12)
        probe = PrehashedRequest("probe", 12, 4)
        for manager in managers:
            manager.get_computed_blocks(probe)
        self.assertEqual(
            managers[0].make_prefix_cache_stats(), managers[1].make_prefix_cache_stats()
        )
        for manager in managers:
            manager.free(request)
            self.assertTrue(manager.reset_prefix_cache())
        first = managers[0].make_prefix_cache_stats()
        second = managers[1].make_prefix_cache_stats()
        self.assertEqual(first, second)
        self.assertTrue(first.reset)

    def test_many_request_reuse_iterations(self):
        managers = self.make_pair(blocks=65)
        for step in range(150):
            requests = [
                PrehashedRequest(
                    f"{step}-{index}",
                    8 + 4 * index,
                    4,
                    prefix=f"prefix-{step % 5}".encode(),
                )
                for index in range(3)
            ]
            for request in requests:
                hits = [manager.get_computed_blocks(request) for manager in managers]
                self.assertEqual(hits[0][1], hits[1][1])
                for manager, (blocks, tokens) in zip(managers, hits):
                    self.assertIsNotNone(
                        manager.allocate_slots(
                            request,
                            request.num_tokens - tokens,
                            num_new_computed_tokens=tokens,
                            new_computed_blocks=blocks,
                        )
                    )
                self.assert_same(managers)
            for request in reversed(requests):
                for manager in managers:
                    manager.free(request)
                self.assert_same(managers)

    def test_rejects_unknown_backend_and_unsupported_flags(self):
        with self.assertRaises(ValueError):
            self.make_manager("typo")
        for kwargs in (
            {"use_eagle": True},
            {"dcp_world_size": 2},
            {"pcp_world_size": 2},
            {"enable_kv_cache_events": True},
            {"metrics_collector": object()},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.make_manager("rust", **kwargs)

    def test_rejects_unsupported_attention_groups_and_hash_granularity(self):
        configs = []
        multi = full_attention_config()
        multi.kv_cache_groups.append(multi.kv_cache_groups[0])
        configs.append(multi)
        for changes in ({"sliding_window": 8}, {"attention_chunk_size": 4}):
            config = full_attention_config()
            spec = config.kv_cache_groups[0].kv_cache_spec
            config.kv_cache_groups[0].kv_cache_spec = self.env.interface.replace(
                spec, **changes
            )
            configs.append(config)
        for config in configs:
            with (
                self.subTest(config=config),
                patch.dict(os.environ, {"VLLM_KV_CACHE_BACKEND": "rust"}),
            ):
                with self.assertRaises(ValueError):
                    self.env.manager.KVCacheManager(config, 256, 4)
        with patch.dict(os.environ, {"VLLM_KV_CACHE_BACKEND": "rust"}):
            with self.assertRaises(ValueError):
                self.env.manager.KVCacheManager(full_attention_config(), 256, 2)

    def test_missing_extension_fails_clearly_and_python_still_works(self):
        with patch.dict(sys.modules, {"_rust_kv_cache": None}):
            self.assertIs(
                type(self.make_manager("python").block_pool), self.env.pool.BlockPool
            )
            with self.assertRaises(RuntimeError):
                self.make_manager("rust")


if __name__ == "__main__":
    unittest.main()
