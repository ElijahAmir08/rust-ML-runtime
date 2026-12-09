"""Python-to-Rust input validation and narrow-operation failure atomicity."""

import unittest

from _rust_kv_cache import BUILD_PROFILE, NativeBlockPool

from rust_kv_cache.test_support import load_rust_adapter, pool_snapshot


def native_snapshot(pool, count=9):
    return (
        pool.free_ids(),
        [pool.ref_count(index) for index in range(count)],
        [pool.block_hash(index) for index in range(count)],
        sorted(pool.cache_snapshot()),
    )


class NativeBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.pool = NativeBlockPool(9, True)
        self.pool.get_new_blocks(2)

    def assert_rejected_without_mutation(self, method, *args):
        before = native_snapshot(self.pool)
        with self.assertRaises(
            (
                ValueError,
                TypeError,
                OverflowError,
                AssertionError,
                RuntimeError,
                IndexError,
            )
        ):
            getattr(self.pool, method)(*args)
        self.assertEqual(before, native_snapshot(self.pool))

    def test_built_extension_reports_release_profile(self):
        self.assertEqual(BUILD_PROFILE, "release")

    def test_argument_extraction_finishes_before_mutation(self):
        self.assert_rejected_without_mutation("touch", [3, -1])
        self.assert_rejected_without_mutation("free_blocks", [1, "invalid"])
        self.assert_rejected_without_mutation("cache_many", [1, 2], [b"first", None])

    def test_semantic_invalid_id_and_underflow_are_atomic(self):
        self.assert_rejected_without_mutation("touch", [3, 99])
        self.assert_rejected_without_mutation("free_blocks", [1, 3])
        self.assert_rejected_without_mutation("evict_blocks", [1, 99])

    def test_cache_batch_validates_all_hashes_before_insertion(self):
        self.assert_rejected_without_mutation("cache_many", [1, 2], [b"first"])
        self.pool.cache_many([2], [b"already-cached"])
        self.assert_rejected_without_mutation(
            "cache_many", [1, 2], [b"first", b"second"]
        )
        self.assert_rejected_without_mutation(
            "cache_many", [1, 1], [b"first", b"second"]
        )

    def test_invalid_duplicate_release_cannot_corrupt_free_list(self):
        self.pool.touch([1])
        self.assertEqual(self.pool.ref_count(1), 2)
        self.assert_rejected_without_mutation("free_blocks", [1, 1])
        self.pool.free_blocks([1])
        self.pool.free_blocks([1])
        self.assertEqual(self.pool.free_ids(), [3, 4, 5, 6, 7, 8, 1])

    def test_reference_counter_overflow_is_atomic(self):
        self.pool.set_ref_count(1, (1 << 63) - 1)
        self.assert_rejected_without_mutation("touch", [3, 1])
        self.assert_rejected_without_mutation("set_ref_count", 2, -1)

    def test_foreign_python_view_is_rejected_before_mutation(self):
        adapter = load_rust_adapter()
        first = adapter.RustBlockPool(9, True, 4)
        second = adapter.RustBlockPool(9, True, 4)
        first.get_new_blocks(1)
        before = pool_snapshot(first)
        with self.assertRaises(ValueError):
            first.touch([first.blocks[1], second.blocks[1]])
        self.assertEqual(before, pool_snapshot(first))


if __name__ == "__main__":
    unittest.main()
