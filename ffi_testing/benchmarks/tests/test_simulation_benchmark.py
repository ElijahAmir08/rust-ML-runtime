import gc
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # the benchmark scripts and utils.py
import benchmark_simulation as benchmark


class SimulationBenchmarkTests(unittest.TestCase):
    def test_all_modes_return_the_same_complete_records(self) -> None:
        requests = [(1, 5, 10), (2, 8, 3), (3, 30, 0), (1, 0, 2)]
        expected = [(1, 5, 15, 0), (2, 15, 18, 7), (3, 30, 30, 0), (1, 30, 32, 30)]
        for mode, simulate in benchmark.MODES.items():
            with self.subTest(mode=mode):
                d = {"requests": requests, "expected": expected}
                self.assertEqual(simulate(d), expected)
                times = benchmark.run_case((len(requests), mode, 1, "complete_pipeline"), d, 2)
                self.assertGreater(times["simulate"], 0)

    def test_empty_input_and_overflow(self) -> None:
        for mode, simulate in benchmark.MODES.items():
            with self.subTest(mode=mode):
                self.assertEqual(simulate({"requests": []}), [])
                with self.assertRaises(OverflowError):
                    simulate({"requests": [(1, 2**64 - 1, 1)]})

    def test_failed_validation_restores_gc_state(self) -> None:
        before = gc.isenabled()
        with self.assertRaises(AssertionError):
            case = (1, "python_reference", 1, "complete_pipeline")
            benchmark.run_case(case, {"requests": [(1, 0, 1)], "expected": []}, 1)
        self.assertEqual(gc.isenabled(), before)


if __name__ == "__main__":
    unittest.main()
