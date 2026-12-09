import gc
import sys
import unittest
from argparse import Namespace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # the benchmark scripts and utils.py
import benchmark_local_queue as benchmark
import utils


class LocalBenchmarkTests(unittest.TestCase):
    def test_all_runners_and_partial_batches_preserve_requests(self) -> None:
        inputs = benchmark.make_inputs(Namespace(sizes=[17], batch_sizes=[1, 4, 64]))
        for case, case_inputs in inputs.items():
            with self.subTest(case=case):
                times = utils.run_queue_case(case, case_inputs, 3)
                self.assertGreater(times["enqueue"], 0)
                self.assertGreater(times["dequeue"], 0)

    def test_sample_restores_gc_after_correctness_failure(self) -> None:
        before = gc.isenabled()
        with self.assertRaises(AssertionError):
            utils.run_queue_case((1, "deque_single", 1, "individual"), {"requests": [(1, 2, 3)], "expected": [(9, 9, 9)]}, 1)
        self.assertEqual(gc.isenabled(), before)


if __name__ == "__main__":
    unittest.main()
