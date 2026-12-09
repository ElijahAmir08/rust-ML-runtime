"""Safety checks for the orchestration wrapper; no GPU or vLLM imports."""

import contextlib
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from rust_kv_cache import run_v2_comparison as comparison


PARENT_COMMIT = "a" * 40
CHILD_COMMIT = "b" * 40


class ComparisonSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.write_repo(self.root, comparison.PARENT_BRANCH, PARENT_COMMIT)
        self.write_repo(self.root / "vllm", comparison.CHILD_BRANCH, CHILD_COMMIT)
        (self.root / ".gitmodules").write_text(
            '[submodule "vllm"]\nbranch = codex/vllm-rust-kv-cache-manager-v2\n',
            encoding="utf-8",
        )
        self.original_parent_gitlink = comparison.parent_gitlink
        gitlink = patch.object(comparison, "parent_gitlink", return_value=CHILD_COMMIT)
        gitlink.start()
        self.addCleanup(gitlink.stop)
        self.revisions = comparison.checkout_info(self.root)
        self.extension = self.root / "_rust_kv_cache.so"
        self.extension.write_bytes(b"unit-test fixture, not a real extension")

    def write_repo(self, repo, reference, commit):
        git_dir = repo / ".git"
        (git_dir / Path(reference).parent).mkdir(parents=True)
        (git_dir / "HEAD").write_text(f"ref: {reference}\n", encoding="utf-8")
        (git_dir / reference).write_text(commit + "\n", encoding="utf-8")

    def proof(self, backend="rust"):
        result = {
            "attestation_format": 1,
            "backend": backend,
            "pool_class": "vllm.v1.core.block_pool.BlockPool",
            "pid": 123,
            "vllm_source": str(self.root / "vllm/vllm/__init__.py"),
            "python_executable": str(self.root / "vllm/.venv/bin/python"),
            "parent_commit": PARENT_COMMIT,
            "vllm_commit": CHILD_COMMIT,
            "cuda_available": True,
            "runtime_source_sha256": {"vllm/vllm/v1/core/block_pool.py": "c" * 64},
            "configuration": {
                "num_gpu_blocks": 64,
                "enable_caching": True,
                "hash_block_size": 16,
            },
        }
        if backend == "rust":
            result.update(
                {
                    "pool_class": "vllm.v1.core.rust_block_pool.RustBlockPool",
                    "native_owner_class": "_rust_kv_cache.NativeBlockPool",
                    "native_api_version": 2,
                    "build_profile": "release",
                    "extension": str(self.extension),
                    "extension_sha256": hashlib.sha256(
                        self.extension.read_bytes()
                    ).hexdigest(),
                }
            )
        return result

    def attestations(self, *records):
        folder = self.root / "attestations"
        folder.mkdir(exist_ok=True)
        for index, record in enumerate(records):
            (folder / f"worker-{index}.json").write_text(
                json.dumps(record), encoding="utf-8"
            )
        return folder

    def test_v2_checkout_and_detached_child_are_accepted(self):
        (self.root / "vllm/.git/HEAD").write_text(CHILD_COMMIT, encoding="utf-8")
        actual = comparison.checkout_info(self.root)
        self.assertEqual(actual["parent"]["commit"], PARENT_COMMIT)
        self.assertIsNone(actual["vllm"]["reference"])

    def test_child_must_match_parent_gitlink(self):
        with patch.object(comparison, "parent_gitlink", return_value="c" * 40):
            with self.assertRaisesRegex(ValueError, "gitlink"):
                comparison.checkout_info(self.root)

    def test_detached_child_without_git_requires_tracked_or_explicit_pin(self):
        (self.root / "vllm/.git/HEAD").write_text(CHILD_COMMIT, encoding="utf-8")
        with patch.object(comparison, "parent_gitlink", return_value=None):
            with self.assertRaisesRegex(ValueError, "detached child requires"):
                comparison.checkout_info(self.root)
            comparison.checkout_info(self.root, expected_vllm=CHILD_COMMIT)
            (self.root / "rust_kv_cache").mkdir()
            manifest = self.root / "rust_kv_cache/v2-source-revisions.json"
            manifest.write_text(
                json.dumps({"vllm_commit": CHILD_COMMIT}), encoding="utf-8"
            )
            comparison.checkout_info(self.root)
            manifest.write_text(json.dumps({"vllm_commit": "c" * 40}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "revision manifest"):
                comparison.checkout_info(self.root)

    def test_parent_gitlink_uses_only_read_only_tree_query(self):
        with (
            patch.object(comparison.shutil, "which", return_value="fixture-git"),
            patch.object(comparison.subprocess, "run") as run,
        ):
            run.return_value.returncode = 0
            run.return_value.stdout = f"160000 commit {CHILD_COMMIT}\tvllm\n"
            self.assertEqual(self.original_parent_gitlink(self.root), CHILD_COMMIT)
            self.assertEqual(
                run.call_args.args[0],
                ["fixture-git", "-C", str(self.root), "ls-tree", "HEAD", "--", "vllm"],
            )
            run.return_value.stdout = ""
            with self.assertRaisesRegex(ValueError, "gitlink"):
                self.original_parent_gitlink(self.root)

    def test_review_branch_requires_exact_expected_revision(self):
        (self.root / ".git/HEAD").write_text(
            "ref: refs/heads/review/v2\n", encoding="utf-8"
        )
        (self.root / ".git/refs/heads/review").mkdir()
        (self.root / ".git/refs/heads/review/v2").write_text(
            PARENT_COMMIT, encoding="utf-8"
        )
        with self.assertRaisesRegex(ValueError, "V2 parent branch"):
            comparison.checkout_info(self.root)
        comparison.checkout_info(self.root, expected_parent=PARENT_COMMIT)
        with self.assertRaisesRegex(ValueError, "expect-parent"):
            comparison.checkout_info(self.root, expected_parent="c" * 40)

    def test_v1_submodule_branch_is_rejected(self):
        (self.root / ".gitmodules").write_text(
            '[submodule "vllm"]\nbranch = codex/vllm-rust-kv-cache-manager\n',
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "V2 companion"):
            comparison.checkout_info(self.root)

    def test_worktree_common_loose_reference_beats_stale_packed_reference(self):
        worktree = self.root / "worktree"
        worktree.mkdir()
        git_dir = self.root / "worktree-metadata"
        git_dir.mkdir()
        (worktree / ".git").write_text(
            "gitdir: ../worktree-metadata\n", encoding="utf-8"
        )
        (git_dir / "HEAD").write_text(
            f"ref: {comparison.PARENT_BRANCH}\n", encoding="utf-8"
        )
        (git_dir / "commondir").write_text("../.git\n", encoding="utf-8")
        (git_dir / "packed-refs").write_text(
            f"{'c' * 40} {comparison.PARENT_BRANCH}\n", encoding="utf-8"
        )
        self.assertEqual(comparison.read_head(worktree)["commit"], PARENT_COMMIT)

    def test_packed_refs_are_supported_without_git_executable(self):
        (self.root / ".git" / comparison.PARENT_BRANCH).unlink()
        (self.root / ".git/packed-refs").write_text(
            f"# pack-refs with: peeled\n{PARENT_COMMIT} {comparison.PARENT_BRANCH}\n",
            encoding="utf-8",
        )
        self.assertEqual(comparison.read_head(self.root)["commit"], PARENT_COMMIT)

    def test_preflight_removes_inherited_attestation_environment(self):
        env = comparison.command_environment(
            {comparison.ATTESTATION_ENV: "/old/proof", "PYTHONPATH": "old"},
            self.root,
            "rust",
        )
        self.assertNotIn(comparison.ATTESTATION_ENV, env)
        self.assertEqual(env["VLLM_KV_CACHE_BACKEND"], "rust")
        self.assertTrue(env["PYTHONPATH"].startswith(str(self.root / "vllm")))

    def test_workload_attestation_and_local_job_directory_are_explicit(self):
        destination = self.root / "proof"
        env = comparison.command_environment(
            {"SLURM_SUBMIT_DIR": "/old/submission"},
            self.root,
            "python",
            destination,
        )
        self.assertEqual(env[comparison.ATTESTATION_ENV], str(destination))
        self.assertEqual(env["SLURM_SUBMIT_DIR"], str(self.root / "vllm_playground"))

    def test_both_actual_pool_types_are_accepted(self):
        for backend in ("python", "rust"):
            comparison.validate_preflight(
                self.proof(backend), self.root, backend, self.revisions
            )

    def test_wrong_source_backend_class_revision_and_cuda_are_rejected(self):
        invalid_values = {
            "backend": "python",
            "vllm_source": str(self.root / "old-wheel.py"),
            "pool_class": "some_other_package.RustBlockPool",
            "parent_commit": "c" * 40,
            "vllm_commit": None,
            "cuda_available": False,
        }
        for field, value in invalid_values.items():
            with self.subTest(field=field):
                proof = self.proof()
                proof[field] = value
                with self.assertRaises(ValueError):
                    comparison.validate_preflight(
                        proof, self.root, "rust", self.revisions
                    )

    def test_v1_debug_or_unverified_native_build_is_rejected(self):
        for field, value in (
            ("native_api_version", 1),
            ("build_profile", "debug"),
            ("build_profile", None),
            ("native_owner_class", "dict"),
        ):
            with self.subTest(field=field, value=value):
                proof = self.proof()
                proof[field] = value
                with self.assertRaises(ValueError):
                    comparison.validate_preflight(
                        proof, self.root, "rust", self.revisions
                    )

    def test_changed_native_binary_is_rejected(self):
        proof = self.proof()
        self.extension.write_bytes(b"changed since preflight")
        with self.assertRaisesRegex(ValueError, "binary hash"):
            comparison.validate_preflight(proof, self.root, "rust", self.revisions)

    def test_runtime_source_hashes_are_required_and_validated(self):
        for value in (
            None,
            {},
            [],
            {"file.py": "invalid"},
            {"file.py": 123},
            {"": "c" * 64},
        ):
            with self.subTest(value=value):
                proof = self.proof()
                proof["runtime_source_sha256"] = value
                with self.assertRaisesRegex(ValueError, "source SHA-256"):
                    comparison.validate_preflight(
                        proof, self.root, "rust", self.revisions
                    )

    def test_missing_worker_attestation_is_rejected(self):
        folder = self.attestations()
        with self.assertRaisesRegex(ValueError, "No server-worker"):
            comparison.validate_attestations(
                folder, self.proof(), self.root, "rust", self.revisions
            )

    def test_matching_worker_attestation_is_accepted(self):
        proof = self.proof()
        record = dict(proof)
        record.pop("cuda_available")
        records = comparison.validate_attestations(
            self.attestations(record),
            proof,
            self.root,
            "rust",
            self.revisions,
        )
        self.assertEqual(records[0]["pid"], 123)

    def test_other_worker_binary_even_with_valid_hash_is_rejected(self):
        proof = self.proof()
        other = self.root / "another.so"
        other.write_bytes(self.extension.read_bytes())
        record = {**proof, "extension": str(other)}
        with self.assertRaisesRegex(ValueError, "another Rust binary"):
            comparison.validate_attestations(
                self.attestations(record),
                proof,
                self.root,
                "rust",
                self.revisions,
            )

    def test_worker_source_change_rejects_both_backends(self):
        for backend in ("python", "rust"):
            with self.subTest(backend=backend):
                proof = self.proof(backend)
                record = {
                    **proof,
                    "runtime_source_sha256": {
                        "vllm/vllm/v1/core/block_pool.py": "d" * 64
                    },
                }
                with self.assertRaisesRegex(ValueError, "different runtime source"):
                    comparison.validate_attestations(
                        self.attestations(record),
                        proof,
                        self.root,
                        backend,
                        self.revisions,
                    )

    def test_inconsistent_worker_pool_capacity_is_rejected(self):
        proof = self.proof()
        other = {
            **proof,
            "configuration": {**proof["configuration"], "num_gpu_blocks": 128},
        }
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            comparison.validate_attestations(
                self.attestations(proof, other),
                proof,
                self.root,
                "rust",
                self.revisions,
            )

    def test_normal_tests_must_run_without_skips_or_failures(self):
        path = self.root / "junit.xml"
        for count, failures, skipped in ((0, 0, 0), (10, 1, 0), (10, 0, 1)):
            with self.subTest(count=count, failures=failures, skipped=skipped):
                path.write_text(
                    f'<testsuites><testsuite tests="{count}" failures="{failures}" skipped="{skipped}" /></testsuites>',
                    encoding="utf-8",
                )
                with self.assertRaisesRegex(ValueError, "without skips"):
                    comparison.validate_test_report(path)
        path.write_text(
            '<testsuite tests="10" failures="0" errors="0" skipped="0" />',
            encoding="utf-8",
        )
        self.assertEqual(comparison.validate_test_report(path)["tests"], 10)

    def test_job_import_path_is_resolved_instead_of_compared_as_text(self):
        path = self.root / "env.txt"
        source = self.root / "vllm/vllm/__init__.py"
        spelling = self.root / "vllm/vllm/../vllm/__init__.py"
        path.write_text(
            f"vllm 0.18.1 {spelling} | torch 2.10 | torch cuda 12.9\n", encoding="utf-8"
        )
        comparison.validate_environment_log(path, source)
        path.write_text(
            "vllm 0.18.1 /old/wheel/__init__.py | torch 2.10\n", encoding="utf-8"
        )
        with self.assertRaisesRegex(ValueError, "another vLLM source"):
            comparison.validate_environment_log(path, source)

    def test_failed_smoke_requests_stop_but_saturation_failures_are_recorded(self):
        path = self.root / "sweep_scheduler_summary.csv"
        with path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(
                file,
                fieldnames=[
                    "requests",
                    "successes",
                    "rate",
                    "rep",
                    "client_max_lag_ms",
                ],
            )
            writer.writeheader()
            writer.writerow(
                {
                    "requests": 10,
                    "successes": 9,
                    "rate": 2,
                    "rep": 1,
                    "client_max_lag_ms": 200,
                }
            )
        with self.assertRaisesRegex(ValueError, "failed requests"):
            comparison.workload_summary(self.root, require_success=True)
        result = comparison.workload_summary(self.root, require_success=False)
        self.assertEqual(result[0]["failures"], 1)
        self.assertEqual(result[0]["client_max_lag_ms"], 200)

    def test_journal_refuses_existing_output(self):
        with self.assertRaises(FileExistsError):
            comparison.Journal(self.root, {})

    def test_nonzero_command_stops_and_records_failure_without_touching_old_logs(self):
        journal = comparison.Journal(self.root / "new-output", {})
        with patch.object(comparison.subprocess, "run") as run:
            run.return_value.returncode = 7
            with self.assertRaisesRegex(RuntimeError, "exit 7"):
                journal.run("failed", ["unused-command"], self.root, {})
        saved = json.loads(
            (journal.output / "comparison.json").read_text(encoding="utf-8")
        )
        self.assertEqual(saved["commands"][0]["returncode"], 7)
        with self.assertRaises(FileExistsError):
            journal.run("failed", ["unused-command"], self.root, {})

    def test_workload_command_uses_existing_local_scheduler_only_framework(self):
        command = comparison.workload_command(self.root, "smoke", "fresh", "rust")
        self.assertEqual(
            command[2:],
            ["--local", "smoke", "--only", "scheduler", "--tag", "fresh_rust"],
        )
        self.assertNotIn("sbatch", command)

    def test_default_plan_creates_no_outputs_and_starts_no_process(self):
        config_dir = self.root / "vllm_playground/experiments"
        config_dir.mkdir(parents=True)
        (config_dir / "smoke.json").write_text(
            json.dumps(
                {
                    "server": {"venv": "../vllm/.venv"},
                    "runs": [{"name": "scheduler", "mode": "sweep"}],
                }
            ),
            encoding="utf-8",
        )
        output = self.root / "must-not-exist"
        with (
            patch.object(comparison, "ROOT", self.root),
            patch.object(
                comparison.sys,
                "argv",
                [
                    "run_v2_comparison.py",
                    "--output",
                    str(output),
                    "--tag",
                    "fresh",
                ],
            ),
            patch.object(comparison.subprocess, "run") as run,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            comparison.main()
        run.assert_not_called()
        self.assertFalse(output.exists())

    def test_long_execution_requires_separate_opt_in(self):
        with patch.object(
            comparison.sys,
            "argv",
            ["run_v2_comparison.py", "--execute", "--mode", "scheduler"],
        ):
            with (
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as result,
            ):
                comparison.main()
        self.assertEqual(result.exception.code, 2)

    @unittest.skipUnless(os.name == "posix", "The workload runner executes on Linux")
    def test_job_preserves_explicit_worker_evidence_directory(self):
        bash = shutil.which("bash")
        if bash is None:
            self.skipTest("Bash is required to check job environment handling")
        source = (comparison.ROOT / "vllm_playground/slurms/_job.slurm").read_text(
            encoding="utf-8"
        )
        start = source.index('if [ -n "${VLLM_KV_CACHE_BACKEND:-}" ]; then')
        finish = source.index("\nfi", start) + len("\nfi")
        # Execute the actual job's startup-evidence stanza without starting a GPU server.
        stanza = source[start:finish]
        for explicit in (False, True):
            with self.subTest(explicit=explicit):
                run_dir = self.root / f"job-{explicit}"
                expected = (
                    self.root / "helper-worker" if explicit else run_dir / "kv_backend"
                )
                environment = os.environ.copy()
                environment.update(RUN_DIR=str(run_dir), VLLM_KV_CACHE_BACKEND="rust")
                environment.pop("VLLM_KV_CACHE_ATTESTATION_DIR", None)
                if explicit:
                    environment["VLLM_KV_CACHE_ATTESTATION_DIR"] = str(expected)
                result = subprocess.run(
                    [
                        bash,
                        "-c",
                        "set -eu\n"
                        + stanza
                        + '\nprintf "%s" "$VLLM_KV_CACHE_ATTESTATION_DIR"',
                    ],
                    env=environment,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, str(expected))
                self.assertTrue(expected.is_dir())

    @unittest.skipUnless(os.name == "posix", "The workload runner executes on Linux")
    def test_framework_local_provenance_survives_missing_git(self):
        bash = shutil.which("bash")
        if bash is None:
            self.skipTest("Bash is required to exercise the unchanged workload CLI")
        playground = self.root / "vllm_playground"
        (playground / "experiments").mkdir(parents=True)
        (playground / "slurms").mkdir()
        (playground / "experiments/smoke.json").write_text("{}", encoding="utf-8")
        (playground / "slurms/_job.slurm").write_text(
            "echo simulated-job-completed\n", encoding="utf-8"
        )
        shutil.copyfile(
            comparison.ROOT / "vllm_playground/run.sh", playground / "run.sh"
        )
        # Only the config resolver and the local job are stubbed. The actual
        # run.sh CLI, provenance block, output paths and pipeline execute.
        shell = """
git() { return 127; }
python3() {
    case "$*" in
        *--count) echo 1 ;;
        *--names) echo scheduler ;;
        *--run*) printf '%s\\n' 'RUN_NAME=scheduler' 'RUN_MODE=sweep' 'SIM_CMD=true' 'PRIME_CMD=' 'MODEL=fixture' 'MAX_MODEL_LEN=32' 'SERVE_ARGS=' 'VENV_PATH=../vllm/.venv' 'SEED=0' ;;
        *) return 1 ;;
    esac
}
export -f git python3
bash "$1" --local smoke --only scheduler --tag gitless
"""
        result = subprocess.run(
            [
                bash,
                "--noprofile",
                "--norc",
                "-c",
                shell,
                "test",
                (playground / "run.sh").as_posix(),
            ],
            cwd=playground,
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        folder = playground / "results/smoke_gitless/scheduler"
        self.assertIn(
            "Git status unavailable", (folder / "git.txt").read_text(encoding="utf-8")
        )
        self.assertIn(
            "simulated-job-completed",
            (folder / "local.out").read_text(encoding="utf-8"),
        )


if __name__ == "__main__":
    unittest.main()
