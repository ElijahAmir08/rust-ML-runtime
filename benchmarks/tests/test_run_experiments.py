import csv
import sys
import tempfile
import unittest
from pathlib import Path


DIRECTORY = Path(__file__).resolve().parents[1]
if str(DIRECTORY) not in sys.path:
    sys.path.insert(0, str(DIRECTORY))

import run_experiments


def native_samples(warmups=1, trials=3):
    rows = []
    for operation in ("enqueue", "dequeue", "simulate_fifo"):
        for stage, count in (("warmup", warmups), ("measured", trials)):
            for trial in range(1, count + 1):
                value = 1000 if stage == "warmup" else trial
                rows.append({"stage": stage, "trial": trial, "queue_size": 2, "cycles": 100,
                             "operation": operation, "elapsed_ns": value * 200,
                             "ns_per_request": value})
    return rows


def write_log(path, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


class NativeRunnerTests(unittest.TestCase):
    def test_native_csv_produces_correct_statistics_and_result_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            log = root / "native.txt"
            write_log(log, native_samples())
            settings = run_experiments.save_native_results(log, root / "results", "test compiler")
            self.assertEqual(settings, {"warmups": 1, "trials": 3})
            raw = run_experiments.read_summary(root / "results/raw.csv")
            self.assertTrue(all(int(row["total_items"]) == 200 for row in raw))
            self.assertEqual({row["mode"] for row in raw},
                             {"rust_native_queue", "rust_native_simulation"})
            summary = run_experiments.read_summary(root / "results/summary.csv")
            self.assertEqual(len(raw), 12)
            self.assertEqual(len(summary), 3)
            for row in summary:
                self.assertEqual(float(row["median_ns_per_request"]), 2)
                self.assertEqual(float(row["q1_ns_per_request"]), 1.5)
                self.assertEqual(float(row["q3_ns_per_request"]), 2.5)
                self.assertEqual(float(row["stdev_ns_per_request"]), 1)
                self.assertEqual(float(row["cv_percent"]), 50)
            self.assertIn("status=complete", (root / "results/environment.txt").read_text())

    def test_native_settings_are_read_from_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            log = root / "native.txt"
            write_log(log, native_samples(warmups=2, trials=9))
            settings = run_experiments.save_native_results(log, root / "results", "test compiler")
            self.assertEqual(settings, {"warmups": 2, "trials": 9})
            raw = run_experiments.read_summary(root / "results/raw.csv")
            summary = run_experiments.read_summary(root / "results/summary.csv")
            self.assertEqual(len(raw), 33)
            self.assertEqual(sum(row["stage"] == "measured" for row in raw), 27)
            self.assertEqual(sum(row["stage"] == "warmup" for row in raw), 6)
            self.assertEqual(len(summary), 3)
            self.assertTrue(all(int(row["trials"]) == 9 for row in summary))

    def test_empty_invalid_and_incomplete_output_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            log = root / "native.txt"
            log.write_text("", encoding="utf-8")
            with self.assertRaises(ValueError):
                run_experiments.save_native_results(log, root / "results", "test compiler")
            for field, invalid in (("cycles", 0), ("operation", "unknown"),
                                   ("ns_per_request", 999), ("trial", 2)):
                with self.subTest(field=field):
                    rows = native_samples()
                    rows[0][field] = invalid
                    write_log(log, rows)
                    with self.assertRaises(ValueError):
                        run_experiments.save_native_results(log, root / "results", "test compiler")
            write_log(log, native_samples()[:-1])
            with self.assertRaises(ValueError):
                run_experiments.save_native_results(log, root / "results", "test compiler")
            self.assertFalse((root / "results").exists())


if __name__ == "__main__":
    unittest.main()
