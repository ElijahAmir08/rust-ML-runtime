"""Run selected unmodified upstream test bodies through the CPU source harness.

This is not the normal vLLM pytest suite: imports and unrelated GPU dependencies
are bypassed explicitly. The source test functions themselves are unchanged.
"""

import unittest
from pathlib import Path

from rust_kv_cache.test_support import (
    load_original_test_functions,
    load_rust_adapter,
)


class OriginalMapBodiesOnRustTests(unittest.TestCase):
    def run_original_map_test(self, name):
        adapter = load_rust_adapter()
        pool = adapter.RustBlockPool(32, True, 4)

        def make_cache():
            return pool.cached_block_hash_to_block

        def make_block(block_id):
            return pool.blocks[block_id]

        functions = load_original_test_functions(
            Path("tests/v1/core/test_prefix_caching.py"),
            {name},
            {"BlockHashToBlockMap": make_cache, "KVCacheBlock": make_block},
        )
        functions[name]()

    def test_original_single_block_map_body_on_rust(self):
        self.run_original_map_test("test_block_lookup_cache_single_block_per_key")

    def test_original_duplicate_block_map_body_on_rust(self):
        self.run_original_map_test("test_block_lookup_cache_multi_blocks_per_key")


def load_tests(loader, tests, pattern):
    selections = [
        (
            "tests/v1/core/test_kv_cache_utils.py",
            {
                "test_kv_cache_block",
                "test_kv_cache_block_uses_slots",
                "test_free_kv_cache_block_queue_initialization",
                "test_free_kv_cache_block_queue_operations",
                "test_free_kv_cache_block_queue_append_n",
                "test_free_kv_cache_block_queue_popleft_n",
                "test_free_kv_cache_block_queue_get_all_free_blocks",
            },
        ),
        (
            "tests/v1/core/test_prefix_caching.py",
            {
                "test_block_lookup_cache_single_block_per_key",
                "test_block_lookup_cache_multi_blocks_per_key",
            },
        ),
    ]
    for path, names in selections:
        functions = load_original_test_functions(Path(path), names)
        for name in sorted(functions):
            tests.addTest(
                unittest.FunctionTestCase(
                    functions[name], description=f"Original Python source body: {name}"
                )
            )
    return tests
