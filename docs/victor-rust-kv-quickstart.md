# Victor: test the Rust KV-cache backend and reuse the Grafana experiments

> Historical V1 instructions. For current setup use [Reproducing results](REPRODUCING-RESULTS.md); for GPU/serving use [Victor's V2 guide](VICTOR-RUST-KV-V2-MORNING.md).

This package contains a Rust-backed replacement for CPU `BlockPool` bookkeeping
and the vLLM changes that select it. Python remains the default. The supported
Rust configuration is one plain full-attention cache group, including prefix
caching, without speculative decoding, KV connectors, context parallelism,
cache events, or optional block-residency metrics.

The Windows CPU checks passed, but normal vLLM tests and GPU inference have not
passed in the target environment yet. Run the gates below before a long job.
The CPU measurements do not guarantee an inference improvement; the warm
one-block manager case was slightly slower with Rust.

## 1. Get the published branch in the working installation

The project branch is `codex/rust-kv-cache-manager`. It includes the current
`finalizing-report` history and the completed Rust feature. The vLLM source is
on `codex/vllm-rust-kv-cache-manager` in the same GitHub repository, since the
existing `vcnardi524/vllm` fork denied write access. These branches have different
root trees: use the project branch at the project root and let the submodule
checkout select the vLLM commit. Do not switch the project root to the companion
vLLM branch. No new repository or fork is needed.

For the existing GPU installation, replace these paths and use a fresh local
review-branch name. Run this procedure **or** the offline bundle procedure in
section 2, then continue at section 3.

```bash
export REPO=/ABSOLUTE/PATH/TO/rust-ML-runtime
export MODEL=/ABSOLUTE/PATH/TO/local/Qwen2.5-7B-Instruct
export REVIEW_BRANCH=review/rust-kv-cache-victor-20261208
(
    set -euo pipefail
    test -d "$REPO/vllm/vllm"
    if [ -n "$(git -C "$REPO" status --porcelain --untracked-files=normal)" ] ||
       [ -n "$(git -C "$REPO/vllm" status --porcelain --untracked-files=normal)" ]; then
        echo "STOP: preserve and review the existing working-tree changes first."
        exit 1
    fi
    if git -C "$REPO" show-ref --verify --quiet "refs/heads/$REVIEW_BRANCH"; then
        echo "STOP: choose a fresh REVIEW_BRANCH or inspect the existing branch."
        exit 1
    fi
    BACKUP="backup/before-rust-kv-$(date -u +%Y%m%dT%H%M%SZ)"
    git -C "$REPO" branch "$BACKUP" HEAD
    git -C "$REPO/vllm" branch "$BACKUP" HEAD
    printf 'Starting commits preserved on %s in both repositories.\n' "$BACKUP"
    git -C "$REPO" fetch --no-tags --no-recurse-submodules \
        https://github.com/ElijahAmir08/rust-ML-runtime.git \
        refs/heads/codex/rust-kv-cache-manager:refs/remotes/kv-review/project
    git -C "$REPO" -c submodule.recurse=false switch -c "$REVIEW_BRANCH" \
        refs/remotes/kv-review/project
    git -C "$REPO" submodule sync -- vllm
    git -C "$REPO" submodule update --init --recursive -- vllm
    test "$(git -C "$REPO" rev-parse HEAD:vllm)" = \
         "$(git -C "$REPO/vllm" rev-parse HEAD)"
    git -C "$REPO" log -1 --oneline
    git -C "$REPO/vllm" log -1 --oneline
    git -C "$REPO" status --short
)
```

`submodule sync` changes this checkout's vLLM `origin` URL to the class
repository's companion history. `submodule update` checks out the exact commit
recorded by the project, usually with a detached HEAD; that is expected. Do not
use `submodule update --remote`, which would follow a moving branch instead.
The original branches and ignored GPU build artifacts are preserved. If a
command fails, inspect the checkout before continuing; do not force it.

For a separate source-only checkout, a shallow recursive clone is sufficient:

```bash
git clone --depth 1 --single-branch --branch codex/rust-kv-cache-manager \
    --recurse-submodules --shallow-submodules \
    https://github.com/ElijahAmir08/rust-ML-runtime.git rust-ML-runtime-rust-kv
cd rust-ML-runtime-rust-kv
git submodule status
```

This clone contains source, tests, documentation, and saved CPU results. It
still needs a supported Linux GPU environment, compiled vLLM libraries, cached
model, Rust toolchain, and the release extension built in section 3. For GPU
tests, the existing working installation is usually easier.

## 2. Alternative: import the December 7 offline package

Use the existing class repository, its initialized `vllm/` submodule, and the
existing working Linux CUDA/PyTorch environment. Do not create a fresh checkout
and assume it contains vLLM's ignored GPU build artifacts. These Git bundles
contain source commits, not CUDA libraries, a Python environment, model weights,
the workload trace, or the Rust toolchain. Do not copy a Windows `.venv` or `.pyd`
onto the cluster.

The instructions use Bash. Replace these paths once in the shell you will use:

```bash
export REPO=/ABSOLUTE/PATH/TO/rust-ML-runtime
export PACKAGE=/ABSOLUTE/PATH/TO/victor-rust-kv-package-2026-12-07.zip
export BUNDLE_DIR=/ABSOLUTE/PATH/TO/new-kv-handoff-directory
export MODEL=/ABSOLUTE/PATH/TO/local/Qwen2.5-7B-Instruct
export BUNDLE_REF=feature/rust-kv-cache-manager
export REVIEW_BRANCH=review/rust-kv-cache-victor-20261207
```

Keep `PACKAGE` and `BUNDLE_DIR` outside the repository. `MODEL` must be an
existing local model directory for the offline inference driver. The existing
workload experiments separately resolve `server.model` from their JSON files;
exporting `MODEL` does not override that configuration. Their configured
`Qwen/Qwen2.5-7B-Instruct` model must already be cached.

Extract into a new directory, without replacing an earlier handoff:

```bash
(
    set -euo pipefail
    test -f "$PACKAGE"
    test ! -e "$BUNDLE_DIR"
    mkdir -p "$BUNDLE_DIR"
    python3 -m zipfile -e "$PACKAGE" "$BUNDLE_DIR"
    python3 -m json.tool "$BUNDLE_DIR/manifest.json"
    sha256sum "$BUNDLE_DIR/parent-feature.bundle" "$BUNDLE_DIR/vllm-feature.bundle"
)
```

Compare the printed bundle hashes with `manifest.json`. The package also has
patches, commit logs, and an `updated-files/` overlay for inspection. Use the
bundle procedure below rather than copying that overlay over an unreviewed tree.

The bundled parent commit is the functional payload commit. A later local
packaging-only commit stores this ZIP in the feature branch. Keeping that later
commit out of its own bundle avoids a self-reference; it does not omit runtime
code or test instructions. `manifest.json` records the exact payload commits.

### Import the two local feature histories safely

The bundles need the existing parent history and initialized vLLM history. The
parent base is `edb037312f9e828a958ba0eb111db4f90ec62ef4`; the vLLM base is
`a26e8dc7ff2111a005144d775ecf9cebf56c45b2`. Bundle verification checks that the
required objects exist. Nothing here contacts GitHub or pushes a branch.

This block stops if either working tree has changes or the local review branch
already exists. Choose a fresh `REVIEW_BRANCH` if necessary; keep `BUNDLE_REF`
unchanged because it names the advertised branch inside the bundles. Existing
local feature branches are left alone. The block also creates backup refs for
the starting commits. If it
stops, inspect and preserve the existing work first; do not run `reset --hard`,
`clean`, or a forced checkout to get past it. Ignored GPU build artifacts are
left in place.

```bash
(
    set -euo pipefail
    test -d "$REPO/vllm/vllm"
    git -C "$REPO" status --short
    git -C "$REPO/vllm" status --short
    if [ -n "$(git -C "$REPO" status --porcelain --untracked-files=normal)" ] ||
       [ -n "$(git -C "$REPO/vllm" status --porcelain --untracked-files=normal)" ]; then
        echo "STOP: preserve and review the existing working-tree changes first."
        exit 1
    fi
    if git -C "$REPO" show-ref --verify --quiet "refs/heads/$REVIEW_BRANCH" ||
       git -C "$REPO/vllm" show-ref --verify --quiet "refs/heads/$REVIEW_BRANCH"; then
        echo "STOP: the review branch already exists; inspect it or choose a fresh REVIEW_BRANCH."
        exit 1
    fi
    git -C "$REPO" bundle verify "$BUNDLE_DIR/parent-feature.bundle"
    git -C "$REPO/vllm" bundle verify "$BUNDLE_DIR/vllm-feature.bundle"
    BACKUP="backup/before-rust-kv-$(date -u +%Y%m%dT%H%M%SZ)"
    git -C "$REPO" branch "$BACKUP" HEAD
    git -C "$REPO/vllm" branch "$BACKUP" HEAD
    printf 'Starting commits preserved on %s in both repositories.\n' "$BACKUP"
    git -C "$REPO" fetch --no-tags --no-recurse-submodules \
        "$BUNDLE_DIR/parent-feature.bundle" \
        "refs/heads/$BUNDLE_REF:refs/remotes/kv-handoff/parent"
    git -C "$REPO/vllm" fetch --no-tags --no-recurse-submodules \
        "$BUNDLE_DIR/vllm-feature.bundle" \
        "refs/heads/$BUNDLE_REF:refs/remotes/kv-handoff/vllm"
    git -C "$REPO" -c submodule.recurse=false switch -c "$REVIEW_BRANCH" \
        refs/remotes/kv-handoff/parent
    git -C "$REPO/vllm" switch -c "$REVIEW_BRANCH" refs/remotes/kv-handoff/vllm
    test "$(git -C "$REPO" rev-parse HEAD:vllm)" = \
         "$(git -C "$REPO/vllm" rev-parse HEAD)"
    git -C "$REPO" log -1 --oneline
    git -C "$REPO/vllm" log -1 --oneline
    git -C "$REPO" status --short
    git -C "$REPO/vllm" status --short
)
```

Both repositories should now be on the new review branch, with the parent
pointing to the imported vLLM commit. `main` and any earlier feature branches are
not modified. If a command failed partway
through, stop and inspect the branches; do not force the remaining commands.
These bundles are the original December 7 snapshot. They do not include the
December 8 merge of `finalizing-report`, Victor's added metrics, or the GitHub
checkout instructions above. Use section 1 for the current published branch;
the bundle procedure remains available for reproducing the original CPU study.

## 3. Build the Linux extension in the server's environment

The existing experiment JSON files use `server.venv = ../vllm/.venv`, relative to
`vllm_playground/`. Build into that same environment. If the actual server venv is
elsewhere, use its path consistently and verify the experiment configuration;
do not build into an unrelated parent `.venv`.

```bash
cd "$REPO"
source "$REPO/vllm/.venv/bin/activate"
export PYO3_PYTHON="$REPO/vllm/.venv/bin/python"
export PYTHONPATH="$REPO/vllm${PYTHONPATH:+:$PYTHONPATH}"
(
    set -euo pipefail
    python --version
    rustc --version
    cargo --version
    python -m maturin --version
    python -m maturin develop --manifest-path rust_kv_cache/Cargo.toml --release --locked
    python -c "import _rust_kv_cache as m; print(m.BUILD_PROFILE); assert m.BUILD_PROFILE == 'release'"
)
```

Use Python `>=3.10,<3.14` and a Rust/Cargo toolchain supporting edition 2024
(Rust 1.85 or newer). The local CPU validation used Rust/Cargo 1.99.1. The build
profile must print `release`.
If the build block fails, stop rather than continuing with an older installed
extension.

If Maturin is missing, prepare it on a node with package access, without replacing
the working Torch/CUDA installation:

```bash
uv pip install --python "$REPO/vllm/.venv/bin/python" --no-deps 'maturin>=1.16,<2'
```

Cargo may need its registry dependencies on the first build. Build on the login
node first if the environment is shared and GPU nodes have no internet. Use
`--offline` only after the required Cargo dependencies are cached. This Rust
extension does not require a GPU to compile.

The explicit `PYTHONPATH` must also remain exported when launching the server.
It selects the modified source, but does not supply missing vLLM CUDA build
artifacts. If imports fail, fix the existing source installation with its pinned
requirements rather than blindly reinstalling Torch or rebuilding another vLLM.

## 4. Run preflight and correctness checks on an allocated GPU node

Use Victor's normal GPU allocation, then activate the same environment and
export the same `REPO`, `MODEL`, and `PYTHONPATH` values in that shell. Verify the
assigned GPU is the intended V100 configuration. Do not run a competing server
on that GPU during these checks.

```bash
cd "$REPO"
source "$REPO/vllm/.venv/bin/activate"
export PYO3_PYTHON="$REPO/vllm/.venv/bin/python"
export PYTHONPATH="$REPO/vllm${PYTHONPATH:+:$PYTHONPATH}"
export CHECK_TAG="kv-check-$(date -u +%Y%m%dT%H%M%SZ)"
export CHECKS="$REPO/benchmarks/results/rust-kv-cache/$CHECK_TAG"
(
    set -euo pipefail
    test ! -e "$CHECKS"
    mkdir -p "$CHECKS"
    python -B rust_kv_cache/check_backend.py --backend python --require-cuda \
        --output "$CHECKS/backend-python.json"
    python -B rust_kv_cache/check_backend.py --backend rust --require-cuda \
        --output "$CHECKS/backend-rust.json"
    cargo test --manifest-path rust_kv_cache/Cargo.toml --locked
    python -B -m unittest discover -s rust_kv_cache/tests -v
    cd "$REPO/vllm"
    python -m pytest --noconftest -q tests/v1/core/test_rust_block_pool.py
)
```

The helper checks normal imports from the expected source directory, the actual
pool class/native owner, allocation, sharing, release, and the release binary
hash. `--require-cuda` is for a GPU node, not a login node without a GPU. The
helper does not inspect a separately running server or execute a model.

Expected counts for this payload are 15 Rust tests, 46 limited source-harness
checks, and **10 normal-import pytest cases**. The normal tests must actually
pass; missing-extension skips are not a pass. Stop on any failure before running
inference or the full workload.

## 5. Run a small real inference comparison

Use the same local model path and arguments for both processes. This smoke uses
an in-process, eager engine so the driver can inspect the actual pool. It is not
the same configuration as the HTTP serving experiment below.

```bash
cd "$REPO"
(
    set -euo pipefail
    test -d "$MODEL"
    python -B rust_kv_cache/benchmark_inference.py --backend python \
        --model "$MODEL" --prompt-lengths 16 128 --requests 4 --output-tokens 8 \
        --max-model-len 512 --warmups 1 --trials 3 --profile \
        --output "$CHECKS/inference-python"
    python -B rust_kv_cache/benchmark_inference.py --backend rust \
        --model "$MODEL" --prompt-lengths 16 128 --requests 4 --output-tokens 8 \
        --max-model-len 512 --warmups 1 --trials 3 --profile \
        --compare-to "$CHECKS/inference-python/outputs.json" \
        --output "$CHECKS/inference-rust"
)
```

The Rust process must report the Rust pool/native owner and an exact generated
token-ID comparison pass. Stop if outputs differ or either run fails. Do not
change comparison inputs merely to obtain a pass. Keep both output directories.
The driver disables downloads, records batch latency/throughput, and makes
separate CPU/CUDA traces. It does not infer TTFT, ITL, or GPU idle percentages
from batch latency.

## 6. Reuse the existing local workload simulator smoke

The current `smoke` and `baseline_v1` experiments use the existing model cache,
trace, server flags, and workload CSV format. The trace must already exist at
`vllm_playground/AzureLLMInferenceTrace_conv_1week.csv`.

Run these commands on the allocated GPU node, from the existing server venv.
`--local` starts and stops one server before the next command begins. Fresh tags
preserve the old results.

```bash
cd "$REPO/vllm_playground"
export RUN_TAG="rust-kv-$(date -u +%Y%m%dT%H%M%SZ)"
(
    set -euo pipefail
    test -f "$REPO/vllm_playground/AzureLLMInferenceTrace_conv_1week.csv"
    ./run.sh --dry-run smoke --only scheduler
    export VLLM_KV_CACHE_BACKEND=python
    ./run.sh --local smoke --only scheduler --tag "${RUN_TAG}_python"
    printf '%s\n' python > "results/smoke_${RUN_TAG}_python/scheduler/requested_backend.txt"
    cp "$CHECKS/backend-python.json" "results/smoke_${RUN_TAG}_python/scheduler/backend_check.json"
    export VLLM_KV_CACHE_BACKEND=rust
    ./run.sh --local smoke --only scheduler --tag "${RUN_TAG}_rust"
    printf '%s\n' rust > "results/smoke_${RUN_TAG}_rust/scheduler/requested_backend.txt"
    cp "$CHECKS/backend-rust.json" "results/smoke_${RUN_TAG}_rust/scheduler/backend_check.json"
    python - "$REPO" "$RUN_TAG" <<'PY'
import csv
import json
from pathlib import Path
import sys

repo, tag = Path(sys.argv[1]), sys.argv[2]
for backend in ("python", "rust"):
    folder = repo / "vllm_playground/results" / f"smoke_{tag}_{backend}" / "scheduler"
    proof = json.loads((folder / "backend_check.json").read_text())
    assert proof["backend"] == backend
    assert proof["vllm_source"] in (folder / "env.txt").read_text(), "Server environment imported another vLLM source"
    with (folder / "sweep_scheduler_summary.csv").open(newline="") as file:
        rows = list(csv.DictReader(file))
    assert rows, "No workload summary was produced"
    for row in rows:
        assert int(float(row["requests"])) > 0
        assert int(float(row["successes"])) == int(float(row["requests"])), "Request failures need investigation"
        lag_ms = float(row["client_max_lag_ms"])
        print(backend, "rate", row["rate"], "requests", row["requests"],
              "successes", row["successes"], "client_max_lag_ms", lag_ms)
        if lag_ms > 100:
            print("Diagnostic: client lag exceeds 100 ms; investigate its effect on latency.")
    print(backend, "source path and successful-request checks passed")
PY
)
```

Inspect both `server.log`, `env.txt`, and `server_config_lines.txt` files. The
Python path recorded in `env.txt` must match `vllm_source` in the corresponding
backend check. The helper is a separate normal-import manager check; copying its
record does not turn it into an inspection of the live server. The launcher
inherits the exported backend and Python path. Do not claim a Rust server run
if those settings or the source installation are uncertain.

Client lag is reported rather than treated as an allocator correctness failure.
The 100 ms message is a diagnostic reference, not a universal acceptance cutoff.
Investigate material client delay before attributing latency changes to vLLM.

These dashboards use ordinary Prometheus statistics, including queue length,
KV usage, prefix hits, and preemptions. Keep optional
`observability_config.kv_cache_metrics` and KV-cache events disabled. Those
per-block residency/event features are different from the ordinary `/metrics`
data and are unsupported by this Rust backend.

## 7. Submit the matched scheduler sweeps, sequentially

Only proceed after both local smokes pass. Run this from the normal Slurm
submission/login environment with the same exported `PYTHONPATH`. It submits
only the scheduler scenario, not every `baseline_v1` run. The Rust job depends
on successful completion of the Python job so the comparison jobs do not
compete with each other for GPU resources.

```bash
cd "$REPO/vllm_playground"
source "$REPO/vllm/.venv/bin/activate"
export PYTHONPATH="$REPO/vllm${PYTHONPATH:+:$PYTHONPATH}"
export SWEEP_TAG="rust-kv-sweep-$(date -u +%Y%m%dT%H%M%SZ)"
(
    set -euo pipefail
    ./run.sh --dry-run baseline_v1 --only scheduler
    export VLLM_KV_CACHE_BACKEND=python
    SUBMITTED=$(./run.sh baseline_v1 --only scheduler --tag "${SWEEP_TAG}_python")
    printf '%s\n' "$SUBMITTED"
    PY_JOB_ID=$(printf '%s\n' "$SUBMITTED" | awk 'NR == 1 {print $1}')
    [[ "$PY_JOB_ID" =~ ^[0-9]+$ ]] || { echo "STOP: inspect the submission output for the Python job ID"; exit 1; }
    printf '%s\n' python > "results/baseline_v1_${SWEEP_TAG}_python/scheduler/requested_backend.txt"
    cp "$CHECKS/backend-python.json" "results/baseline_v1_${SWEEP_TAG}_python/scheduler/backend_check.json"
    export VLLM_KV_CACHE_BACKEND=rust
    ./run.sh --after "$PY_JOB_ID" baseline_v1 --only scheduler --tag "${SWEEP_TAG}_rust"
    printf '%s\n' rust > "results/baseline_v1_${SWEEP_TAG}_rust/scheduler/requested_backend.txt"
    cp "$CHECKS/backend-rust.json" "results/baseline_v1_${SWEEP_TAG}_rust/scheduler/backend_check.json"
)
```

`run.sh` already uses Slurm `--export=ALL`; its job activates the configured
server venv before launching `vllm serve`. Do not unset the backend or Python
path in another wrapper. The dependency does not guarantee the same physical
GPU, clocks, or background load. Repeat in reversed order or on matched reserved
resources before treating small differences as convincing.

After both jobs finish, repeat the source-path, success-count, and client-lag
checks on their result folders. A zero Slurm exit status alone does not establish
that every HTTP request succeeded. Report the error counts and retain failed
requests in the raw CSVs; do not silently select only successful runs. Preserve
every setting except backend,
including seeds, rates, warm-up, model, context length, and scheduling mode.

## 8. Load the serving results into the existing Grafana dashboards

Copy the new `smoke_...` and `baseline_v1_...` experiment directories from the
cluster into the local project's `vllm_playground/results/`, preserving the
subdirectories and CSV names. Then set `REPO` to that local project path and use
the existing Docker/Grafana setup on the laptop:

```bash
cd "$REPO/vllm_playground/grafana"
RESULTS_DIR=../results docker compose up -d
RESULTS_DIR=../results docker compose run --rm loader
```

Open `http://localhost:3000` and compare the Python and Rust experiment tags in
two browser tabs or side by side. The Experiment selector takes one experiment
at a time. The Run selector can overlay multiple runs within that selected
experiment; it does not overlay separate Python/Rust experiment tags without a
dashboard change. Repeat the loader command after adding results. Docker images
and the plugin must already be cached or available for the first startup; this
is separate from the offline cluster jobs.

Keep the existing CSV pipeline unchanged. Grafana expects workload-simulator
`sweep_*_summary.csv` or `replay_*_summary.csv` plus the matching request/server
CSVs. The Rust component, manager, and offline-inference `raw.csv`/`summary.csv`
files use another schema and cannot be loaded into these dashboards directly.

The existing workload simulator generates random token-ID prompts, so prefix
cache hits should be near zero. These runs mostly test cold-prefix behavior,
not the all-hit prefix scan with the largest CPU microbenchmark gains. Compare
TTFT, latency, throughput, queueing, KV usage, failures, and client lag. Grafana
does not directly measure CPU manager time or GPU idle. Use the CPU/CUDA traces
for a separate critical-path analysis before claiming Rust reduced GPU waiting.

## 9. Keep the evidence and stop at failures

Keep the normal-test output, both backend-check JSON files, offline-inference
directories, complete workload result directories, experiment JSON, and server
logs. Report the parent/vLLM commit IDs and the native binary hash alongside the
actual V100/Python/Torch/CUDA configuration. Preserve slower cases too.

If source imports, normal tests, native selection, model execution, or output
equivalence fail, stop before full benchmarking and share the failure. Do not
substitute CPU-source-harness passes for those target-environment checks. No
normal vLLM or V100 pass is implied by receiving this package.
