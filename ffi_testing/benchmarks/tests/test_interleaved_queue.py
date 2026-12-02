import gc
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # the benchmark scripts and utils.py
import benchmark_interleaved_queue as benchmark


class InterleavedQueueTests(unittest.TestCase):
    def test_all_modes_preserve_fifo_across_depth_and_tail_boundaries(self) -> None:
        for depth, burst, cycles, tail in [(7, 3, 5, 2), (2, 2, 5, 1), (9, 1, 20, 1)]:
            fixture = benchmark.make_fixture(depth, burst, cycles, tail)
            for mode in benchmark.MODES:
                with self.subTest(depth=depth, burst=burst, mode=mode):
                    times = benchmark.run_case((depth, mode, burst, "interleaved_prepared"), fixture, cycles)
                    self.assertGreater(times["enqueue"], 0)
                    self.assertGreater(times["dequeue"], 0)
                    self.assertEqual(times["paired"], times["enqueue"] + times["dequeue"])

    def test_corrupt_expected_fields_are_detected_and_gc_restored(self) -> None:
        fixture = benchmark.make_fixture(7, 3, 5)
        fixture["expected_batches"][0][0] = (999, 0, 0)
        for mode in benchmark.MODES:
            with self.subTest(mode=mode):
                before = gc.isenabled()
                with self.assertRaises(AssertionError):
                    benchmark.run_case((7, mode, 3, "interleaved_prepared"), fixture, 5)
                self.assertEqual(gc.isenabled(), before)

    def test_invalid_fixture_dimensions_are_rejected(self) -> None:
        for arguments in [(0, 1, 3), (7, 0, 3), (7, 8, 3), (7, 1, 0), (7, 3, 3, 4)]:
            with self.subTest(arguments=arguments):
                with self.assertRaises(ValueError):
                    benchmark.make_fixture(*arguments)

    def test_tail_uses_actual_request_count_and_call_counts(self) -> None:
        # ns/request normalization by these counts is tested in test_utils.py (run_rounds)
        fixture = benchmark.make_fixture(7, 3, 3, 1)
        case = (7, "rust_batch", 3, "interleaved_prepared")
        self.assertEqual(benchmark.total_requests(case, fixture, 3), 7)
        calls = [benchmark.api_calls(case, fixture, operation, 3)["queue_api_calls"]
                 for operation in ("enqueue", "dequeue", "paired")]
        self.assertEqual(calls, [3, 3, 6])
        # Deque can extend a batch, but still calls popleft once per removed item.
        deque_case = (7, "deque_batch", 3, "interleaved_prepared")
        deque_calls = [benchmark.api_calls(deque_case, fixture, operation, 3)["queue_api_calls"]
                       for operation in ("enqueue", "dequeue", "paired")]
        self.assertEqual(deque_calls, [3, 7, 10])


if __name__ == "__main__":
    unittest.main()
