"""Saved-result comparison contracts; no native code or benchmarks are run."""

import csv
import json
from pathlib import Path
import tempfile
import unittest

from rust_kv_cache import summarize_v2


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def run_directory(
        self, name, python=100, rust=50, kind="pool", sizes=None, extra=False
    ):
        directory = self.root / name
        directory.mkdir()
        sizes = sizes or [1]
        specification = summarize_v2.KINDS[kind]
        arguments = {
            "iterations": 20,
            "warmups": 2,
            "trials": 3,
            "pool_blocks": 33,
            specification["argument"]: sizes,
            "seed": 263,
            "output": name,
            "source_harness": True,
        }
        if kind == "manager":
            arguments["decode_steps"] = 2
        metadata = {
            "python": "same Python build",
            "platform": "same platform",
            "processor": "same processor",
            "build_profile": "release",
            "source_harness": True,
            "correctness": "state and output checks passed",
            "source_sha256": {"source": name},
            "arguments": arguments,
        }
        (directory / "environment.json").write_text(
            json.dumps(metadata), encoding="utf-8"
        )
        metric = specification["metric"]
        rows = []
        for operation in ["allocate", "evict"] if extra else ["allocate"]:
            for size in sorted(set(sizes)):
                for backend, median in (("python", python), ("rust", rust)):
                    rows.append(
                        {
                            "operation": operation,
                            specification["size"]: size,
                            "backend": backend,
                            "trials": 3,
                            f"median_{metric}": median,
                            f"q1_{metric}": median * 0.9,
                            f"q3_{metric}": median * 1.1,
                        }
                    )
        with (directory / "summary.csv").open(
            "w", newline="", encoding="utf-8"
        ) as file:
            writer = csv.DictWriter(file, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        return directory

    def change_metadata(self, directory, field, value):
        path = directory / "environment.json"
        metadata = json.loads(path.read_text(encoding="utf-8"))
        metadata[field] = value
        path.write_text(json.dumps(metadata), encoding="utf-8")

    def test_process_medians_are_not_pooled_with_trial_quartiles(self):
        v1 = [self.run_directory("v1a", 100, 50), self.run_directory("v1b", 120, 60)]
        v2 = [self.run_directory("v2a", 110, 40), self.run_directory("v2b", 130, 50)]
        report = summarize_v2.analyze(v1, v2, "pool")
        row = report["comparison"][0]
        self.assertEqual(row["python_v1_ns"], 110)
        self.assertEqual(row["rust_v1_ns"], 55)
        self.assertEqual(row["python_v2_ns"], 120)
        self.assertEqual(row["rust_v2_ns"], 45)
        self.assertAlmostEqual(row["rust_v1_over_rust_v2"], 55 / 45)
        self.assertEqual(row["rust_v1_over_rust_v2_all_pairs_min"], 1)
        self.assertEqual(row["rust_v1_over_rust_v2_all_pairs_max"], 1.5)
        self.assertEqual(report["runs"][0]["label"], "v1-1")
        self.assertEqual(report["runs"][0]["summaries"][0]["python"]["q1_ns"], 90)
        self.assertIn("v1-1", summarize_v2.markdown(report))

    def test_missing_v1_eviction_is_explicit_and_regressions_remain_visible(self):
        v1 = self.run_directory("v1")
        v2 = self.run_directory("v2", rust=150, extra=True)
        report = summarize_v2.analyze([v1], [v2], "pool")
        self.assertEqual(len(report["comparison"]), 1)
        self.assertEqual(
            report["excluded_cases"],
            [{"operation": "evict", "size": 1, "missing_from": ["v1-1"]}],
        )
        self.assertLess(report["comparison"][0]["rust_v1_over_rust_v2"], 1)
        text = summarize_v2.markdown(report)
        self.assertIn("not measured in v1-1", text)
        self.assertIn("size 1: Rust V1 / Rust V2 = 0.3333", text)

    def test_environment_and_argument_mismatches_are_rejected(self):
        for field, value in (
            ("python", "another build"),
            ("platform", "another OS"),
            ("processor", "another CPU"),
            ("build_profile", "debug"),
        ):
            with self.subTest(field=field):
                v1 = self.run_directory("v1-" + field)
                v2 = self.run_directory("v2-" + field)
                self.change_metadata(v2, field, value)
                with self.assertRaises(ValueError):
                    summarize_v2.analyze([v1], [v2], "pool")
        v1 = self.run_directory("v1-iterations")
        v2 = self.run_directory("v2-iterations")
        path = v2 / "environment.json"
        metadata = json.loads(path.read_text())
        metadata["arguments"]["iterations"] = 21
        path.write_text(json.dumps(metadata))
        with self.assertRaisesRegex(ValueError, "arguments differ"):
            summarize_v2.analyze([v1], [v2], "pool")

    def test_output_seed_sources_and_size_order_do_not_change_the_contract(self):
        v1 = self.run_directory("v1", sizes=[1, 8])
        v2 = self.run_directory("v2", sizes=[8, 1, 8])
        path = v2 / "environment.json"
        metadata = json.loads(path.read_text())
        metadata["arguments"]["seed"] = 264
        path.write_text(json.dumps(metadata))
        report = summarize_v2.analyze([v1], [v2], "pool")
        self.assertEqual(len(report["comparison"]), 2)
        self.assertEqual(report["comparison_contract"]["batches"], [1, 8])

    def test_manager_decode_steps_and_summary_kind_are_checked(self):
        v1 = self.run_directory("v1", kind="manager")
        v2 = self.run_directory("v2", kind="manager")
        report = summarize_v2.analyze([v1], [v2], "manager")
        self.assertEqual(report["comparison_contract"]["decode_steps"], 2)
        with self.assertRaises(ValueError):
            summarize_v2.analyze([v1], [v2], "pool")
        path = v2 / "environment.json"
        metadata = json.loads(path.read_text())
        metadata["arguments"]["decode_steps"] = 3
        path.write_text(json.dumps(metadata))
        with self.assertRaisesRegex(ValueError, "arguments differ"):
            summarize_v2.analyze([v1], [v2], "manager")
        for directory in (v1, v2):
            path = directory / "environment.json"
            metadata = json.loads(path.read_text())
            metadata["arguments"]["decode_steps"] = 0
            path.write_text(json.dumps(metadata))
        report = summarize_v2.analyze([v1], [v2], "manager")
        self.assertEqual(report["comparison_contract"]["decode_steps"], 0)

    def test_duplicate_runs_invalid_summaries_and_failed_correctness_are_rejected(self):
        v1 = self.run_directory("v1")
        v2 = self.run_directory("v2")
        with self.assertRaisesRegex(ValueError, "multiple process runs"):
            summarize_v2.analyze([v1, v1], [v2], "pool")
        self.change_metadata(v2, "correctness", "failed")
        with self.assertRaisesRegex(ValueError, "correctness"):
            summarize_v2.analyze([v1], [v2], "pool")
        self.change_metadata(v2, "correctness", "checks passed")
        path = v2 / "summary.csv"
        text = path.read_text()
        path.write_text(text + text.splitlines()[1] + "\n")
        with self.assertRaisesRegex(ValueError, "duplicate summary"):
            summarize_v2.analyze([v1], [v2], "pool")

    def test_output_is_complete_and_cannot_overwrite_existing_results(self):
        v1 = self.run_directory("v1")
        v2 = self.run_directory("v2")
        report = summarize_v2.analyze([v1], [v2], "pool")
        output = self.root / "analysis"
        summarize_v2.write_results(report, output)
        self.assertEqual(
            {path.name for path in output.iterdir()},
            {"comparison.csv", "summary.json", "comparison.md"},
        )
        saved = json.loads((output / "summary.json").read_text())
        self.assertEqual(
            saved["runs"][0]["summaries"][0]["python"]["q3_ns"], 110.00000000000001
        )
        with self.assertRaises(FileExistsError):
            summarize_v2.write_results(report, output)
        with self.assertRaisesRegex(ValueError, "outside the input"):
            summarize_v2.write_results(report, v1 / "analysis")


if __name__ == "__main__":
    unittest.main()
