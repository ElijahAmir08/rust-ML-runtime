"""CPU-only checks for the launcher; benchmark correctness stays in its driver."""

from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "rust_kv_cache"))
import rust_kv_demo as demo  # noqa: E402


class DemoTests(unittest.TestCase):
    def test_quick_command_preserves_workload_and_interpreter(self):
        output = ROOT / "target/test-output"
        command = demo.benchmark_command(ROOT, output)
        self.assertEqual(
            command[:3],
            [sys.executable, "-B", str(ROOT / "rust_kv_cache/benchmark_manager.py")],
        )
        self.assertEqual(
            command[3:],
            [
                "--source-harness",
                "--blocks",
                "1",
                "128",
                "--iterations",
                "20",
                "--warmups",
                "1",
                "--trials",
                "3",
                "--seed",
                "263",
                "--decode-steps",
                "2",
                "--output",
                str(output),
            ],
        )

    def test_full_command_uses_documented_workload(self):
        command = demo.benchmark_command(ROOT, ROOT / "target/full", full=True)
        self.assertEqual(
            command[command.index("--blocks") + 1 : command.index("--iterations")],
            ["1", "4", "8", "32", "128"],
        )
        for flag, value in (
            ("--iterations", "300"),
            ("--warmups", "2"),
            ("--trials", "9"),
            ("--seed", "263"),
            ("--decode-steps", "2"),
        ):
            self.assertEqual(command[command.index(flag) + 1], value)

    def test_source_checkout_resolves_outside_working_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                mock.patch.dict(os.environ, {}, clear=True),
                mock.patch.object(demo.Path, "cwd", return_value=Path(directory)),
            ):
                self.assertEqual(demo.find_repository(), ROOT)

    def test_explicit_incomplete_checkout_has_submodule_advice(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "submodule sync"):
                demo.find_repository(directory)

    def test_help_does_not_load_extension(self):
        with (
            mock.patch.object(demo, "check_extension") as check,
            redirect_stdout(io.StringIO()),
        ):
            with self.assertRaises(SystemExit) as exit_result:
                demo.main(["--help"])
        self.assertEqual(exit_result.exception.code, 0)
        check.assert_not_called()

    def test_portable_help_runs_from_another_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, "-B", str(ROOT / "scripts/demo_kv.py"), "--help"],
                cwd=directory,
                capture_output=True,
                text=True,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--full", result.stdout)

    def test_missing_extension_has_build_advice(self):
        with mock.patch.object(
            demo.importlib, "import_module", side_effect=ModuleNotFoundError("missing")
        ):
            with self.assertRaisesRegex(ValueError, "maturin develop"):
                demo.check_extension()

    def test_old_extension_is_rejected(self):
        with mock.patch.object(
            demo.importlib,
            "import_module",
            return_value=SimpleNamespace(__version__="0.1.0", API_VERSION=1),
        ):
            with self.assertRaisesRegex(ValueError, "requires version 0.2.0 and API 2"):
                demo.check_extension()

    def test_incomplete_v2_binary_is_rejected(self):
        native = SimpleNamespace(
            __version__="0.2.0",
            API_VERSION=2,
            BUILD_PROFILE="release",
            NativeBlockPool=object,
        )
        with mock.patch.object(demo.importlib, "import_module", return_value=native):
            with self.assertRaisesRegex(ValueError, "final V2 prefix method"):
                demo.check_extension()

    def test_debug_extension_warns(self):
        native = SimpleNamespace(
            __version__="0.2.0",
            API_VERSION=2,
            BUILD_PROFILE="debug",
            NativeBlockPool=SimpleNamespace(cached_prefix_bytes=True),
        )
        errors = io.StringIO()
        with (
            mock.patch.object(demo.importlib, "import_module", return_value=native),
            redirect_stderr(errors),
            redirect_stdout(io.StringIO()),
        ):
            demo.check_extension()
        self.assertIn("WARNING", errors.getvalue())
        self.assertIn("--release", errors.getvalue())

    def test_existing_output_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "old.csv"
            marker.write_text("keep this data")
            with (
                mock.patch.object(demo, "check_extension") as check,
                mock.patch.object(demo.subprocess, "run") as run,
                redirect_stderr(io.StringIO()),
            ):
                result = demo.main(["--output", directory])
            self.assertEqual(result, 1)
            check.assert_not_called()
            run.assert_not_called()
            self.assertEqual(marker.read_text(), "keep this data")

    def test_subprocess_failure_is_propagated(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                mock.patch.object(demo, "check_extension"),
                mock.patch.object(
                    demo.subprocess, "run", return_value=SimpleNamespace(returncode=7)
                ) as run,
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                result = demo.main(["--output", str(Path(directory) / "new")])
            self.assertEqual(result, 7)
            self.assertEqual(run.call_args.kwargs["cwd"], ROOT)

    def test_launch_error_is_nonzero_and_readable(self):
        with tempfile.TemporaryDirectory() as directory:
            errors = io.StringIO()
            with (
                mock.patch.object(demo, "check_extension"),
                mock.patch.object(
                    demo.subprocess, "run", side_effect=OSError("cannot launch")
                ),
                redirect_stdout(io.StringIO()),
                redirect_stderr(errors),
            ):
                result = demo.main(["--output", str(Path(directory) / "new")])
            self.assertEqual(result, 1)
            self.assertIn("cannot launch", errors.getvalue())

    def test_relative_output_uses_invoking_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            previous = Path.cwd()
            try:
                os.chdir(directory)
                with (
                    mock.patch.object(demo, "check_extension"),
                    mock.patch.object(
                        demo.subprocess,
                        "run",
                        return_value=SimpleNamespace(returncode=7),
                    ) as run,
                    redirect_stdout(io.StringIO()),
                    redirect_stderr(io.StringIO()),
                ):
                    demo.main(["--output", "measurements"])
                command = run.call_args.args[0]
                self.assertEqual(
                    Path(command[-1]), (Path(directory) / "measurements").resolve()
                )
            finally:
                os.chdir(previous)

    def test_default_output_names_are_unique(self):
        with (
            mock.patch.object(demo, "check_extension"),
            mock.patch.object(
                demo.subprocess, "run", return_value=SimpleNamespace(returncode=7)
            ) as run,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            demo.main([])
            demo.main([])
        first = run.call_args_list[0].args[0][-1]
        second = run.call_args_list[1].args[0][-1]
        self.assertNotEqual(first, second)
        self.assertTrue(Path(first).name.startswith("demo-"))

    def test_summary_uses_measured_data(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "summary.csv").write_text(
                "operation,prompt_blocks,backend,median_ns_per_request_workflow\ncold_request,1,python,2000\ncold_request,1,rust,1000\n"
            )
            output = io.StringIO()
            with redirect_stdout(output):
                demo.print_summary(path)
            self.assertIn("2.00x", output.getvalue())
            self.assertIn(demo.MEASUREMENT_SCOPE, output.getvalue())


if __name__ == "__main__":
    unittest.main()
