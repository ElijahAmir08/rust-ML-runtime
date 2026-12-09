# Victor: run the Rust KV-cache V2 comparison

Use the existing Linux V100 installation and cached Qwen2.5-7B-Instruct model.
The sequence below builds the small Rust extension, checks correctness, and
reuses the existing HTTP workloads and Grafana dashboards. Start with the smoke
checks. A CPU component improvement does not establish an inference speedup.
For a CPU-only Windows demonstration, use
[Reproducing the results](REPRODUCING-RESULTS.md). This guide covers the Linux
GPU environment. The broader serving experiments are described in
[Serving and Grafana](SERVING-AND-GRAFANA.md).

## A. What V2 changes

V2 keeps a persistent Rust owner for block metadata, reference counts, the free
list, and the prefix-cache map. It adds single-block fast paths for allocation,
touching, freeing, and cache lookup; reuses native validation buffers; and moves
remaining multi-block eviction-count checks into one native operation. Prefix
lookup can inspect Python hash bytes directly instead of first converting the
whole candidate list into Rust vectors. Python block views retain stable object
identity; request handling and GPU tensor storage remain in vLLM.

Python remains the default. Select Rust with `VLLM_KV_CACHE_BACKEND=rust`.
The adapter requires a rebuilt **API version 2** extension (`0.2.0`). An old V1
binary fails explicitly. When requested, the real server worker writes startup
evidence showing its actual pool class, source checkout, revision IDs, runtime
Python source hashes, native binary hash, and cache configuration. Worker source
hashes must match the preflight, including when HEAD is unchanged after an edit.
Setting an environment variable by itself
is insufficient proof that the server selected Rust.

The supported Rust configuration is one plain `FullAttentionSpec` cache group,
with prefix caching either enabled or disabled. Sliding-window/chunked-local
attention, hybrid cache groups, speculative decoding, KV connectors, context
parallelism, cache events, and optional block-residency metrics are rejected.
Ordinary serving Prometheus metrics remain available.

See the [V2 report](rust-kv-cache-v2-report.md) for the final CPU measurements
and validation record. Local validation includes 20 Rust tests and 86 normal
vLLM test executions. A tiny random-weight Qwen2 model also completed real
CUDA prefill/decode on an RTX 2080 Ti: Python/Rust token IDs matched, repeated
requests reused cached prefixes, and all usable blocks were released. Both the
fixture helper and the actual offline inference driver were exercised.
**Qwen2.5-7B on V100 and the full HTTP/Grafana comparison remain unverified.**
The local correctness result does not establish target inference performance;
run the gates below in the existing target environment.

## B. Exact checkout instructions

The finalized project branch and its unchanged V2 companion are in the existing
class repository:

| Checkout | Branch |
|---|---|
| Project root | `codex/rust-kv-cache-manager-v2-finalize` |
| vLLM submodule | `codex/vllm-rust-kv-cache-manager-v2` |

The companion vLLM branch has its own root tree and history. Do not check it out
at the project root. The parent pins the required child commit; use
`submodule update`, without `--remote`.

For the working GPU installation, use a clean working tree and a fresh local
review branch. These commands preserve the original branch tips and ignored
GPU build files. They stop on existing changes or branch-name collisions.

```bash
export REPO=/ABSOLUTE/PATH/TO/rust-ML-runtime
export MODEL=/ABSOLUTE/PATH/TO/local/Qwen2.5-7B-Instruct
export REVIEW_BRANCH=codex/victor-kv-v2-finalize-review-20261208
export BACKUP_BRANCH=codex/victor-before-kv-v2-finalize-20261208
(
    set -euo pipefail
    test -d "$REPO/vllm/vllm"
    test -z "$(git -C "$REPO" status --porcelain --untracked-files=normal)"
    test -z "$(git -C "$REPO/vllm" status --porcelain --untracked-files=normal)"
    if git -C "$REPO" show-ref --verify --quiet "refs/heads/$REVIEW_BRANCH" ||
       git -C "$REPO" show-ref --verify --quiet "refs/heads/$BACKUP_BRANCH" ||
       git -C "$REPO/vllm" show-ref --verify --quiet "refs/heads/$BACKUP_BRANCH"; then
        echo 'STOP: choose fresh review/backup names.'
        exit 1
    fi
    git -C "$REPO" branch "$BACKUP_BRANCH" HEAD
    git -C "$REPO/vllm" branch "$BACKUP_BRANCH" HEAD
    git -C "$REPO" fetch --no-tags --no-recurse-submodules \
        https://github.com/ElijahAmir08/rust-ML-runtime.git \
        refs/heads/codex/rust-kv-cache-manager-v2-finalize:refs/remotes/kv-v2/project
    git -C "$REPO" -c submodule.recurse=false switch -c "$REVIEW_BRANCH" \
        refs/remotes/kv-v2/project
    git -C "$REPO" submodule sync -- vllm
    git -C "$REPO" submodule update --init --recursive -- vllm
    test "$(git -C "$REPO" rev-parse HEAD:vllm)" = \
         "$(git -C "$REPO/vllm" rev-parse HEAD)"
    git -C "$REPO" log -1 --oneline
    git -C "$REPO/vllm" log -1 --oneline
)
export PARENT_SHA=$(git -C "$REPO" rev-parse HEAD)
export VLLM_SHA=$(git -C "$REPO/vllm" rev-parse HEAD)
printf 'Project: %s\nvLLM: %s\n' "$PARENT_SHA" "$VLLM_SHA"
```

If a command stops, inspect the checkout before continuing. `submodule sync`
sets this checkout's child remote to the class repository. A detached child
HEAD after `submodule update` is expected. The helper accepts a review branch
when the exact `--expect-parent` and `--expect-vllm` pins above are supplied.
It checks the parent's recorded child gitlink when Git is available. On nodes
without Git, the tracked `rust_kv_cache/v2-source-revisions.json` supplies the
expected child commit; an explicit child pin is required if that file is absent.

A separate source-only clone is also possible:

```bash
git clone --depth 1 --single-branch --branch codex/rust-kv-cache-manager-v2-finalize \
    --recurse-submodules --shallow-submodules \
    https://github.com/ElijahAmir08/rust-ML-runtime.git rust-ML-runtime-kv-v2-finalized
```

**A fresh clone and an existing Python venv are not sufficient by themselves.**
The modified source tree also needs the matching ignored vLLM CUDA extensions
(for example `vllm/_C*.so`). Reusing the existing GPU checkout above usually
preserves them. For a separate checkout, deliberately copy or link the matching
compiled artifacts from that same pinned working installation into the new
source tree, or use the supported precompiled editable-install procedure for
that pinned vLLM revision. See the local
[CUDA installation guide](../vllm/docs/getting_started/installation/gpu.cuda.inc.md).
Verify `import vllm._C` below. Do not upgrade
PyTorch/CUDA or reuse compiled libraries from an unrelated vLLM revision.
The December 7 ZIP is the historical V1 package and does not contain V2.

## C. Environment and compilation

Run these from the project root on the supported Linux installation. Keep the
existing Python, PyTorch, CUDA, model cache, and workload dependencies.
The configured serving environment in `smoke.json` and `baseline_v1.json` is
`$REPO/vllm/.venv`; activate that same environment for the extension build.

```bash
cd "$REPO"
source "$REPO/vllm/.venv/bin/activate"
export PYTHONPATH="$REPO/vllm${PYTHONPATH:+:$PYTHONPATH}"
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
python --version
python -c 'import sys, torch, vllm, vllm._C; print(sys.executable); print(vllm.__version__, vllm.__file__); print(vllm._C.__file__); print(torch.__version__, torch.version.cuda, torch.cuda.is_available())'
rustc --version
cargo --version
python -m maturin --version
uv --version
python -m maturin develop --uv --manifest-path rust_kv_cache/Cargo.toml --release --locked
python -c 'import _rust_kv_cache as m; print(m.__version__, m.API_VERSION, m.BUILD_PROFILE)'
```

Use Python `>=3.10,<3.14`, Rust/Cargo supporting edition 2024 (Rust 1.85+), and
Maturin `>=1.16,<2`. The final command must show `0.2.0`, `2`, and `release`.
The explicit `--uv` build works with uv-created environments that do not
contain pip. Make `uv` available on the build node before running it.
If only Maturin is missing, install that small build tool explicitly with
`uv pip install --python "$REPO/vllm/.venv/bin/python" --no-deps 'maturin>=1.16,<2'`.
The helper itself installs nothing. Cache the locked Cargo dependencies on a
networked login node before running its `cargo test --offline` GPU-node gate.
Do not transfer a Windows `.venv` or `.pyd` to Linux.

The source import must resolve to `$REPO/vllm/vllm/__init__.py`. The explicit
`PYTHONPATH` selects this modified source, so successful `_C` import is an
essential check. A successful import of an unrelated installed wheel does not
validate this checkout.

## D. Fast correctness checks

Run a read-only plan first. It launches no tests or workloads and creates no
output files. When Git is available it makes one read-only gitlink query:

```bash
cd "$REPO"
python -B rust_kv_cache/run_v2_comparison.py --plan --model "$MODEL" \
    --expect-parent "$PARENT_SHA" --expect-vllm "$VLLM_SHA"
```

On an **already allocated GPU node**, execute the short gated comparison:

```bash
export SMOKE_TAG="kv-v2-smoke-$(date -u +%Y%m%dT%H%M%SZ)"
python -B rust_kv_cache/run_v2_comparison.py --execute --model "$MODEL" \
    --tag "$SMOKE_TAG" --expect-parent "$PARENT_SHA" --expect-vllm "$VLLM_SHA"
```

This runs, in order:

1. Normal-import Python and Rust backend preflights with a real CUDA check,
   actual manager construction, block sharing/release checks, and native-binary
   verification. This is manager evidence, not yet serving-worker evidence.
2. Native Rust tests using the locked, cached dependencies.
3. `tests/v1/core/test_rust_block_pool*.py` through the actual vLLM package,
   with a JUnit record. Zero tests, skips, errors, or failures stop the run.
4. Separate real Python/Rust `LLM.generate` processes with identical fixtures:
   16- and 128-token prompts, four requests, eight output tokens, one warm-up
   and three measured trials. Rust must match Python's output token IDs exactly.
5. Existing `run.sh --local smoke --only scheduler` sequentially for Python
   and Rust. Every measured smoke request must succeed. Each server worker must
   supply its own startup pool evidence, matching the expected checkout,
   environment, native binary, and cache configuration.

The current smoke scheduler uses rates 2 and 6 requests/second, one repeat,
10 seconds of warm-up, and 30 measured seconds per rate. The helper selects
only that run from `smoke.json`; it does not launch the separate replay run.

The helper removes the startup-evidence environment variable from preflight
and offline-inference processes. Only the HTTP workload subprocess receives
its fresh evidence directory, so a preflight pool cannot pass as the server.
Both actual serving configurations must agree, including pool capacity.

Stop on any failure and inspect the reported log. Do not start a full sweep to
work around a failed correctness gate. Repeated execution needs a new tag/output
directory. Existing files are not overwritten. The tests exercise the real
package, without the Windows source harness.

## E. Run Python/Rust comparisons

The short command in section D already runs the existing `smoke` scheduler
experiment with separate tags. Its results are:

```text
vllm_playground/results/smoke_<SMOKE_TAG>_python/scheduler/
vllm_playground/results/smoke_<SMOKE_TAG>_rust/scheduler/
benchmarks/results/rust-kv-cache-v2/<SMOKE_TAG>/comparison.json
```

For the full scheduler sweep, explicitly opt in. This repeats the gates and
short smokes before running `baseline_v1` for Python then Rust, on the same
allocated GPU without concurrent A/B jobs:

```bash
cd "$REPO"
export FULL_TAG="kv-v2-full-$(date -u +%Y%m%dT%H%M%SZ)"
python -B rust_kv_cache/run_v2_comparison.py --execute --mode scheduler \
    --allow-long-run --experiment baseline_v1 --model "$MODEL" --tag "$FULL_TAG" \
    --expect-parent "$PARENT_SHA" --expect-vllm "$VLLM_SHA"
```

The current `baseline_v1.json` scheduler uses rates 2, 4, 6, 8, 10, 12, 14;
three repeats; 45 seconds of warm-up and 180 measured seconds per rate. Its
server uses one GPU, an 8,192-token maximum model length, and the existing
default scheduler and prefix-cache settings. It also retains the existing
unmeasured priming traffic and cooldown. The helper passes `--only scheduler`;
it does not launch the baseline, KV-cache, or replay jobs.
The short-request scheduler workload samples lengths from the existing Azure
trace. Its random token prompts generally have little prefix reuse, so a large
all-hit CPU prefix-lookup improvement may contribute little to this workload.

The helper uses the same experiment JSON and seeds for both backends. It never
submits Slurm jobs or requests a GPU allocation. Long sweeps retain failed
requests and report their counts rather than silently dropping them. Compare
throughput, TTFT, ITL/TPOT, end-to-end latency, queueing, failures, and client lag
together. A fixed Python-then-Rust order can still be affected by host drift;
repeat the matched run and use reverse order in a separate manual check if
there is a small apparent improvement.

If using the normal login-node Slurm submission workflow instead, first finish
the section-D correctness and HTTP smoke gates. Then submit **one backend at a
time**, or make Rust depend on Python's successful completion. The following
uses existing flags and preserves `--export=ALL` in `run.sh`:

```bash
cd "$REPO/vllm_playground"
export JOB_TAG="kv-v2-slurm-$(date -u +%Y%m%dT%H%M%SZ)"
export EVIDENCE="$REPO/benchmarks/results/rust-kv-cache-v2/$JOB_TAG"
mkdir "$EVIDENCE"
export VLLM_KV_CACHE_BACKEND=python
export VLLM_KV_CACHE_ATTESTATION_DIR="$EVIDENCE/python-worker"
mkdir "$VLLM_KV_CACHE_ATTESTATION_DIR"
bash run.sh baseline_v1 --only scheduler --tag "${JOB_TAG}_python"
# Replace this with the numeric scheduler job ID printed above.
export PYTHON_JOB=REPLACE_WITH_JOB_ID
export VLLM_KV_CACHE_BACKEND=rust
export VLLM_KV_CACHE_ATTESTATION_DIR="$EVIDENCE/rust-worker"
mkdir "$VLLM_KV_CACHE_ATTESTATION_DIR"
bash run.sh --after "$PYTHON_JOB" baseline_v1 --only scheduler --tag "${JOB_TAG}_rust"
```

Do not run the final command with the placeholder ID. The backend and evidence
directory are exported separately before each submission. A `check_backend.py`
invocation does not export the backend into the caller's shell. Keep the earlier
`PYTHONPATH` export so Slurm workers import this checkout. This manual route
does not run the wrapper's automatic evidence validation; inspect the JSON
records and compare their source/revisions/native hash to the section-D proofs
before labeling the resulting data Python or Rust.

The shared job template also checks the actual pool's requested backend before
starting workload traffic. An explicitly exported evidence directory is
preserved; otherwise a direct `run.sh` submission with a selected backend uses
`<run directory>/kv_backend/`. Preserve that directory with manually collected
results. The wrapper uses its own fresh directories and applies the stronger
source, native-binary, environment, and configuration comparisons described
above.

`--model "$MODEL"` controls only the offline inference smoke. HTTP workloads
use `server.model` in their existing JSON files:
`Qwen/Qwen2.5-7B-Instruct` must already be cached on the GPU node. The trace file
`$REPO/vllm_playground/AzureLLMInferenceTrace_conv_1week.csv` is also required,
including for the scheduler sweep.

For a separate, instrumented short-prompt timeline after correctness passes:

```bash
cd "$REPO"
export PROFILE_TAG="kv-v2-profile-$(date -u +%Y%m%dT%H%M%SZ)"
python -B rust_kv_cache/benchmark_inference.py --backend python --model "$MODEL" \
    --prompt-lengths 16 128 --requests 4 --output-tokens 8 --max-model-len 512 \
    --warmups 1 --trials 3 --profile \
    --output "benchmarks/results/rust-kv-cache-v2/${PROFILE_TAG}-python"
python -B rust_kv_cache/benchmark_inference.py --backend rust --model "$MODEL" \
    --prompt-lengths 16 128 --requests 4 --output-tokens 8 --max-model-len 512 \
    --warmups 1 --trials 3 --profile \
    --compare-to "benchmarks/results/rust-kv-cache-v2/${PROFILE_TAG}-python/outputs.json" \
    --output "benchmarks/results/rust-kv-cache-v2/${PROFILE_TAG}-rust"
```

Profiling is a separate instrumented run. Inspect actual CPU/CUDA timelines to
determine whether manager work delays GPU submission, or overlaps useful GPU
work. The offline driver's batch latency is not streaming TTFT/ITL, and it does
not estimate a scalar GPU-idle percentage. Instrumentation changes timing.

Victor's additional synchronous-scheduler, prefix-cache-disabled, real-GPU
KV-churn, mock-GPU, and disaggregated P/D experiments remain available in the
existing framework; see [Serving and Grafana](SERVING-AND-GRAFANA.md).
The V2 helper is deliberately narrower: it selects a run named `scheduler`
and requires its server settings to match the smoke configuration. It does
not automatically compare those other experiment families. In particular,
P/D uses a KV connector and is outside the supported Rust configuration.
Mock-GPU measurements also must not be described as real model inference.

## F. Grafana

Retain the entire generated workload result directories, including the
per-request and `_server.csv` files. Start or reload the existing dashboards
on the machine where Docker is available:

```bash
cd "$REPO/vllm_playground/grafana"
RESULTS_DIR=../results docker compose up -d
RESULTS_DIR=../results docker compose run --rm loader
```

Open <http://localhost:3000> and refresh the browser. Open **vLLM: compare
experiments** and select both Python and Rust result tags in **Experiments**:
for example, `smoke_<SMOKE_TAG>_python` and `smoke_<SMOKE_TAG>_rust`, or the
corresponding `baseline_v1_<FULL_TAG>_*` pair. The exact names include the
expanded tag value. Select the `scheduler` scenario. The dashboard displays
one bar per experiment at each offered rate, using medians over repeats; a
missing bar means that experiment has no result at that rate.

For a time-series overlay, open **vLLM run detail**, select the two tags in its
**Experiment(s)** multiselect, and select matching rate/repeat entries in
**Run**. Sweep runs align on elapsed time from 2000-01-01; replay runs instead
use the trace's time of day. The **overview** dashboard remains useful for
examining one experiment's scenario summaries.

Compare the same scenario, rate, repeat, and time window. The ordinary metrics
include request/token throughput, TTFT, ITL/TPOT, end-to-end latency, running and
waiting requests, queue time, KV-cache usage, preemptions, and prefix hit/query
counters. Check success counts and client lag too. These dashboards do not
directly measure CPU manager time or GPU idle intervals; use separate traces
for those questions. Optional residency/events remain disabled.

The current Docker configuration defaults to `../results`; keeping
`RESULTS_DIR=../results` on **both** commands makes that choice explicit.
If loading another folder, set the same alternative value on both commands.
The offline inference and CPU microbenchmark `summary.csv` files use a
different schema and do not belong in this loader. Old workload results
remain readable.

## G. Troubleshooting

| Symptom | Check before continuing |
|---|---|
| Wrong source imported | Compare resolved `vllm.__file__`, preflight JSON, runtime JSON and job `env.txt` with `$REPO/vllm/vllm/__init__.py`; keep `PYTHONPATH` exported. |
| Missing `vllm._C` or CUDA symbols | The new source needs matching compiled vLLM libraries as well as the old venv; confirm the pinned artifact installation before changing Torch/CUDA. |
| `Python.h` or Python linker library missing | Use the target environment's existing compiler and matching Python development headers/shared library. Cargo tests embed Python; replacing CUDA or Torch is not the fix. |
| Wrong child revision | Compare `git rev-parse HEAD:vllm` at the root with child `HEAD`; use the parent's pinned `submodule update`, without `--remote`. |
| Missing or old Rust extension | Build with this checkout's Cargo manifest in the **serving venv**; require API 2 and release. The wrapper verifies the actual `.so` hash, not Maturin's package `__init__.py`. |
| Debug/unverified build | Rerun `maturin develop --release --locked`; do not time the debug binary. |
| Python 3.14 / Windows | Use the supported Linux vLLM environment; local source-harness passes do not establish target-package compatibility. |
| CUDA unavailable / Torch mismatch | Activate the configured server venv and use the allocated GPU; inspect `nvidia-smi`, Torch/CUDA versions and `_C` import. Preserve the working pinned GPU environment. |
| Unsupported configuration | Use one plain full-attention cache group; disable speculative decoding, connectors, context parallelism, cache events and optional residency collection. Unsupported Rust settings fail explicitly. |
| Missing cached model | Offline smoke needs local `MODEL`; HTTP JSON separately needs its configured model in the node's Hugging Face cache. No automatic download occurs. |
| Missing Azure trace | Retain the existing trace at the exact path in section E; scheduler sweeps also sample its lengths. |
| Backend reverts to Python / no runtime JSON | Export backend and evidence directory before submission; inspect actual worker JSON and server logs. The wrapper refuses to accept a requested backend without worker evidence. |
| Wrong directory inside `srun` | The wrapper explicitly points local jobs at `vllm_playground` through `SLURM_SUBMIT_DIR`; manual local runs need the same setting if the allocation was submitted elsewhere. |
| Git absent on GPU | The V2 provenance fallback records unavailable Git status instead of aborting. Wrapper/runtime revision reading uses local Git metadata directly. Preserve `.git` metadata in the shared checkout. |
| Failed requests / large client lag | Smokes require all measured requests to succeed. Full saturation sweeps retain failures. Inspect logs and report actual `client_max_lag_ms`; 100 ms is a useful optional diagnostic threshold, not a universal validity rule. |
| Grafana missing new runs | Copy all request/server/summary CSVs, reload with the same `RESULTS_DIR` used to start the stack, refresh, and select both tags in compare experiments or run detail. |
| Another output already exists | Choose a fresh tag; do not delete old results to make the command proceed. |

## H. What results to send

Send the following from one matched comparison:

- The complete `benchmarks/results/rust-kv-cache-v2/<tag>/` directory:
  `comparison.json`, both preflight JSONs, native/normal-test logs and JUnit,
  inference outputs/environment/raw/summary files, and runtime worker JSONs.
- The complete corresponding Python and Rust
  `vllm_playground/results/<experiment>_<tag>_<backend>/` directories, including
  `experiment.json`, `scheduler/env.txt`, `server.log`, `server_cmd.txt`,
  `git.txt`, local/Slurm logs, `_run_info.json`, summary CSVs, request CSVs and
  `_server.csv` time series. Include `kv_backend/` when the manual job used its
  default evidence location, and `profile.svg` when a separate py-spy run was
  requested. Keep failures and incomplete-run files.
- Parent and child full commit IDs, extension SHA/API/build profile, Python,
  PyTorch, CUDA and driver versions, GPU model/count, CPU allocation, model
  identifier, experiment configuration, and whether the GPU was otherwise idle.
  Most of this is already in the recorded evidence and job logs.
- Any separately collected CPU/CUDA traces and their exact command. A Grafana
  screenshot is useful context but does not replace raw files.

For a stopped comparison, send `comparison.json` and the failing log first.
We need to establish correctness and actual backend selection before drawing
performance conclusions.
