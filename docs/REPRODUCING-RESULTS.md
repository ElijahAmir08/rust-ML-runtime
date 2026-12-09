# Reproducing the Rust/PyO3 and KV-cache experiments

Start with the CPU demonstration. It needs the pinned vLLM **source**, but no
CUDA installation, PyTorch, model download, or full vLLM installation. The
original FIFO experiments are independent of vLLM. Normal vLLM package tests
and model inference use the separate supported Linux GPU environment.

Run commands from the project root unless a command explicitly changes it.
The [implementation guide](RUST-KV-IMPLEMENTATION.md) explains the code;
the [V2 report](rust-kv-cache-v2-report.md) contains measured results and limits.

## A. Obtain the project

Clone the finalization branch and its pinned submodule. These Git commands work
in PowerShell and Bash:

```text
git clone --branch codex/rust-kv-cache-manager-v2-finalize --single-branch --recurse-submodules https://github.com/ElijahAmir08/rust-ML-runtime.git rust-ML-runtime-final
cd rust-ML-runtime-final
git submodule status
git -C vllm rev-parse HEAD
```

The child must be `85f3b5fc47f9ce5248afda95e41b36ac0c1366cc`. A detached
submodule HEAD is normal. The files
`vllm/vllm/v1/core/kv_cache_manager.py`, `block_pool.py`, and
`rust_block_pool.py` must exist. The parent gitlink, rather than the latest
commit on a child branch, selects the tested integration. Do not use
`git submodule update --remote` to reproduce these results.

The companion branch `codex/vllm-rust-kv-cache-manager-v2` is hosted in the
same class repository, with a separate root tree and history. `.gitmodules`
already points there. Its URL must be preserved in a future merge: Victor's
fork does not contain this companion commit.

For an existing checkout that still has the old submodule URL cached, first
save any work and switch to the desired parent branch, then run:

```text
git submodule sync --recursive
git submodule update --init --recursive
git -C vllm remote get-url origin
```

The remote should be `https://github.com/ElijahAmir08/rust-ML-runtime.git`.
`sync` copies the tracked URL into the local submodule configuration; it does
not modify Victor's repository. This addresses the stale-remote cause of
`upload-pack: not our ref`. Keep modified working files safe before switching
branches; no force checkout or reset is needed.

## B. Prerequisites

| Experiment | Required environment |
| --- | --- |
| `demo-kv`, CPU pool/manager benchmarks, source-harness tests | CPython 3.12 recommended, Rust/Cargo, Maturin, C/C++ linker, pinned source checkout; no GPU |
| Original FIFO experiments | Python, Rust/Cargo, Maturin; no GPU or vLLM installation |
| Normal vLLM package integration tests | Working pinned Linux vLLM installation and its dependencies/compiled extensions |
| Model inference and HTTP/Grafana experiments | Supported Linux GPU environment, matching PyTorch/CUDA/vLLM libraries, local model, and workload dependencies |

Use a stable Rust toolchain supporting edition 2024 (Rust 1.85 or newer).
Use Maturin `>=1.16,<2`; the commands below select version 1.16.0. Cargo's
`--locked` flag preserves the checked-in dependency versions. The initial
build needs network access or a prepopulated Cargo cache.

On Windows, install Visual Studio Build Tools with **Desktop development with
C++**, the Windows SDK, and the MSVC Rust toolchain. On Linux, provide a C/C++
compiler/linker and Python development headers. Native Rust tests that embed
Python also need the matching Python shared library discoverable by the
linker; install the distribution's Python development package if required.

The pinned full vLLM package requires Python `>=3.10,<3.14`. Use Python 3.12
for a simple common choice. Historical CPU measurements on Python 3.14 used
the limited source harness; they do not establish full vLLM support on 3.14.
Build the extension separately on each platform and interpreter. Windows
`.pyd` files and virtual environments cannot be transferred to Linux.

## C. Build the Rust KV-cache extension

Create a new environment; do not replace a working GPU environment with these
CPU setup commands.

Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install maturin==1.16.0
python -m maturin develop --manifest-path rust_kv_cache/Cargo.toml --release --locked
python -c "import _rust_kv_cache as m; print(m.__version__, m.API_VERSION, m.BUILD_PROFILE)"
```

If PowerShell blocks script activation, use the environment explicitly for
each command, for example
`.\.venv\Scripts\python.exe -m maturin develop --manifest-path rust_kv_cache/Cargo.toml --release --locked`.
The installed console command is then `.\.venv\Scripts\demo-kv.exe`.

Linux Bash:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install maturin==1.16.0
python -m maturin develop --manifest-path rust_kv_cache/Cargo.toml --release --locked
python -c "import _rust_kv_cache as m; print(m.__version__, m.API_VERSION, m.BUILD_PROFILE)"
```

The verification output must be `0.2.0 2 release`. Rebuild after changing Rust
source. A debug build is unsuitable for the benchmark and is rejected.
For an existing uv-created environment without pip, the supported build is
`python -m maturin develop --uv --manifest-path rust_kv_cache/Cargo.toml --release --locked`
with `uv` available. Use the same interpreter/environment as the benchmark.

## D. Run the simple demo

After the release installation:

```text
demo-kv
demo-kv --help
```

The portable fallback is:

```text
python scripts/demo_kv.py
```

The installed command locates the source checkout independently of the current
working directory. The fallback can also be invoked by its absolute path.
Both use the active Python interpreter and call the existing
`rust_kv_cache/benchmark_manager.py`; neither duplicates its experiment.
For a noneditable wheel used outside the checkout, provide
`demo-kv --repo /path/to/rust-ML-runtime-final`. The wheel does not bundle the
vLLM source or benchmark scripts. `maturin develop`, as used above, keeps the
launcher connected to this checkout.

Default mode and `--quick` use block counts 1 and 128, 20 workflows per sample,
one warm-up, three measured trials, seed 263, and two decode steps. A new
timestamped result directory is selected automatically. `--output PATH` selects
a fresh directory explicitly, resolving relative paths from your current
directory; an existing directory is refused. These small
settings are for demonstration, not a rigorous performance conclusion.

The benchmark uses a 16-token block size. A one-block cold prompt represents
16 tokens; 128 blocks represent 2,048 tokens. These are logical fixtures: no
GPU KV tensors are allocated by this demo. The warm case starts with the same
number of cached full blocks plus one uncached prompt token, then performs the
two decode steps. Therefore its prompt length is 17 or 2,049 tokens. A cache
hit reuses a full block with the matching prepared prefix hash.

Each complete workflow performs prefix lookup, initial allocation, block-ID
export, common-prefix checks, decode allocations, and request release.
`cold_request` uses unique request prefixes and resets cache hashes outside
each timed sample. `warm_shared_prefix` starts with a seeded cached prefix.
The manager/coordinator method bodies come from the pinned vLLM source, with
lightweight prehashed requests replacing normal package imports and model work.

Illustrative output **format**, with placeholders rather than measured values:

```text
Workload             Blocks  Python median (us)  Rust median (us)  Python/Rust
cold_request              1       <measured>        <measured>      <computed>x
warm_shared_prefix      128       <measured>        <measured>      <computed>x
Results: <new results directory>
```

A ratio above 1 means less elapsed time for Rust; below 1 means less for
Python. Compare repeated runs and variability, especially for small differences.
**These are CPU source-harness manager-workflow measurements, including PyO3
overhead. They are not end-to-end GPU inference speedups.**

## E. Run full CPU KV-cache benchmarks

`demo-kv --full` runs the manager driver with blocks 1, 4, 8, 32, and 128,
300 workflows per sample, two warm-ups, nine measured trials, seed 263, and
two decode steps. The source harness and the driver's correctness checks remain
enabled. It does not run a GPU or serving benchmark.

For the complete pool and manager experiments, choose an unused run label.
The following direct commands work in either shell; replace `cpu-repeat-01`
for each repetition:

```text
python -B rust_kv_cache/benchmark_pool.py --source-harness --batches 1 4 8 32 128 --iterations 1000 --warmups 2 --trials 9 --seed 263 --output benchmarks/results/rust-kv-cache-v2/cpu-repeat-01-pool
python -B rust_kv_cache/benchmark_manager.py --source-harness --blocks 1 4 8 32 128 --iterations 300 --decode-steps 2 --warmups 2 --trials 9 --seed 263 --output benchmarks/results/rust-kv-cache-v2/cpu-repeat-01-manager
```

Repeat in separate processes with new output names and, for example, seed 264.
Keep all runs rather than selecting the fastest. The scripts refuse existing
output directories. Do not edit source or run competing workloads during a
measurement. The [merge-readiness record](MAIN-MERGE-READINESS.md) identifies
which commands were actually executed during finalization.

The **pool microbenchmark** isolates allocation, free, touch, hash insertion,
eviction, hit/miss lookup, prefix scans, and a combined allocate/cache/free
cycle. `--batches` selects blocks per operation; `--iterations` repeats each
operation within a sample. Pool CSV times are nanoseconds per configured input
block. Multiply by batch size for a complete scan; a first miss can stop early,
so normalization does not mean every input candidate was examined.

The **manager-workflow benchmark** times the complete CPU request lifecycle
described above. `--blocks` selects prompt blocks and `--iterations` selects
workflows per sample. Its unit is nanoseconds per complete workflow, not per
token or individual pool call. Divide nanoseconds by 1,000 for microseconds.

Both drivers randomize case/backend order, exclude warm-ups from summaries,
and include Python-facing PyO3 conversion and intermediate allocations in the
timed work. Prepared hashes, construction, validation, and final output
destruction are excluded. Cyclic GC is disabled temporarily during samples;
ordinary reference counting remains active. Equivalent outputs/pool states are
checked outside timing, and a failed check stops the experiment.

Each output directory contains:

- `raw.csv`: warm-up and measured sample records.
- `summary.csv`: measured medians, quartiles, and variability by case/backend.
- `environment.json`: arguments, scope, source hashes, loaded native binary
  hash, Python/platform information, revision metadata, and correctness outcome.

Quartiles describe trial variability; they are not confidence intervals.
Historical V1/V2 comparisons and separate process medians are saved under
[`benchmarks/results/rust-kv-cache-v2/`](../benchmarks/results/rust-kv-cache-v2/README.md).
Do not compare a new machine's numbers directly with old results as if only the
implementation changed.

## F. Reproduce the original FIFO experiments

These earlier experiments explain why the boundary between Python and Rust
matters. The current project organizes them under `ffi_testing/`.
`ffi_testing/rust_scheduler` owns numeric requests and a FIFO queue;
`ffi_testing/ffi_probe` exposes scalar/batch calls and the complete
`simulate_fifo()` call. Change into `ffi_testing` before running the commands
in this section. Use a separate `ffi_probe/.venv` there: the complete study
runner checks that exact environment location.

Windows PowerShell, from the project root:

```powershell
cd ffi_testing
py -3.12 -m venv ffi_probe/.venv
.\ffi_probe\.venv\Scripts\Activate.ps1
python -m pip install maturin==1.16.0 "numpy>=2,<3"
$env:CARGO_TARGET_DIR = Join-Path (Get-Location).Path 'target/ffi-probe'
python -m maturin develop --manifest-path ffi_probe/Cargo.toml --release --locked
cargo build --manifest-path rust_scheduler/Cargo.toml --release --locked --target-dir target/native-simple
cargo test --manifest-path rust_scheduler/Cargo.toml --all-targets --release --locked --target-dir target/native-simple
python -B -m unittest discover -s ffi_probe/tests -v
python -B -m unittest discover -s benchmarks/tests -v
```

Linux Bash:

```bash
cd ffi_testing
python3.12 -m venv ffi_probe/.venv
source ffi_probe/.venv/bin/activate
python -m pip install maturin==1.16.0 "numpy>=2,<3"
export CARGO_TARGET_DIR="$PWD/target/ffi-probe"
python -m maturin develop --manifest-path ffi_probe/Cargo.toml --release --locked
cargo build --manifest-path rust_scheduler/Cargo.toml --release --locked --target-dir target/native-simple
cargo test --manifest-path rust_scheduler/Cargo.toml --all-targets --release --locked --target-dir target/native-simple
python -B -m unittest discover -s ffi_probe/tests -v
python -B -m unittest discover -s benchmarks/tests -v
```

The current extension also includes the buffer interface added in the main
project. NumPy enables its optional array tests; the original tuple queue and
simulation do not require NumPy. The commands above run all current tests,
including those additions. All following FIFO output paths are relative to
`ffi_testing`, rather than the repository root.

Run scalar **and** batch queue comparisons with this single driver:

```text
python -B benchmarks/benchmark_local_queue.py --sizes 100 1000 10000 100000 --batch-sizes 1 8 64 256 1024 --warmups 2 --trials 9 --seed 263 --output benchmarks/results/fifo-repeat-01-queue
```

It measures enqueue and dequeue separately. `deque_single`/`rust_single` make
individual calls. Batch modes use `deque.extend()` or the Rust batch methods.
Prepared batches are built before timing; sliced batches include slice creation
during enqueue. Copy controls create fresh tuples, but do not exactly reproduce
PyO3's integer conversion. Batch sizes are clipped to input size and duplicates
are removed where needed. The release-library check requires the build path
`target/ffi-probe` used above.

For the complete FIFO simulation, set the platform's release library explicitly.
PowerShell:

```powershell
python -B benchmarks/benchmark_simulation.py --release-library target/ffi-probe/release/ffi_probe.dll --output benchmarks/results/fifo-repeat-01-simulation
```

Linux Bash:

```bash
python -B benchmarks/benchmark_simulation.py --release-library target/ffi-probe/release/libffi_probe.so --output benchmarks/results/fifo-repeat-01-simulation
```

The three simulation modes produce identical `(id, start, finish, wait)`
records: Python queue/calculations, Rust queue with Python calculations, and
one Rust call for the entire queue-processing simulation. Times are calculated
from numeric arrival/duration fixtures; no requests or tokens are executed.
Bulk mode includes Python-to-Rust input and Rust-to-Python output conversion.
Fine-grained mode repeatedly crosses the boundary. This tests where the loop
and calculations should run, not just which queue container is faster.

For the maintained-depth workload:

```text
python -B benchmarks/benchmark_interleaved_queue.py --depths 64 1024 10000 --burst-sizes 1 8 32 --cycles 2000 --warmups 2 --trials 9 --seed 263 --output benchmarks/results/fifo-repeat-01-interleaved
```

The pure Rust diagnostic runs without Python/PyO3:

```text
cargo run --manifest-path rust_scheduler/Cargo.toml --example benchmark_native --release --locked --target-dir target/native-simple
```

It prints raw CSV and accepts no benchmark arguments. Its source constants
select four queue sizes, two warm-ups, nine measured trials, and one million
requests of work per sample. Its timing boundaries differ from Python-facing
measurements; subtracting them does not isolate exact FFI cost.

To build, test, save, and summarize the complete study automatically, use the
active `ffi_probe/.venv` and a fresh output directory:

```text
python -B benchmarks/run_experiments.py --quick --repetitions 1 --output benchmarks/results/fifo-quick-repeat-01
python -B benchmarks/run_experiments.py --output benchmarks/results/fifo-full-repeat-01
```

The runner builds in release mode with cached Cargo dependencies (`--offline`).
Run the initial online builds above first. `--quick` reduces the Python
workloads; it keeps the native example's constants. Full defaults run two
process sets. Start reading `study-summary.md` and `suite.json`; each workload
also saves raw/summary CSV, environment data, and logs. FIFO times are
nanoseconds per request. Interleaved `paired` time is enqueue plus dequeue
per remove/add pair. The runner does not invoke Git.

On Windows, close interactive Python processes that imported `ffi_probe`
before rebuilding it: a loaded `.pyd` cannot be replaced. The shared helpers
defer their native import so the study runner can complete its own Maturin
build before loading the extension. Queue construction remains outside the
timed enqueue/dequeue phases.

The original [full study](../ffi_testing/benchmarks/results/my-full-study/study-summary.md),
[queue instructions](README-local-queue.md), and
[study report](local-study-report.md) remain available. No historical result is
overwritten by these commands. The earlier `ffi_probe/benchmark_ffi.py` is an
additional basic call/list-conversion diagnostic, not the full queue study.
The newer buffer scripts and their saved studies are also preserved under
`ffi_testing/benchmarks/`; they are separate from the tuple-based reproduction
above.

## G. Validate the Rust KV-cache implementation

Return to the project root and the KV-cache `.venv` from section C. If you
followed section F and are still inside `ffi_testing`, first run:

```text
cd ..
```

The commands below assume the project root. If the FIFO
section set `CARGO_TARGET_DIR`, unset it or give KV-cache builds their own target
directory. Select the active Python for native tests when multiple versions
are installed.

PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
$env:PYO3_PYTHON = (Get-Command python).Source
Remove-Item Env:CARGO_TARGET_DIR -ErrorAction SilentlyContinue
```

Bash:

```bash
source .venv/bin/activate
export PYO3_PYTHON="$(command -v python)"
unset CARGO_TARGET_DIR
```

Then run these CPU-only commands in either shell:

```text
python -m pip install "pytest>=8,<10"
python -c "import _rust_kv_cache as m; print(m.__file__, m.__version__, m.API_VERSION, m.BUILD_PROFILE)"
cargo test --manifest-path rust_kv_cache/Cargo.toml --locked
python -B -m unittest discover -s rust_kv_cache/tests -v
```

Pytest is needed by the selected original vLLM test bodies, even though this
suite is launched with unittest. It is not needed for `demo-kv` itself. The
package also declares it in the optional `test` dependency group.

The Python suite includes native-boundary checks, source-harness differential
tests, and orchestration/summary tests. The harness compares allocation,
free-list order, reference counts, sharing, reuse, duplicate hashes, prefix
lookups, eviction, reset, invalid inputs, and manager outputs. It bypasses
heavy package initialization and real request hashing; passing it does not
prove normal vLLM imports or inference. A Linux-only runner test can skip on
Windows; the test report states that explicitly.

In the **working Linux vLLM environment**, keep the existing GPU dependencies,
rebuild the release extension there, and select the modified source:

```bash
export REPO="$PWD"
export PYTHONPATH="$REPO/vllm${PYTHONPATH:+:$PYTHONPATH}"
python -c "import vllm, vllm._C, _rust_kv_cache as m; print(vllm.__file__); print(vllm._C.__file__); print(m.__file__, m.__version__, m.API_VERSION, m.BUILD_PROFILE)"
python -B rust_kv_cache/check_backend.py --backend python --require-cuda
python -B rust_kv_cache/check_backend.py --backend rust --require-cuda
cd vllm
python -m pytest --noconftest -q tests/v1/core/test_rust_block_pool.py
cd ..
```

Confirm that `vllm.__file__` belongs to `$REPO/vllm/vllm/`, and verify test
counts with no unexpected skips. An unrelated installed wheel does not
validate the modified source. The preflight reports the actual constructed
pool/native owner, source hashes, extension binary hash, and configuration;
it does not inspect a separate running server.

For the tiny local random-model CUDA correctness fixture, choose fresh paths
in that GPU environment:

```bash
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
python -B rust_kv_cache/gpu_correctness_smoke.py --create-model --model target/random-qwen2-repeat-01
python -B rust_kv_cache/gpu_correctness_smoke.py --backend python --model target/random-qwen2-repeat-01 --output target/random-qwen2-repeat-01-python.json
python -B rust_kv_cache/gpu_correctness_smoke.py --backend rust --model target/random-qwen2-repeat-01 --compare-to target/random-qwen2-repeat-01-python.json --output target/random-qwen2-repeat-01-rust.json
```

This generates random weights locally and checks real forward/decode output
equivalence, repeated prefix reuse, and block release. It uses a restricted
configuration; it is not pretrained-model quality or performance evidence.
Recorded V2 [normal-package and CUDA validation](../benchmarks/results/rust-kv-cache-v2/validation/README.md)
includes the exact local environment and results. No target V100/7B serving
speedup is established by those records.

## H. Real inference and Victor's Grafana experiments

Use [Victor's V2 morning guide](VICTOR-RUST-KV-V2-MORNING.md) for the existing
Linux GPU checkout, compiled-library requirements, model cache, Azure trace,
Slurm flags, safe gating, result paths, and exact Grafana commands. It also
explains using an explicit expected parent pin when running from a review or
finalization branch. A source clone plus a Python venv does not supply vLLM's
ignored CUDA extensions.

For the finalized checkout, use these pins with the guide's helper commands:

```bash
export PARENT_SHA="$(git rev-parse HEAD)"
export VLLM_SHA="$(git rev-parse HEAD:vllm)"
```

Select the backend before starting an engine:

```bash
export VLLM_KV_CACHE_BACKEND=python
# For the matched Rust process:
export VLLM_KV_CACHE_BACKEND=rust
```

In PowerShell the equivalent is `$env:VLLM_KV_CACHE_BACKEND = 'rust'`.
Python remains the default. Unsupported Rust configurations fail explicitly.
Setting the variable is not sufficient proof of selection: run the preflight
and retain the actual serving worker's startup pool evidence.

For an offline model comparison, use the existing local model and fresh output
directories in the working GPU environment:

```bash
python -B rust_kv_cache/benchmark_inference.py --backend python --model "$MODEL" --output benchmarks/results/rust-kv-cache-v2/inference-repeat-01-python
python -B rust_kv_cache/benchmark_inference.py --backend rust --model "$MODEL" --compare-to benchmarks/results/rust-kv-cache-v2/inference-repeat-01-python/outputs.json --output benchmarks/results/rust-kv-cache-v2/inference-repeat-01-rust
```

The driver verifies actual backend construction and exact greedy output IDs.
Keep model, cache state, pool capacity, GPU settings, prompts, seed, and trial
counts equivalent. It saves complete-generation latency and throughput; it
does not derive TTFT or inter-token latency from batch elapsed time. `--profile`
adds a separate instrumented CPU/CUDA trace, rather than contaminating the
uninstrumented timing trials.

For HTTP TTFT, ITL/TPOT, throughput, request latency, queueing, failures, and
KV-use metrics, use the existing `vllm_playground` smoke and scheduler
experiments through the gated helper described in the morning guide. Keep
Python/Rust runs in separate, uniquely tagged directories. The existing
Grafana loader/dashboard reads their unchanged CSV schema; select the two
experiment tags in separate views as described there. CPU scheduling time and
GPU idle intervals require corresponding profiler evidence, not an inference
from throughput or Grafana alone.

A faster CPU bookkeeping component can matter when it delays useful GPU work.
It may not change inference latency when that work is overlapped or another
stage dominates. Report measured CPU improvements, local CUDA correctness,
and target serving performance as separate results.
