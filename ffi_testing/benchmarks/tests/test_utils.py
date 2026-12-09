import gc
import io
import subprocess
import sys
import tempfile
import unittest
from argparse import ArgumentParser, Namespace
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # the benchmark scripts and utils.py
import utils
from utils import Case, CaseInputs, Row, Times


class UtilsTests(unittest.TestCase):
    def test_import_defers_native_module_until_queue_creation(self) -> None:
        # A fresh interpreter models the study runner before its Maturin build.
        # An eager import keeps the Windows extension file locked during install.
        program = """
import sys
sys.path.insert(0, sys.argv[1])
import utils
assert not any(name == "ffi_probe" or name.startswith("ffi_probe.") for name in sys.modules)
queue = utils.make_rust_queue()
from ffi_probe import PyRequestQueue
assert type(queue) is PyRequestQueue
queue.enqueue(1, 2, 3)
assert queue.dequeue() == (1, 2, 3)
"""
        with tempfile.TemporaryDirectory() as temporary:
            result = subprocess.run(
                [sys.executable, "-B", "-c", program, str(Path(utils.__file__).parent)],
                cwd=temporary, capture_output=True, text=True,
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_summary_ignores_warmups_and_reports_inclusive_quartiles(self) -> None:
        rows = []
        for stage, value in [("warmup", 1000), ("measured", 10), ("measured", 20), ("measured", 30)]:
            rows.append({"stage": stage, "queue_size": 1, "mode": "rust_single",
                         "batch_size": 1, "input_layout": "individual", "operation": "enqueue",
                         "ns_per_request": value})
        row = utils.summarize(rows)[0]
        self.assertEqual(row["trials"], 3)
        self.assertEqual(row["median_ns_per_request"], 20)
        self.assertEqual(row["q1_ns_per_request"], 15)
        self.assertEqual(row["q3_ns_per_request"], 25)

    def test_run_rounds_normalizes_by_actual_requests_and_adds_columns(self) -> None:
        case = (7, "rust_batch", 3, "interleaved_prepared")
        inputs = {case: {"total_requests": 7}}

        def run_case(case: Case, case_inputs: CaseInputs, cycles: int) -> Times:
            return {"enqueue": 70, "dequeue": 140, "paired": 210}

        with tempfile.TemporaryDirectory() as temporary, redirect_stdout(io.StringIO()):
            args = Namespace(warmups=1, trials=3, seed=1)
            rows = utils.run_rounds(Path(temporary), run_case, inputs, {case: 3}, args,
                                    requests=lambda case, case_inputs, cycles: case_inputs["total_requests"],
                                    extra_columns=lambda case, case_inputs, operation, cycles: {"note": operation})
            self.assertTrue((Path(temporary) / "raw.csv").is_file())
        self.assertEqual(len(rows), 4 * 3)
        self.assertEqual([row["ns_per_request"] for row in rows[:3]], [10, 20, 30])
        self.assertEqual([row["note"] for row in rows[:3]], ["enqueue", "dequeue", "paired"])
        self.assertEqual([row["stage"] for row in rows[::3]], ["warmup", "measured", "measured", "measured"])

    def test_check_and_gc_off_restores_gc_after_a_failure(self) -> None:
        utils.check([(1, 2, 3)], [(1, 2, 3)], "same")
        before = gc.isenabled()
        with self.assertRaisesRegex(AssertionError, "different"):
            with utils.gc_off():
                utils.check([(1, 2, 3)], [(1, 2, 4)], "different")
        self.assertEqual(gc.isenabled(), before)

    def test_parse_args_sorts_sizes_and_rejects_bad_values(self) -> None:
        def parse(*argv: str) -> Namespace:
            parser = ArgumentParser()
            parser.add_argument("--sizes", type=int, nargs="+", default=[100])
            parser.add_argument("--min-sample-ms", type=float, default=5.0)
            return utils.parse_args(parser, ["--output", "x", *argv])

        self.assertEqual(parse("--sizes", "10", "3", "10").sizes, [3, 10])
        for bad in (["--sizes", "0"], ["--trials", "2"], ["--warmups", "0"], ["--min-sample-ms", "0"]):
            with self.subTest(bad=bad), self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                parse(*bad)

    def test_speedups_compare_rows_with_the_same_match_fields(self) -> None:
        def row(mode: str, batch: int, median: float) -> Row:
            return {"queue_size": 10, "mode": mode, "batch_size": batch, "input_layout": "prepared",
                    "operation": "enqueue", "median_ns_per_request": median}
        summary = [row("deque_batch", 1, 30), row("deque_batch", 8, 20), row("rust_batch", 1, 60), row("rust_batch", 8, 10)]
        rows = utils.speedups(summary, {"rust_batch": ["deque_batch"]}, match=("queue_size", "batch_size", "operation"))
        self.assertEqual([(r["batch_size"], r["baseline_over_mode"]) for r in rows], [(1, 0.5), (8, 2.0)])

    def test_markdown_table_aligns_text_left_and_numbers_right(self) -> None:
        self.assertEqual(utils.markdown_table(["Requests", "Mode"], [(10, "python")]),
                         ["| Requests | Mode |", "| ---: | --- |", "| 10 | python |"])


if __name__ == "__main__":
    unittest.main()
