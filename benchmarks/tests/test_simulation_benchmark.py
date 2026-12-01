import gc
import importlib.util
import unittest
from pathlib import Path
import sys


DIRECTORY = Path(__file__).resolve().parents[1]
if str(DIRECTORY) not in sys.path:
    sys.path.insert(0, str(DIRECTORY))
SPEC = importlib.util.spec_from_file_location("benchmark_simulation", DIRECTORY / "benchmark_simulation.py")
benchmark = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(benchmark)


class SimulationBenchmarkTests(unittest.TestCase):
    def test_all_modes_return_the_same_complete_records(self):
        requests = [(1, 5, 10), (2, 8, 3), (3, 30, 0), (1, 0, 2)]
        expected = [(1, 5, 15, 0), (2, 15, 18, 7), (3, 30, 30, 0), (1, 30, 32, 30)]
        for mode, simulate in benchmark.MODES.items():
            with self.subTest(mode=mode):
                self.assertEqual(simulate(requests), expected)
                self.assertGreater(benchmark.run_sample(mode, requests, expected, 2), 0)

    def test_empty_input_and_overflow(self):
        for mode, simulate in benchmark.MODES.items():
            with self.subTest(mode=mode):
                self.assertEqual(simulate([]), [])
                with self.assertRaises(OverflowError):
                    simulate([(1, 2**64 - 1, 1)])

    def test_failed_validation_restores_gc_state(self):
        before = gc.isenabled()
        with self.assertRaises(AssertionError):
            benchmark.run_sample("python_reference", [(1, 0, 1)], [], 1)
        self.assertEqual(gc.isenabled(), before)


if __name__ == "__main__":
    unittest.main()
