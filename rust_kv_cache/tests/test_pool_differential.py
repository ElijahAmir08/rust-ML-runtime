"""Differential tests of real Python BlockPool versus the Rust adapter.

The local source harness deliberately excludes the GPU/runtime import stack.
"""

import random
import unittest

from rust_kv_cache.test_support import (
    PrehashedRequest,
    load_rust_adapter,
    load_source_environment,
    pool_snapshot,
)


class BlockPoolDifferentialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = load_source_environment()
        cls.adapter = load_rust_adapter()

    def make_pools(self, count=33, caching=True):
        return (
            self.env.pool.BlockPool(count, caching, 4),
            self.adapter.RustBlockPool(count, caching, 4),
        )

    def assert_same(self, pools):
        self.assertEqual(pool_snapshot(pools[0]), pool_snapshot(pools[1]))
        for pool in pools:
            free_ids = [
                block.block_id for block in pool.free_block_queue.get_all_free_blocks()
            ]
            self.assertEqual(len(free_ids), len(set(free_ids)))
            self.assertNotIn(0, free_ids)
            self.assertEqual(len(free_ids), pool.get_num_free_blocks())
            for block in pool.blocks[1:]:
                self.assertGreaterEqual(block.ref_cnt, 0)
                self.assertEqual(block.block_id in free_ids, block.ref_cnt == 0)

    def allocate_both(self, pools, count):
        results = [pool.get_new_blocks(count) for pool in pools]
        self.assertEqual(
            [block.block_id for block in results[0]],
            [block.block_id for block in results[1]],
        )
        for pool, blocks in zip(pools, results):
            for block in blocks:
                self.assertIs(block, pool.blocks[block.block_id])
        self.assert_same(pools)
        return [block.block_id for block in results[0]]

    def apply_ids(self, pools, method, ids):
        for pool in pools:
            blocks = [pool.blocks[index] for index in ids]
            getattr(pool, method)(blocks)
        self.assert_same(pools)

    def cache_both(self, pools, ids, hashes=None, prefix=b"shared"):
        request = PrehashedRequest("cache", len(ids) * 4, 4, prefix)
        if hashes is not None:
            request.block_hashes = hashes
        for pool in pools:
            pool.cache_full_blocks(
                request,
                [pool.blocks[index] for index in ids],
                0,
                len(ids),
                4,
                0,
            )
        self.assert_same(pools)
        return request

    def test_initial_state_and_single_reserved_block(self):
        for size in (1, 2, 33):
            with self.subTest(size=size):
                pools = self.make_pools(size)
                self.assert_same(pools)
                for pool in pools:
                    self.assertIs(pool.null_block, pool.blocks[0])
                    self.assertTrue(pool.null_block.is_null)
                    self.assertEqual(pool.get_num_free_blocks(), size - 1)
                    self.assertEqual(pool.get_usage(), 0.0)

    def test_zero_exact_capacity_exhaustion_and_reuse(self):
        pools = self.make_pools(9)
        self.allocate_both(pools, 0)
        ids = self.allocate_both(pools, 8)
        self.assertEqual(ids, list(range(1, 9)))
        for pool in pools:
            before = pool_snapshot(pool)
            with self.assertRaises(ValueError):
                pool.get_new_blocks(1)
            self.assertEqual(before, pool_snapshot(pool))
        self.apply_ids(pools, "free_blocks", list(reversed(ids)))
        self.assertEqual(self.allocate_both(pools, 8), list(reversed(ids)))

    def test_generator_release_preserves_eviction_order(self):
        pools = self.make_pools(9)
        self.allocate_both(pools, 5)
        for pool in pools:
            pool.free_blocks(pool.blocks[index] for index in (5, 3, 1))
        self.assert_same(pools)
        self.assertEqual(pool_snapshot(pools[0])["free_ids"], [6, 7, 8, 5, 3, 1])

    def test_touch_unlinks_free_cached_blocks_and_shares_references(self):
        pools = self.make_pools(9)
        ids = self.allocate_both(pools, 4)
        self.cache_both(pools, ids)
        self.apply_ids(pools, "free_blocks", list(reversed(ids)))
        self.apply_ids(pools, "touch", [2, 4, 2])
        self.assertEqual(pools[0].blocks[2].ref_cnt, 2)
        self.apply_ids(pools, "free_blocks", [2])
        self.assertEqual(pools[0].blocks[2].ref_cnt, 1)
        self.apply_ids(pools, "free_blocks", [2, 4])

    def test_cached_lookup_identity_group_miss_and_reallocation_eviction(self):
        pools = self.make_pools(5)
        ids = self.allocate_both(pools, 4)
        request = self.cache_both(pools, ids)
        for pool in pools:
            self.assertIs(
                pool.get_cached_block(request.block_hashes[0], [0])[0], pool.blocks[1]
            )
            self.assertIsNone(pool.get_cached_block(request.block_hashes[0], [0, 1]))
            self.assertIsNone(pool.get_cached_block(b"not-cached", [0]))
            self.assertEqual(pool.get_cached_block(request.block_hashes[0], []), [])
        self.apply_ids(pools, "free_blocks", list(reversed(ids)))
        self.assertEqual(self.allocate_both(pools, 2), [4, 3])
        for pool in pools:
            self.assertIsNone(pool.get_cached_block(request.block_hashes[3], [0]))
            self.assertIsNotNone(pool.get_cached_block(request.block_hashes[0], [0]))

    def test_duplicate_hashes_keep_first_surviving_insertion(self):
        pools = self.make_pools(5)
        ids = self.allocate_both(pools, 2)
        request = self.cache_both(pools, ids, hashes=[b"duplicate", b"duplicate"])
        for pool in pools:
            self.assertIs(
                pool.get_cached_block(request.block_hashes[0], [0])[0], pool.blocks[1]
            )
            pool.evict_blocks({1})
            self.assertIs(
                pool.get_cached_block(request.block_hashes[0], [0])[0], pool.blocks[2]
            )
        self.assert_same(pools)
        for pool in pools:
            pool.evict_blocks({2})
            self.assertIsNone(pool.get_cached_block(request.block_hashes[0], [0]))
        self.assert_same(pools)

    def test_evicting_live_blocks_does_not_free_them(self):
        pools = self.make_pools(9)
        ids = self.allocate_both(pools, 3)
        self.cache_both(pools, ids)
        before_free = pools[0].get_num_free_blocks()
        for pool in pools:
            pool.evict_blocks({1, 3})
            self.assertEqual(pool.get_num_free_blocks(), before_free)
            self.assertEqual(pool.blocks[1].ref_cnt, 1)
            self.assertIsNone(pool.blocks[1].block_hash)
        self.assert_same(pools)

    def test_missing_hash_map_entry_does_not_clear_block_hash(self):
        pools = self.make_pools(5)
        self.allocate_both(pools, 1)
        key = self.env.utils.make_block_hash_with_group_id(b"missing", 0)
        for pool in pools:
            pool.blocks[1].block_hash = key
            self.assertFalse(pool._maybe_evict_cached_block(pool.blocks[1]))
            self.assertEqual(pool.blocks[1].block_hash, key)
        self.assert_same(pools)

    def test_reset_refuses_live_blocks_and_preserves_free_order(self):
        pools = self.make_pools(9)
        ids = self.allocate_both(pools, 3)
        self.cache_both(pools, ids)
        for pool in pools:
            self.assertFalse(pool.reset_prefix_cache())
        self.assert_same(pools)
        self.apply_ids(pools, "free_blocks", list(reversed(ids)))
        order = pool_snapshot(pools[0])["free_ids"]
        for pool in pools:
            self.assertTrue(pool.reset_prefix_cache())
            self.assertEqual(pool_snapshot(pool)["free_ids"], order)
            self.assertEqual(len(pool.cached_block_hash_to_block), 0)
            self.assertTrue(all(block.block_hash is None for block in pool.blocks))
        self.assert_same(pools)

    def test_null_touch_release_never_adds_null_to_free_queue(self):
        pools = self.make_pools(5)
        self.apply_ids(pools, "touch", [0])
        self.assertEqual(pools[0].blocks[0].ref_cnt, 1)
        self.apply_ids(pools, "free_blocks", [0])
        self.assertEqual(pools[0].blocks[0].ref_cnt, 0)

    def test_disabled_cache_allocation_release_and_empty_operations(self):
        pools = self.make_pools(5, caching=False)
        self.apply_ids(pools, "touch", [])
        self.apply_ids(pools, "free_blocks", [])
        ids = self.allocate_both(pools, 3)
        self.apply_ids(pools, "free_blocks", ids)
        self.allocate_both(pools, 4)

    def test_independent_rust_pools_and_canonical_views(self):
        first = self.adapter.RustBlockPool(9, True, 4)
        second = self.adapter.RustBlockPool(9, True, 4)
        block = first.get_new_blocks(1)[0]
        self.assertIs(block, first.blocks[1])
        self.assertEqual(second.blocks[1].ref_cnt, 0)
        first.touch([block])
        self.assertEqual(block.ref_cnt, 2)
        self.assertEqual(second.get_num_free_blocks(), 8)

    def test_rust_view_identity_fields_are_read_only_and_use_slots(self):
        pool = self.adapter.RustBlockPool(9, True, 4)
        for block in (pool.null_block, pool.blocks[1]):
            self.assertFalse(hasattr(block, "__dict__"))
            with self.assertRaises(AttributeError):
                block.block_id = 8
            with self.assertRaises(AttributeError):
                block.is_null = not block.is_null
            with self.assertRaises(AttributeError):
                block.unexpected_field = True
        self.assertEqual(pool.null_block.block_id, 0)
        self.assertTrue(pool.null_block.is_null)
        self.assertEqual(pool.blocks[1].block_id, 1)
        self.assertFalse(pool.blocks[1].is_null)

    def test_seeded_long_operation_sequences(self):
        for seed in (263, 264, 265):
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                pools = self.make_pools(65)
                for step in range(700):
                    original = pools[0]
                    active = [
                        block.block_id
                        for block in original.blocks[1:]
                        if block.ref_cnt > 0
                    ]
                    action = rng.randrange(6)
                    if action == 0 and original.get_num_free_blocks():
                        self.allocate_both(
                            pools,
                            rng.randint(1, min(8, original.get_num_free_blocks())),
                        )
                    elif action == 1 and active:
                        self.apply_ids(
                            pools,
                            "free_blocks",
                            rng.sample(active, min(len(active), rng.randint(1, 8))),
                        )
                    elif action == 2:
                        self.apply_ids(
                            pools, "touch", rng.sample(range(1, 65), rng.randint(1, 4))
                        )
                    elif action == 3:
                        unhashed = [
                            index
                            for index in active
                            if original.blocks[index].block_hash is None
                        ]
                        ids = rng.sample(
                            unhashed, min(len(unhashed), rng.randint(1, 4))
                        )
                        self.cache_both(
                            pools, ids, prefix=f"key-{rng.randrange(6)}".encode()
                        )
                    elif action == 4:
                        ids = set(rng.sample(range(1, 65), rng.randint(1, 4)))
                        for pool in pools:
                            pool.evict_blocks(ids)
                        self.assert_same(pools)
                    else:
                        self.assertEqual(
                            pools[0].reset_prefix_cache(), pools[1].reset_prefix_cache()
                        )
                        self.assert_same(pools)


if __name__ == "__main__":
    unittest.main()
