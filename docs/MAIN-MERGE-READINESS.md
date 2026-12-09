# Main-branch merge readiness

This finalization branch prepares the existing Rust KV-cache V2 work for review.
It does not merge into `main`. Start with [reproduction instructions](REPRODUCING-RESULTS.md)
for installation, CPU experiments, tests, and the GPU workflow.

## Revisions and submodule publication

| Role | Branch | Revision |
| --- | --- | --- |
| Finalization parent | `codex/rust-kv-cache-manager-v2-finalize` | The checked-out commit; print it with `git rev-parse HEAD` |
| Validated launcher implementation | `codex/rust-kv-cache-manager-v2-finalize` | `fa1dfea532c355d403cee6c59b8b82f2f46287eb` |
| Validated integrated implementation | `codex/rust-kv-cache-manager-v2-finalize` | `86a0d64bd9026a82e3d416703c1734a1377939bc` |
| V2 parent starting point | `codex/rust-kv-cache-manager-v2` | `0219eabf0171528e4441151f1a977fe174905828` |
| Existing vLLM companion | `codex/vllm-rust-kv-cache-manager-v2` | `85f3b5fc47f9ce5248afda95e41b36ac0c1366cc` |
| Current assessed `main` | `main` | `c69d940952d4ae6d564cdd993e9b271c5b49c3f9` |
| Initial `main` snapshot | `main` | `edb037312f9e828a958ba0eb111db4f90ec62ef4` |

The finalization parent hash cannot be embedded in the same commit that contains
this document. Record `git rev-parse HEAD` with submitted results, or use the
exact published commit reported with the handoff. The parent tree itself records
the child hash; verify it with `git rev-parse HEAD:vllm` and
`git -C vllm rev-parse HEAD`.

No vLLM source change is required for finalization, so the existing child pin is
preserved and no unnecessary finalization companion branch is created. Its base
`a26e8dc7ff2111a005144d775ecf9cebf56c45b2` is an ancestor of the pinned child.

The child is published in the existing class repository:

```text
https://github.com/ElijahAmir08/rust-ML-runtime.git
```

That companion branch has the vLLM root tree and independent Git history. Do not
merge it into the parent project's root. `.gitmodules` supplies this HTTPS URL
and the V2 companion branch. Its URL must travel with the changed gitlink when
merging: the initial `main` snapshot used Victor's fork, which does not serve
our companion commit. Current `main` already includes V2's corrected URL and
child pin. For existing checkouts, run `git submodule sync --recursive`
before `git submodule update --init --recursive`; `sync` refreshes stale local
submodule URLs. The gitlink, rather than the optional branch setting, chooses
the exact source revision. Do not use `submodule update --remote` to reproduce
this version.

If a later change requires a new child commit, publish its authorized companion
branch first, verify remote retrieval, and publish the parent gitlink second.
The current child was already published before either parent V2 branch.

## What the eventual merge includes

While finalization was running, `main` advanced externally from the initial
snapshot to `c69d940952d4ae6d564cdd993e9b271c5b49c3f9` through PR #11. That
merge already includes V2 and additional contributor work. The finalization
branch incorporates that newer `main` into its own Codex branch, preserving
the externally published commits. It does not move, reset, or merge into `main`.

The imported work includes the FIFO/FFI layout under `ffi_testing/`, buffer
experiments, mock-GPU workloads, additional serving experiments and evidence,
prefix-cache reset between runs, and Grafana comparison dashboards. These are
retained alongside the Rust KV-cache crate and the new CPU demo. A mock-GPU
measurement is distinct from actual model inference and must remain labeled.

Finalization adds these entry points and guides:

- `scripts/demo_kv.py`, the installed `demo-kv` launcher, and lightweight tests.
- Minimal native-extension packaging changes needed for the console command.
- A concise root `README.md` with the CPU quick start.
- `docs/SERVING-AND-GRAFANA.md`, preserving the expanded serving and experiment
  instructions from current `main` while keeping the root landing page short.
- `docs/REPRODUCING-RESULTS.md` and `docs/RUST-KV-IMPLEMENTATION.md`.
- `docs/FINAL-DEMO.md` and this merge-readiness report.
- Small portability and documentation cleanup identified during review.

Inspect the final exact list instead of relying on this grouped description:

```bash
git diff --stat c69d940952d4ae6d564cdd993e9b271c5b49c3f9 HEAD
git diff --name-status 0219eabf0171528e4441151f1a977fe174905828 HEAD
git diff --submodule=log c69d940952d4ae6d564cdd993e9b271c5b49c3f9 HEAD -- .gitmodules vllm
```

The existing V2 provenance fix in `vllm_playground/run.sh` lets collection
continue when Git is unavailable on a GPU node. Newer `main` also adds its mock
and profiling flags and P/D support; those changes are retained. Finalization's
narrow `_job.slurm` adjustment must preserve an explicitly supplied
`VLLM_KV_CACHE_ATTESTATION_DIR`, using the per-run `kv_backend` directory only
as its default. This keeps both the comparison helper's evidence checks and
Victor's ordinary per-run backend proof working. It does not enable unsupported
P/D connectors in the Rust backend.

The relocated FIFO study also needed one Windows fix: importing its shared
benchmark helpers loaded `ffi_probe` before the runner's Maturin rebuild,
locking the native `.pyd`. The helpers now import the extension when creating
a Rust queue or inspecting its binary identity. Construction remains outside
the operation timers. A fresh-interpreter regression test checks the deferred
import and normal queue behavior. The Rust crate and FIFO API are unchanged.

## Hygiene and preservation checks

`.gitignore` excludes Cargo `target/` output, `.venv/` and `.venv-*/`
environments, Python bytecode, pytest/Ruff caches, and the downloaded Azure
trace. It does not hide the Rust/Python source, tests, or saved research results.
Previously tracked generated files require explicit removal; an ignore pattern
alone does not remove them from Git. Finalization removes the inherited tracked
`benchmarks/__pycache__/benchmark_vllm_queue.cpython-314.pyc`. The VSCode CMake
source setting now uses `${workspaceFolder}/vllm` instead of one user's desktop
path. A broken learning-log link is repaired without rewriting its entries.

Saved V1/V2 measurements, failed setup attempts, and successful validation logs
are meaningful research evidence and remain tracked. Their historical absolute
paths identify the measured environment; they are not installation defaults.
The V2 result directory keeps original bytes through `.gitattributes` so its
artifact SHA-256 manifests survive checkout. Shell and Slurm files use LF.
Historical V1 instructions remain identified as V1 and link to the current guide.

The audit found no native binaries, model weights, local virtual environments,
or Cargo build directories in tracked project files. A credential-pattern scan
of 544 tracked text files at the V2 starting point found no token or private-key
matches. This is a targeted check, not a claim of a formal security audit.

No historical benchmark output is overwritten by the launcher. Each run gets
a new output directory; an explicit existing output path is rejected. The demo
uses the current Python interpreter and executes the existing manager benchmark.

## Validation record

### Finalization checks

These checks were executed in clean Windows CPython 3.12 environments, using
Maturin 1.16 and a release build:

| Check | Executed outcome |
| --- | --- |
| Release `maturin develop` installation | Passed; `_rust_kv_cache` still imports as version `0.2.0`, API `2`, profile `release` |
| Installed `demo-kv --help` | Passed without CUDA |
| Installed quick demo and portable launcher | Both passed from outside the repository working directory |
| Noneditable wheel | Built and installed into a second clean environment; `demo-kv --repo <absolute-checkout> --quick` passed |
| Missing-extension error | Clear diagnostic and exit status 1 |
| Existing output directory | Refused with exit status 1; existing data retained |
| Native Rust suite | 20 passed |
| Complete Python unittest discovery before importing current `main` | 103 executed: 102 passed and one Linux-only Bash check skipped, including 16 new launcher tests |
| Windows discovery after current-main integration changes | 104 executed: 102 passed and two Linux-only Bash checks skipped |
| Full manager benchmark through `demo-kv --full` | Passed with block counts 1, 4, 8, 32, 128; 300 iterations; two warmups; nine trials; seed 263; two decode steps |
| Full pool benchmark | Passed with the same block counts, warmups, trials and seed, and 1,000 iterations |

The additional Linux-only check exercises the real Bash attestation-directory
stanza with both the per-run default and an explicit helper-supplied directory.
Its skip on Windows is not counted as a Bash execution pass; the post-integration
Linux execution remains to be recorded.

The first clean-environment Python run encountered three harness errors because
pytest was missing. The test dependency is now documented and available through
the package's optional `test` extra. After installing it, the complete discovery
run produced the result above. This setup failure is not counted as a successful
test run.

The new measured outputs are under
[`finalization-python312-windows`](../benchmarks/results/rust-kv-cache-v2/finalization-python312-windows/).
They demonstrate reproduction with Python 3.12; do not compare their timings
directly with historical Python 3.14 V1/V2 measurements. Each output preserves
raw samples, summary statistics, configuration, source identity, and extension
metadata. Existing result directories were not reused.

The corresponding reproducibility checks include:

```bash
python -m maturin develop --manifest-path rust_kv_cache/Cargo.toml --release --locked
python -c "import _rust_kv_cache as m; print(m.__version__, m.API_VERSION, m.BUILD_PROFILE)"
cargo test --manifest-path rust_kv_cache/Cargo.toml --locked
python -B -m unittest discover -s rust_kv_cache/tests -v
demo-kv --help
```

For new quick or full benchmark runs, use the commands and fresh-output naming
in [REPRODUCING-RESULTS.md](REPRODUCING-RESULTS.md).

A fresh recursive GitHub clone of launcher implementation `fa1dfea532c355d403cee6c59b8b82f2f46287eb`
retrieved the complete pinned child. A new Python 3.12 environment in that clone
successfully built the release extension, ran the installed quick demo, and
executed all 103 Python tests (102 passed, one Linux-only skip). No local-source
or prebuilt-wheel shortcut was used for that installation.
This clone predates incorporation of current `main`; it proves that launcher
installation, rather than final merged-tree compatibility.

Linux validation used a separate Ubuntu WSL environment, Python 3.12.3,
Maturin 1.16, and an isolated Zig linker because this host lacks a system C
compiler. Release installation, installed/portable demos from an unrelated
working directory, and all 103 Python tests passed with no skips. Setting
`VIRTUAL_ENV` to that Linux environment resolved an initial Maturin environment
autodetection error; the Windows environment was not reused on Linux.

Before incorporating current `main`, the original Windows FIFO reproduction
also passed: six scheduler and two
native-example Rust tests, 23 extension tests, and 13 benchmark tests. The
quick study runner completed all nine commands with exit status zero, including
queue, bulk simulation, native, and interleaved experiments. Its saved source
and binary hashes were checked. These are reproduction checks, not new claims
about performance or normal vLLM integration.

The [finalization evidence](../benchmarks/results/rust-kv-cache-v2/finalization-python312-windows/README.md)
records these commands, results, metadata checks, and their limitations. The
retained V2 evidence below describes separately completed normal-package and
GPU validation; those heavier scopes were not rerun for documentation/launcher
finalization. No Rust KV block-pool implementation or vLLM submodule source was
changed by this task.

After incorporating current `main`, the Windows KV-cache suite passed again:
104 executed, 102 passed, and two Linux-only checks skipped. Linux ran all
104 successfully with no skips, including both real Bash integration checks.
Syntax checks passed for `run.sh`, `_job.slurm`, and nine Bash blocks in the
updated guide. Dry runs of the actual `smoke` and `baseline_v1` scheduler
configurations passed without launching a job or server.

The relocated Windows FIFO implementation passed six scheduler and two native
Rust tests, 52 extension tests (including NumPy buffer cases), and 19 benchmark
tests. The quick study completed all nine commands and saved 684 raw rows and
150 summaries with verified source/binary hashes. Its initial DLL-lock and
deferred-metadata-import failures are retained separately from the successful
run. The [post-integration record](../benchmarks/results/rust-kv-cache-v2/finalization-current-main/README.md)
preserves those outcomes.

A second fresh recursive GitHub clone retrieved integrated implementation
`86a0d64bd9026a82e3d416703c1734a1377939bc` and child
`85f3b5fc47f9ce5248afda95e41b36ac0c1366cc`. A new Windows Python 3.12
environment built the extension from source in release mode, ran the installed
quick demo, and passed the complete 104-test discovery (102 passed, two
Linux-only skips). The clone contains the relocated FIFO source and complete
vLLM integration. Raw installation, demo, test and metadata records are saved
under the post-integration evidence's `published-checkout/` directory. The final
documentation commit does not change the validated production code.

### Retained V2 implementation evidence

The V2 [validation record](../benchmarks/results/rust-kv-cache-v2/validation/README.md)
records the separately executed scopes:

| Scope | Recorded outcome |
| --- | --- |
| Native Rust | 20 passed on Windows and 20 on Linux |
| Windows Python | 86 passed, one Linux-only Bash check skipped |
| Linux orchestration | 29 passed, no skips |
| Normal vLLM package | 86 executions passed, no skips or failures |
| Local CUDA | Tiny random Qwen2 on RTX 2080 Ti; exact Python/Rust output-token match, cached-prefix reuse, and complete block release |

The saved CUDA result is actual forward/decode correctness evidence in a
restricted configuration. It does not establish V100/Qwen2.5-7B serving
performance. Target HTTP serving, the full scheduler comparison, Grafana
ingestion of target results, and CPU/GPU timeline analysis remain unverified.
Normal package and model tests need the supported Linux/vLLM environment;
the Windows CPU source harness does not establish those integration results.

## Read-only merge assessment

The initial read-only assessment against
`edb037312f9e828a958ba0eb111db4f90ec62ef4` had no conflicts. After `main`
advanced, its merge-base with the finalization branch was V2 commit
`0219eabf0171528e4441151f1a977fe174905828`. A read-only merge of current
`main` with the launcher-only commit `fa1dfea532c355d403cee6c59b8b82f2f46287eb`
also reported no conflicts.

Once the finalization documentation was included, importing current `main`
reported one conflicting file: `README.md`. Both versions had changed its
introductory and quick-start material. The preservation resolution is the
concise CPU-demo landing page plus a link to the full main-branch instructions
retained in `docs/SERVING-AND-GRAFANA.md`. The older layout's FIFO instructions
must follow the retained `ffi_testing/` relocation, and Grafana instructions
must retain the newer comparison and overlay capabilities. No contributor's
source or experimental results are discarded to resolve this conflict.

The README conflict was resolved with the preservation approach above.
Integration commit `86a0d64bd9026a82e3d416703c1734a1377939bc` exists only on
the Codex finalization branch. Current assessed main is its ancestor, and
`git merge-tree --write-tree origin/main HEAD` passed again with exit status
zero and no conflicts. The integrated GitHub checkout and installation were
verified as described above. No unresolved merge entries remain. This makes
the assessed version ready for owner review; it does not advance main.

If `main` advances again, reassess `.gitmodules`, the `vllm` gitlink,
`README.md`, `.gitignore`, and overlapping documentation or packaging changes.
Keep a remotely available child revision and its serving URL together; do not
resolve a submodule conflict by selecting an unpublished SHA or switching
backends silently.

## Recommended manual merge procedure

These commands are for the owner to execute **after review**. Finalization does
not execute them. Use a clean checkout and a fresh review branch name; stop if
Git reports existing changes or a name collision.

```bash
git status --short
git fetch origin
git switch -c codex/kv-v2-main-review origin/main
git merge --no-ff origin/codex/rust-kv-cache-manager-v2-finalize
git submodule sync --recursive
git submodule update --init --recursive
git rev-parse HEAD:vllm
git -C vllm rev-parse HEAD
```

Inspect the merge diff and follow [REPRODUCING-RESULTS.md](REPRODUCING-RESULTS.md)
to build the release extension, run `demo-kv`, and execute the relevant tests.
Verify the two printed child hashes agree. If there are conflicts, resolve them
on this review branch before considering `main`; do not discard source or
experimental evidence merely to obtain a clean merge.

Once the review branch is approved and current `origin/main` is still an
ancestor of it, the owner can advance `main` without creating another merge:

```bash
git switch main
git merge --ff-only origin/main
git merge --ff-only codex/kv-v2-main-review
git submodule sync --recursive
git submodule update --init --recursive
# Review the final tree and tests before publishing:
git push origin main
```

If either fast-forward check fails, stop and reassess the new upstream work.
There is no force push, reset, or destructive cleanup in this procedure.

## Branch safety

All task edits and new results belong to the isolated finalization worktree or
its owned build/result directories. This task does not modify `main`,
`finalizing-report`, Victor's branches, or the original V1/V2 branch tips.
The observed `main` advance was an external contributor merge and is preserved,
not reverted. Importing it into the Codex finalization branch does not change
its published tip.
Only the newly created Codex finalization parent branch may be published.
The existing child pin is retained. No historical result deletion or rewrite
is part of the finalization procedure.
