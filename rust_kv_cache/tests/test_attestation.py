"""Startup evidence and Git metadata checks; no server or GPU execution."""

import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "kv_attestation_under_test", ROOT / "vllm/vllm/v1/core/rust_kv_attestation.py"
)
ATTESTATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ATTESTATION)


class AttestationTests(unittest.TestCase):
    def test_real_cpu_pool_metadata_checks_class_and_native_artifact(self):
        from rust_kv_cache.test_support import (
            load_rust_adapter,
            load_source_environment,
        )

        source = load_source_environment()
        adapter = load_rust_adapter()
        for backend, pool_class in (
            ("python", source.pool.BlockPool),
            ("rust", adapter.RustBlockPool),
        ):
            pool = pool_class(9, True, 4)
            proof = ATTESTATION.pool_metadata(pool, backend)
            self.assertEqual(proof["backend"], backend)
            self.assertEqual(proof["configuration"]["num_gpu_blocks"], 9)
            self.assertEqual(proof["parent_commit"], ATTESTATION.read_git_head(ROOT))
            self.assertEqual(
                proof["vllm_commit"], ATTESTATION.read_git_head(ROOT / "vllm")
            )
            if backend == "rust":
                self.assertEqual(proof["native_api_version"], 2)
                self.assertEqual(proof["build_profile"], "release")
                self.assertTrue(Path(proof["extension"]).is_file())
                self.assertEqual(len(proof["extension_sha256"]), 64)
            with self.assertRaises(RuntimeError):
                ATTESTATION.pool_metadata(
                    pool, "rust" if backend == "python" else "python"
                )

    def test_detached_loose_packed_and_worktree_heads(self):
        revision = "a" * 40
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            git = root / ".git"
            git.mkdir()
            (git / "HEAD").write_text(revision + "\n")
            self.assertEqual(ATTESTATION.read_git_head(root), revision)
            (git / "HEAD").write_text("ref: refs/heads/example\n")
            (git / "packed-refs").write_text(revision + " refs/heads/example\n")
            self.assertEqual(ATTESTATION.read_git_head(root), revision)
            (git / "refs/heads").mkdir(parents=True)
            (git / "refs/heads/example").write_text("b" * 40 + "\n")
            self.assertEqual(ATTESTATION.read_git_head(root), "b" * 40)
            worktree = root / "worktree"
            worktree.mkdir()
            state = git / "worktrees/test"
            state.mkdir(parents=True)
            (worktree / ".git").write_text("gitdir: ../.git/worktrees/test\n")
            (state / "HEAD").write_text("ref: refs/heads/example\n")
            (state / "commondir").write_text("../..\n")
            self.assertEqual(ATTESTATION.read_git_head(worktree), "b" * 40)
            self.assertIsNone(ATTESTATION.read_git_head(root / "missing"))

    def test_unconfigured_attestation_does_no_work(self):
        with patch.dict(os.environ, {}, clear=True):
            with patch.object(ATTESTATION, "pool_metadata") as metadata:
                self.assertIsNone(ATTESTATION.write_backend_attestation(None, "rust"))
                metadata.assert_not_called()

    def test_enabled_records_are_unique_and_preserve_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch.dict(os.environ, {"VLLM_KV_CACHE_ATTESTATION_DIR": temporary}):
                proof = {"backend": "rust", "native_api_version": 2, "pid": os.getpid()}
                with patch.object(ATTESTATION, "pool_metadata", return_value=proof):
                    first = ATTESTATION.write_backend_attestation(None, "rust")
                    second = ATTESTATION.write_backend_attestation(None, "rust")
                self.assertNotEqual(first, second)
                self.assertEqual(json.loads(first.read_text()), proof)
                self.assertEqual(json.loads(second.read_text()), proof)

    def test_write_failure_stops_opt_in_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            occupied = Path(temporary) / "file"
            occupied.write_text("existing")
            with patch.dict(
                os.environ, {"VLLM_KV_CACHE_ATTESTATION_DIR": str(occupied)}
            ):
                with self.assertRaises(OSError):
                    ATTESTATION.write_backend_attestation(None, "rust")
            self.assertEqual(occupied.read_text(), "existing")


if __name__ == "__main__":
    unittest.main()
