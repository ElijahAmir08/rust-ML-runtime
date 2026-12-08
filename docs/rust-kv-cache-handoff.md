# Local Rust KV-cache feature handoff

Both repositories use `feature/rust-kv-cache-manager`. The implementation is
local only. No branch has been pushed, merged, or submitted as a pull request.

Victor should follow the [partner quickstart](victor-rust-kv-quickstart.md) for
the exact build, test, Slurm, local GPU, and Grafana commands.

The isolated checkout is under the ChatGPT workspace. It shares original local
Git objects; keep the source repositories until transferring the portable
bundles. The bundles are independent transfer artifacts containing the new
commits, with the existing base revisions as prerequisites.

## Revisions

| Repository | Base | Implementation commit |
| --- | --- | --- |
| Parent project | `edb037312f9e828a958ba0eb111db4f90ec62ef4` | `97922ced770782bd1d9afbf35c192e3a6dee0ce2` |
| vLLM submodule | `a26e8dc7ff2111a005144d775ecf9cebf56c45b2` | `374fdcd41cd38ff73b3406ee3305cc189bc4f075` |

A subsequent parent commit contains this report and measured results. The
archive's manifest records the final parent tip, full changed-file list, hashes,
and bundle contents without requiring a document to contain its own commit ID.

The parent feature records the vLLM implementation commit above. That commit is
not yet available to an instructor from GitHub. Do not publish or submit the
parent feature as reproducible until its submodule commit has been published
and its retrieval verified. Main still records the previous submodule revision.

## Review and local validation

Start with the [integration report](rust-kv-cache-integration-report.md) and
[build/test guide](../rust_kv_cache/README.md). The six primary CPU datasets and
test records are under
[`benchmarks/results/rust-kv-cache`](../benchmarks/results/rust-kv-cache/).

Completed checks: 15 Rust tests, 46 limited CPU source-harness checks, and 44
legacy FIFO checks. Normal vLLM test collection and GPU inference have not
passed. The source harness is not a replacement for those checks.

Standard pre-commit hooks are installed in the isolated repositories. Local
commits used an installed-tool offline hook running Ruff checks and formatting;
the full upstream hook/mypy suite was not run. Rust formatting and Clippy checks
were run separately. Commit messages retain AI-assistance attribution and use
the configured Git identity. Team review is still required before publication.

## Transfer the commits without publishing

The handoff contains `parent-feature.bundle` and `vllm-feature.bundle`. On a
machine already containing the class repository and its initialized vLLM base,
verify each bundle before importing. Substitute the actual bundle paths:

```bash
git bundle verify /path/to/parent-feature.bundle
git -C vllm bundle verify /path/to/vllm-feature.bundle
git fetch /path/to/parent-feature.bundle feature/rust-kv-cache-manager:feature/rust-kv-cache-manager
git -C vllm fetch /path/to/vllm-feature.bundle feature/rust-kv-cache-manager:feature/rust-kv-cache-manager
```

These commands create local feature refs and do not switch the current working
tree. If a feature branch already exists, inspect it before importing; do not
force-update it. Once the working trees are clean and reviewed, switch to the
feature branches in the parent and submodule. Avoid `submodule update --remote`,
which follows the configured tracking branch rather than the recorded feature
commit. No main branch or uncommitted work needs to be reset.

Build the Rust extension inside the target supported Linux vLLM environment.
Keep the working CUDA/PyTorch installation and verify that imports resolve to
the modified vLLM source. Do not copy the local Windows `.pyd` to Linux.

## Publication order, only after approval

1. Review the code and run the normal-import tests and inference smoke test in
   the target environment. Record actual outcomes and remaining limitations.
2. Have a maintainer with write access publish the vLLM feature branch to the
   existing `vcnardi524/vllm` fork. Do not create another repository or fork.
3. Verify that the published branch points to
   `374fdcd41cd38ff73b3406ee3305cc189bc4f075`, and that an instructor can fetch
   that commit without relying on the local object store.
4. Verify the parent gitlink with `git ls-tree HEAD vllm`. It must identify the
   published submodule commit. The feature's `.gitmodules` fetch URL uses HTTPS
   so reading a public fork does not require SSH credentials.
5. Only then publish the parent feature branch. Test a fresh recursive checkout
   before treating the handoff as externally reproducible. Merging remains a
   separate review decision.

No commands in this section were executed against remote repositories during
this implementation effort.

## Remaining environment approval

Normal vLLM collection stopped at missing `gguf`. Automatic approval review
rejected its network-backed installation, citing the earlier local-only scope,
including after the current task's installation permission was supplied. No
installation workaround was attempted. Further downloads require explicit
approval if local setup is to continue. A supported Python/platform and the
target V100 environment are also needed; installing that package alone does
not establish inference compatibility.
