import gc
import importlib.util
import sys
import unittest
from pathlib import Path


BENCHMARKS = Path(__file__).resolve().parents[1]
# The benchmark scripts share helpers from the same directory.
sys.path.insert(0, str(BENCHMARKS))
SPEC = importlib.util.spec_from_file_location("benchmark_interleaved_queue", BENCHMARKS / "benchmark_interleaved_queue.py")
benchmark = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(benchmark)


class InterleavedQueueTests(unittest.TestCase):
    def test_all_modes_preserve_fifo_across_depth_and_tail_boundaries(self):
        for depth, burst, cycles, tail in [(7, 3, 5, 2), (2, 2, 5, 1), (9, 1, 20, 1)]:
            fixture = benchmark.make_fixture(depth, burst, cycles, tail)
            for mode in benchmark.MODES:
                with self.subTest(depth=depth, burst=burst, mode=mode):
                    times = benchmark.run_sample((depth, mode, burst, "interleaved_prepared"), fixture)
                    self.assertGreater(times[0], 0)
                    self.assertGreater(times[1], 0)

    def test_corrupt_expected_fields_are_detected_and_gc_restored(self):
        fixture = benchmark.make_fixture(7, 3, 5)
        fixture["expected_batches"][0][0] = (999, 0, 0)
        for mode in benchmark.MODES:
            with self.subTest(mode=mode):
                before = gc.isenabled()
                with self.assertRaises(AssertionError):
                    benchmark.run_sample((7, mode, 3, "interleaved_prepared"), fixture)
                self.assertEqual(gc.isenabled(), before)

    def test_invalid_fixture_dimensions_are_rejected(self):
        for arguments in [(0, 1, 3), (7, 0, 3), (7, 8, 3), (7, 1, 0), (7, 3, 3, 4)]:
            with self.subTest(arguments=arguments):
                with self.assertRaises(ValueError):
                    benchmark.make_fixture(*arguments)

    def test_tail_normalization_and_paired_time_use_actual_request_count(self):
        fixture = benchmark.make_fixture(7, 3, 3, 1)
        case = (7, "rust_batch", 3, "interleaved_prepared")
        rows = benchmark.sample_rows(case, fixture, (70, 140), "measured", 1, 0)
        self.assertEqual(fixture["total_requests"], 7)
        self.assertEqual([row["ns_per_request"] for row in rows], [10, 20, 30])
        self.assertEqual([row["queue_api_calls"] for row in rows], [3, 3, 6])
        self.assertEqual(rows[2]["operation"], "paired")
        # Deque can extend a batch, but still calls popleft once per removed item.
        deque_case = (7, "deque_batch", 3, "interleaved_prepared")
        deque_rows = benchmark.sample_rows(deque_case, fixture, (70, 140), "measured", 1, 0)
        self.assertEqual([row["queue_api_calls"] for row in deque_rows], [3, 7, 10])


if __name__ == "__main__":
    unittest.main()
