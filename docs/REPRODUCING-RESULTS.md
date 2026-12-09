# Reproducing all experiments

This guide recreates every experiment in the project: the FIFO/PyO3 study, the Rust KV-cache CPU
benchmarks and correctness checks, the vLLM serving experiments, and the Python-vs-Rust serving
comparison. Run commands from the project root unless a command explicitly changes it.

| Experiment family | Section | Needs | Time |
|---|---|---|---|
| Get the code (all families) | [A](#a-obtain-the-project) | git | minutes |
| Rust KV-cache CPU demo | [B](#b-prerequisites)–[D](#d-run-the-simple-demo) | Python 3.12, Rust, maturin; no GPU | ~5 min |
| Rust KV-cache full CPU benchmarks | [E](#e-run-full-cpu-kv-cache-benchmarks) | same as the demo | ~30 min |
| FIFO / PyO3 queue and simulation study | [F](#f-reproduce-the-original-fifo-experiments) | Python, Rust, maturin, NumPy; no GPU | ~30 min |
| Rust KV-cache correctness (unit, differential, vLLM, CUDA) | [G](#g-validate-the-rust-kv-cache-implementation) | CPU; the vLLM/CUDA parts need the GPU environment | ~15 min |
| vLLM serving experiments (baselines, sweeps, replay, DP vs P/D, kv_churn, mock GPU) | [H](#h-vllm-serving-experiments-workload-simulator) | Slurm cluster with V100 GPUs, vLLM venv, model, Azure trace | 1–8 h per experiment |
| Python vs Rust KV cache in serving | [I](#i-python-vs-rust-kv-cache-in-serving) | everything in H, plus the Rust extension in the vLLM venv | as in H |

Background: the [implementation guide](RUST-KV-IMPLEMENTATION.md) explains the Rust KV-cache code, the
[V2 report](rust-kv-cache-v2-report.md) has its measured results and limits, and the
[serving & Grafana guide](SERVING-AND-GRAFANA.md) is the full reference for section H.

The CPU sections (B–G) need the pinned vLLM **source**, but no CUDA installation, PyTorch, model download,
or full vLLM installation. The FIFO experiments don't use vLLM at all. Sections H and I use the separate
Linux GPU environment from [`vllm_playground/setup_vllm.md`](../vllm_playground/setup_vllm.md).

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

## H. vLLM serving experiments (workload simulator)

These are the serving experiments in `vllm_playground/`. A vLLM server runs Qwen2.5-7B-Instruct on a Slurm
GPU node, and our open-loop workload simulator sends it requests whose lengths and arrival times come from
the [Azure LLM inference trace](https://github.com/Azure/AzurePublicDataset/blob/master/AzureLLMInferenceDataset2024.md).
The [serving & Grafana guide](SERVING-AND-GRAFANA.md) is the full reference: config format, result files,
metrics, dashboards. This section is the recipe.

### H.1 Environment (once, on the cluster login node)

0. **Tools.** [uv](https://docs.astral.sh/uv/) (`python3 -m pip install --user uv`, or see uv's
   [install guide](https://docs.astral.sh/uv/getting-started/installation/)) and, for section I, Rust
   (`curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh`, from [rustup](https://www.rust-lang.org/tools/install)).
   Clone over HTTPS (as in section A), or set up a GitHub SSH key if you prefer SSH. The submodule URL is HTTPS.

1. **vLLM venv.** Follow [`vllm_playground/setup_vllm.md`](../vllm_playground/setup_vllm.md) inside `vllm/`.
   It's an editable source build of our fork, compiled for V100 (`TORCH_CUDA_ARCH_LIST=7.0`) against CUDA 12.9.
   Upstream background: vLLM's [GPU installation](https://docs.vllm.ai/en/latest/getting_started/installation/gpu.html)
   and [developer setup](https://docs.vllm.ai/en/latest/contributing/index.html). Check it:

   ```bash
   vllm/.venv/bin/python -c "import vllm, vllm._C, torch; print(vllm.__version__, vllm.__file__, torch.__version__)"
   # expect 0.18.1 and .../rust-ML-runtime/vllm/vllm/__init__.py
   vllm/.venv/bin/python -c "import pandas, aiohttp, numpy"   # the workload simulator's dependencies
   ```

   The working environment reports `torch 2.10.0+cu128`. `requirements/cuda.txt` pins `torch==2.10.0`,
   `torchvision==0.25.0` and `torchaudio==2.10.0`, so the requirements step settles torch on 2.10.0.

2. **Model.** GPU nodes have no internet, so download on the login node into `~/.cache/huggingface`
   ([HF CLI docs](https://huggingface.co/docs/huggingface_hub/guides/cli)). This works because home
   directories are shared between the login node and GPU nodes:

   ```bash
   vllm/.venv/bin/hf download Qwen/Qwen2.5-7B-Instruct
   ```

3. **Trace.** The [Azure LLM inference trace 2024](https://github.com/Azure/AzurePublicDataset/blob/master/AzureLLMInferenceDataset2024.md),
   conversation week (1,135,195,393 bytes). Every experiment except the synthetic `kv_churn` scenario reads it:

   ```bash
   curl -L -o vllm_playground/AzureLLMInferenceTrace_conv_1week.csv \
       https://github.com/Azure/AzurePublicDataset/releases/download/dataset-llm-2024/AzureLLMInferenceTrace_conv_1week.csv
   ```

4. **Optional:** [py-spy](https://github.com/benfred/py-spy) for `"profile": true` experiments (`mock_smoke`):
   `uv pip install --python vllm/.venv/bin/python py-spy`. [NIXL](https://github.com/ai-dynamo/nixl) for
   `pd_*` experiments: see the NIXL section of `setup_vllm.md`.

`run.sh` itself runs `bench/resolve.py` with the login node's system `python3`, which needs only the
standard library.

### H.2 How a run works

From `vllm_playground/`, `./run.sh <experiment>` reads `experiments/<experiment>.json` and submits **one Slurm
job per entry in its `runs` list** with [`sbatch`](https://slurm.schedmd.com/sbatch.html). Each job starts its
own `vllm serve`, waits for it to be healthy, sends unmeasured priming traffic (sweeps), runs the workload,
and stops the server. Results go to `results/<experiment>[_<tag>]/<run>/`.

```bash
cd vllm_playground
./run.sh --list                        # all experiments
./run.sh --dry-run <experiment>        # print server/workload commands and sbatch flags; submit nothing
./run.sh <experiment> --tag repro      # submit -> results/<experiment>_repro/
squeue -u $USER                        # watch jobs (https://slurm.schedmd.com/squeue.html)
```

**Always pass `--tag` when reproducing.** The original results are committed under `results/<experiment>/`,
and `run.sh` never overwrites results: it refuses to submit into an existing run folder. With a tag, your
rerun lands next to the original and both show up in Grafana under different experiment names.

### H.3 Recreate each experiment

Submit from `vllm_playground/`. "Time" is the Slurm limit per job. Jobs of one experiment run in parallel.
Start with a smoke test.

| Experiment | Command | Jobs × GPUs | Time | What it is |
|---|---|---|---|---|
| Smoke test | `./run.sh smoke --tag repro` | 2 × 1 | 0:45 | short scheduler sweep + 15 min replay; run before anything long |
| Real-GPU baseline | `./run.sh baseline_v1 --tag repro` | 4 × 1 | 8:00 | stock vLLM: `scheduler`, `baseline`, `kv_cache` rate sweeps + 6 h replay of 2024-05-14 |
| Sync scheduling | `./run.sh baseline_v1_sync_sched --tag repro` | 4 × 1 | 8:00 | `baseline_v1` with `--no-async-scheduling` |
| No prefix cache | `./run.sh baseline_v1_no_prefix_cache --tag repro` | 4 × 1 | 8:00 | `baseline_v1` with `--no-enable-prefix-caching` |
| Data-parallel, 2 GPUs | `./run.sh dp2_smoke --tag repro`, then `./run.sh dp2_v1 --tag repro` | 4 × 2 | 8:00 | `--data-parallel-size 2`: two full replicas |
| Disaggregated P/D, 2 GPUs | `./run.sh pd_smoke --tag repro`, then `./run.sh pd_v1 --tag repro` | 4 × 2 | 8:00 | prefill GPU + decode GPU, KV moved by NIXL ([vLLM docs](https://docs.vllm.ai/en/latest/features/disagg_prefill.html)); needs NIXL |
| KV churn, full cache | `./run.sh kv_churn_probe --tag repro`, then `./run.sh kv_churn --tag repro` | 1 × 1 | 2:00 / 5:00 | synthetic 4k–8k-token prompts, 1–16 token outputs |
| KV churn, 1,024 blocks | `./run.sh kv_churn_small_probe --tag repro`, then `./run.sh kv_churn_small --tag repro` | 1 × 1 | 2:00 / 5:00 | same with `--num-gpu-blocks-override 1024` (16,384 tokens): forces preemption |
| Mock-GPU smoke | `./run.sh mock_smoke --tag repro` | 1 × 1 | 0:45 | model execution skipped + py-spy flamegraph |
| Mock baseline | `./run.sh mock_baseline_probe --tag repro`, then `./run.sh mock_baseline --tag repro` | 1 × 1 | 1:30 / 3:00 | `scheduler` scenario at 20–260 req/s with the model mocked |
| Mock KV churn | `./run.sh mock_kv_churn_probe --tag repro`, then `./run.sh mock_kv_churn --tag repro` | 1 × 1 | 1:30 / 3:00 | `kv_churn`, mocked model, full cache |
| Mock KV churn, small | `./run.sh mock_kv_churn_small_probe --tag repro`, then `./run.sh mock_kv_churn_small --tag repro` | 1 × 1 | 1:30 / 3:00 | `kv_churn`, mocked model, 1,024 blocks |
| Mock replay | `./run.sh mock_replay_probe --tag repro`, then `./run.sh mock_replay --tag repro` | 4 / 2 × 1 | 1:30 / 2:30 | the 6 h replay at ~100× `baseline_v1`'s load, model mocked |
| Diagnostics | `./run.sh reset_check --tag repro`, `./run.sh timing_check --tag repro`, `./run.sh timing_check_pd --tag repro` | 1 × 1–2 | 0:45 | prefix-cache reset check; vLLM's per-request timing breakdown |
| NIXL transfer test | `mkdir -p results/nixl_check && sbatch slurms/nixl_check.slurm` | 1 × 2 | short | checks GPU-to-GPU KV transfer before `pd_*` (see `bench/nixl_check.py`) |

Notes:

- **Probes come first.** A `*_probe` experiment doubles the rate until the server saturates. The full sweep's
  rates were chosen from it. To reproduce the committed sweeps exactly, you can skip the probe and run the
  full sweep with its committed config.
- **Mock-GPU runs** use `--worker-cls mock_gpu.MockWorker --load-format dummy`. After a real startup, the
  forward pass and sampler are skipped. The scheduler and KV-cache block manager still run for real. Mock
  latencies are not inference latencies. See [Mock-GPU runs](../vllm_playground/workload_sim.md#mock-gpu-runs-vllms-cpu-cost).
- **`baseline_v1` reruns.** The committed `baseline_v1` and `baseline_v1_sync_sched` originally had false
  prefix-cache hits at 4 rates, because each rate reused the previous rate's prompts. Those runs were rerun
  (`baseline_v1_rerun`, `baseline_v1_sync_sched_rerun`) and merged in with `bench/merge_rerun.py`. Each
  affected folder has a `MERGED.md` explaining this. The workload simulator now resets the prefix cache before
  every run, so a fresh `./run.sh baseline_v1 --tag repro` gives the corrected numbers directly. You only need
  the `*_rerun` experiments to reproduce the patching step itself:
  `python bench/merge_rerun.py baseline_v1 baseline_v1_rerun` (dry run; add `--apply`).
- **Same requests.** The same seed, scenario, rate, duration, warmup and context settings give identical
  requests. Your `_repro` runs therefore use the same arrivals and prompts as the committed runs.

### H.4 Post-process

- **Mock runs:** `python3 bench/mock_steps.py results/<experiment>_repro/<run>` writes
  `mock_steps_summary.{csv,md}`: per-step cycle/worker/engine time and µs per request and per token.
- **Profiled runs:** open `profile.svg` (py-spy flamegraph) in a browser.

### H.5 Check and compare

In each `*_summary.csv`, check that `successes` equals `requests`, that `client_max_lag_ms` is small (the
simulator warns above 100 ms), and that `srv_prefix_cache_hit_rate` ≈ 0. Every column is defined in
[workload_sim.md → Summary metrics](../vllm_playground/workload_sim.md#summary-metrics).

Then browse the results in Grafana on a machine with [Docker](https://docs.docker.com/compose/). Copy or pull
`vllm_playground/results/` there first:

```bash
cd vllm_playground/grafana
docker compose up -d              # reads ../results; then open http://localhost:3000
docker compose run --rm loader    # after adding results; then refresh the browser
```

Use **vLLM: compare experiments** to put e.g. `kv_churn` and `kv_churn_repro` side by side. The
[comparability table](SERVING-AND-GRAFANA.md#53-which-experiments-are-comparable) lists which experiments can be
compared at which rates. Dashboard details are in [`vllm_playground/grafana/README.md`](../vllm_playground/grafana/README.md).

## I. Python vs Rust KV cache in serving

The same serving experiments, with vLLM's Python `BlockPool` replaced by the Rust pool from
`rust_kv_cache/`. Python stays the default. The environment variable `VLLM_KV_CACHE_BACKEND=rust` selects
Rust when the engine starts.

### I.1 Build the extension into the serving venv

This is the same build as section C, but **into `vllm/.venv`**, the environment the servers run in. Use the
Rust toolchain from step H.1.0 ([rustup](https://www.rust-lang.org/tools/install) installs it in `~/.cargo/bin`).
These are the same commands as the Rust section of `setup_vllm.md`:

```bash
export PATH="$HOME/.cargo/bin:$PATH"
unset CONDA_PREFIX                      # maturin refuses to run with both a conda env and a venv active
source vllm/.venv/bin/activate
uv pip install --python vllm/.venv/bin/python --no-deps 'maturin>=1.16,<2'   # once; the venv has no pip
python -m maturin develop --uv --manifest-path rust_kv_cache/Cargo.toml --release --locked
python -c 'import _rust_kv_cache as m; print(m.__version__, m.API_VERSION, m.BUILD_PROFILE)'   # 0.2.0 2 release
```

The vLLM build from `setup_vllm.md` doesn't change. vLLM only imports the Rust pool when the backend is
`rust`. Optional CPU checks on the login node, after
`uv pip install --python vllm/.venv/bin/python pytest pytest-asyncio tblib` (test-only packages, not vLLM
dependencies):
`(cd vllm && python -m pytest --noconftest -q tests/v1/core/test_rust_block_pool.py)` (18 tests). The
Rust unit tests from section G work too, after
`export LD_LIBRARY_PATH="$(python -c 'import sysconfig; print(sysconfig.get_config_var("LIBDIR"))')"`.

### I.2 Smoke test, then matched runs

Set the backend in the submitting shell (`run.sh` submits with `--export=ALL`) and **keep the experiment JSON
unchanged**. Only the tag differs:

```bash
cd vllm_playground
VLLM_KV_CACHE_BACKEND=rust ./run.sh mock_smoke --tag rust_check          # ~10 min; check the log first
VLLM_KV_CACHE_BACKEND=rust ./run.sh mock_kv_churn_small --tag rust       # -> results/mock_kv_churn_small_rust/
VLLM_KV_CACHE_BACKEND=rust ./run.sh mock_replay --tag rust               # -> results/mock_replay_rust/
VLLM_KV_CACHE_BACKEND=rust ./run.sh mock_kv_churn --tag rust             # optional, more mock workloads
VLLM_KV_CACHE_BACKEND=rust ./run.sh mock_baseline --tag rust
VLLM_KV_CACHE_BACKEND=rust ./run.sh kv_churn_small --tag rust            # optional, real GPU
```

With a backend set, each job writes the engine's own record of the pool it built to `<run>/kv_backend/pool-*.json`.
It aborts with `KV backend check FAILED` if that record doesn't match the requested backend. A good
`slurm-*.out` contains `KV backend check ok: vllm.v1.core.rust_block_pool.RustBlockPool …`. Don't label a run
"Rust" without that line.

The Rust pool supports one plain full-attention cache group, with prefix caching on or off. It refuses KV
connectors, so **not** `pd_*`/`timing_check_pd`. It also refuses speculative decoding, sliding-window/hybrid
models, context parallelism, KV events and block-residency metrics.

**Compare** `<experiment>` with `<experiment>_rust` in the Grafana compare dashboard (H.5). Same JSON and same
seeds mean the same requests at every rate. The committed Python results were produced with vLLM commit
`6257033af`, the parent of the Rust commits, whose Python path is unchanged. For a strictly same-commit
comparison, also run `VLLM_KV_CACHE_BACKEND=python ./run.sh <experiment> --tag python`. Run Python and Rust
on the same node type, and avoid sharing a node with other jobs. Mock runs show differences in CPU
bookkeeping most clearly. Real-GPU runs show whether those differences matter for end-to-end latency.

### I.3 Real-GPU gated comparison and offline inference (Codex's helper)

[Victor's V2 morning guide](VICTOR-RUST-KV-V2-MORNING.md) describes an alternative gated workflow,
`rust_kv_cache/run_v2_comparison.py`. It runs preflights, native and vLLM tests, an offline `LLM.generate`
Python/Rust token-ID comparison, and then the `smoke` (and optionally `baseline_v1` scheduler) HTTP
experiments for both backends, with startup evidence checks. Use these pins with its commands:

```bash
export PARENT_SHA="$(git rev-parse HEAD)"
export VLLM_SHA="$(git rev-parse HEAD:vllm)"
```

For an offline model comparison on a GPU node, with fresh output directories:

```bash
python -B rust_kv_cache/benchmark_inference.py --backend python --model "$MODEL" --output benchmarks/results/rust-kv-cache-v2/inference-repeat-01-python
python -B rust_kv_cache/benchmark_inference.py --backend rust --model "$MODEL" --compare-to benchmarks/results/rust-kv-cache-v2/inference-repeat-01-python/outputs.json --output benchmarks/results/rust-kv-cache-v2/inference-repeat-01-rust
```

The driver checks which backend was actually constructed and that the greedy output IDs match exactly. It
records complete-generation latency and throughput. It does not derive TTFT or inter-token latency (use the
HTTP experiments for those). `--profile` adds a separate instrumented CPU/CUDA trace.

A faster CPU bookkeeping component matters only when it delays useful GPU work. It may not change inference
latency when that work overlaps with GPU execution or another stage dominates. Report measured CPU
improvements, local CUDA correctness, and target serving performance as separate results.
