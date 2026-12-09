# Serving, workloads, and Grafana

This is the reference for the vLLM serving experiments in `vllm_playground/`: environment setup, running
experiments, reading experiment and result files, and comparing experiments in Grafana. For a step-by-step
recipe that recreates every experiment, see [Reproducing results → H and I](REPRODUCING-RESULTS.md#h-vllm-serving-experiments-workload-simulator).
The project overview is in the [top-level README](../README.md). Detailed references are linked from each
section.

| Topic | Detailed reference |
|---|---|
| vLLM dev install | [`vllm_playground/setup_vllm.md`](../vllm_playground/setup_vllm.md) |
| Workload simulator, config format, every summary metric, mock-GPU runs | [`vllm_playground/workload_sim.md`](../vllm_playground/workload_sim.md) |
| Grafana dashboards | [`vllm_playground/grafana/README.md`](../vllm_playground/grafana/README.md) |
| Rust KV-cache crate | [`rust_kv_cache/README.md`](../rust_kv_cache/README.md), [V2 report](../docs/rust-kv-cache-v2-report.md), [V2 guide](../docs/VICTOR-RUST-KV-V2-MORNING.md) |

## Repository layout

| Path | What it is |
|---|---|
| `vllm/` | Git submodule: our vLLM 0.18.1 fork (V100 fixes, extra metrics, opt-in Rust block pool). Its `.venv/` is the serving environment. |
| `vllm_playground/` | Everything for experiments: `run.sh`, `experiments/*.json`, `workload_sim/`, `slurms/_job.slurm`, `mock_gpu.py`, `bench/`, `results/`, `grafana/` |
| `rust_kv_cache/` | Rust (PyO3) block pool that vLLM can use instead of its Python `BlockPool` |
| `docs/` | Reports, learning logs, Rust KV-cache handoff notes |
| `benchmarks/results/` | CPU microbenchmark results for the Rust KV cache (not workload results; not for Grafana) |
| `ffi_testing/`, `rust_playground/`, `variables/` | Early Rust/FFI experiments |

---

## 1. Environment setup

### 1.1 Cluster facts

- Log in to the cluster login node (`pod`), which has internet and `git`. Submit jobs from there with Slurm.
- GPU jobs use the `gpu` partition (Tesla V100-SXM2-32GB). **GPU nodes have no internet and no `git`.**
  Download models and the trace on the login node; `run.sh` records git state at submit time.
- V100 is sm70: no bf16 (servers run `--dtype half`) and no FlashAttention (vLLM uses `TRITON_ATTN`).

### 1.2 Clone

```bash
git clone --recurse-submodules git@github.com:ElijahAmir08/rust-ML-runtime.git
cd rust-ML-runtime
git submodule update --init vllm      # if you cloned without --recurse-submodules
```

The parent repo pins the vLLM commit. Use `git submodule update` (without `--remote`) so you get the pinned commit.

### 1.3 vLLM serving environment (`vllm/.venv`)

Build vLLM from source in dev (editable) mode. Full steps are in
[`vllm_playground/setup_vllm.md`](../vllm_playground/setup_vllm.md). In short, from `vllm/`:

```bash
uv venv --python 3.12 --seed --managed-python
source .venv/bin/activate
uv pip install torch torchvision torchaudio --extra-index-url https://download.pytorch.org/whl/cu129
(cd requirements && grep -v '^torch==' cuda.txt | uv pip install -r -)   # cuda.txt includes -r common.txt, so run it from requirements/
uv pip install setuptools_scm
export MAX_JOBS=4 CUDA_HOME=/sw/cuda/cuda-12.9 TORCH_CUDA_ARCH_LIST="7.0"
uv pip install -e . --no-build-isolation
uv pip install pandas            # needed by the workload simulator; not a vLLM dependency
```

The working environment reports `vllm 0.18.1 | torch 2.10.0+cu128`, with vLLM's kernels compiled against
CUDA 12.9 (`/sw/cuda/cuda-12.9`, which `_job.slurm` also sets). Don't upgrade torch/CUDA in this venv. The
compiled `vllm/vllm/_C*.so` files are ignored by git and belong to this build. Switching the `vllm/` submodule
to another commit that only changes Python files keeps them working.

Check it:

```bash
vllm/.venv/bin/python -c "import vllm, vllm._C, torch; print(vllm.__version__, vllm.__file__, torch.__version__)"
# vllm.__file__ must be .../rust-ML-runtime/vllm/vllm/__init__.py (the editable source tree)
```

Optional extras (into the same venv): `nixl` for disaggregated prefill/decode (see `setup_vllm.md`), and
`py-spy` for `"profile": true` experiments.

### 1.4 Model and workload trace (login node)

```bash
vllm/.venv/bin/hf download Qwen/Qwen2.5-7B-Instruct      # into ~/.cache/huggingface, which GPU nodes read offline
```

The workload simulator samples request lengths and arrival times from the Azure LLM inference trace
(conversation, 1 week, May 2024), from [Azure/AzurePublicDataset](https://github.com/Azure/AzurePublicDataset)
(`AzureLLMInferenceTrace_conv_1week.csv`, ~1.1 GB). Put it at
`vllm_playground/AzureLLMInferenceTrace_conv_1week.csv` (git-ignored):
`curl -L -o vllm_playground/AzureLLMInferenceTrace_conv_1week.csv https://github.com/Azure/AzurePublicDataset/releases/download/dataset-llm-2024/AzureLLMInferenceTrace_conv_1week.csv`. Every experiment except the
synthetic `kv_churn` scenario needs it: `baseline`/`scheduler`/`kv_cache` sweeps sample their lengths from
it, and replays use its timestamps.

### 1.5 Rust KV-cache extension (only for Rust-backend experiments)

The Rust block pool is a PyO3 extension (`_rust_kv_cache`) built **into the serving venv**. It needs a
Rust toolchain with edition 2024 (Rust ≥ 1.85; `rustup` puts it in `~/.cargo/bin`) and `maturin`.

```bash
cd rust-ML-runtime
export PATH="$HOME/.cargo/bin:$PATH"
unset CONDA_PREFIX                  # maturin refuses to run if both a conda env and the venv are active
source vllm/.venv/bin/activate
uv pip install --python vllm/.venv/bin/python --no-deps 'maturin>=1.16,<2'     # once
python -m maturin develop --uv --manifest-path rust_kv_cache/Cargo.toml --release --locked
python -c 'import _rust_kv_cache as m; print(m.__version__, m.API_VERSION, m.BUILD_PROFILE)'
# must print: 0.2.0 2 release
```

Rebuild after any change to `rust_kv_cache/src/`. Never benchmark a debug build. vLLM refuses an extension
with the wrong API version.

Tests (CPU only, so the login node works):

```bash
# Rust unit tests: they embed Python, so point them at the venv's libpython
export PYO3_PYTHON=$(which python)
export LD_LIBRARY_PATH="$(python -c 'import sysconfig; print(sysconfig.get_config_var("LIBDIR"))'):${LD_LIBRARY_PATH:-}"
(cd rust_kv_cache && cargo test --release --locked)                 # 20 tests

# vLLM-side tests of the Rust pool (test-only packages: uv pip install --python vllm/.venv/bin/python pytest pytest-asyncio tblib)
(cd vllm && python -m pytest -q tests/v1/core/test_rust_block_pool.py)   # 18 tests
```

Most other `tests/v1/core` tests fail on the login node with `Failed to infer device type` because there is
no GPU, and they fail the same way with both backends. With `VLLM_KV_CACHE_BACKEND=rust` some tests also
fail with `Rust KV cache requires one plain FullAttentionSpec group` / `does not support events ...` /
`does not support EAGLE ...`. Those are features the Rust pool refuses on purpose (see §2.4), not bugs.

### 1.6 Grafana (your own machine)

Grafana runs locally in Docker (Docker Desktop on a Mac). Nothing connects to the cluster. Copy the
results to your machine first (they are committed to git, or `rsync` `vllm_playground/results/` from the
cluster). See §5.

---

## 2. Running experiments

All commands run from `vllm_playground/` on the login node. One entry point (`run.sh`), one job template
(`slurms/_job.slurm`), and one JSON file per experiment in `experiments/`. Every entry in an experiment's
`runs` list becomes **one Slurm job** with its own GPU(s) and its own vLLM server. All runs are submitted in
parallel.

```bash
cd vllm_playground
./run.sh --list                            # every experiment and its one-line description
./run.sh --dry-run mock_kv_churn_small     # exact server command, workload command and sbatch flags; submits nothing
./run.sh mock_kv_churn_small               # submit every run -> results/mock_kv_churn_small/<run>/
./run.sh baseline_v1 --only kv_cache       # submit just one run (repeatable)
./run.sh smoke --tag after_fix             # write a new copy to results/smoke_after_fix/
./run.sh --after 12345 baseline_v1         # start only after job 12345 succeeds
./run.sh --local smoke --only scheduler    # run inline on a GPU node you are already on (e.g. inside srun)
```

Monitor with `squeue -u $USER` and `tail -f results/<experiment>[_<tag>]/<run>/slurm-<jobid>.out`. Every
submission is appended to `experiments/runs.tsv` (time, job id, run, git commit, uncommitted file count).

### 2.1 What a job does

1. Activates the experiment's venv (`server.venv`, normally `../vllm/.venv`) and records node, GPU, versions
   and KV backend in `env.txt`.
2. Starts `vllm serve <model> --dtype half --max-model-len … <server.args>` on `127.0.0.1` and waits for
   `/health` (up to 15 min; the first start compiles and captures CUDA graphs).
3. For sweeps, sends 60 s of **unmeasured** priming traffic at the run's highest rate unless `"prime": false`.
   This absorbs a one-time stall on a fresh server. Priming output goes to `results/_priming/`.
4. Runs the workload simulator. Before every rate/repeat it resets vLLM's prefix cache, so a later rate can't
   get false cache hits from an earlier rate's identical prompts.
5. Stops the server.

### 2.2 Results are never overwritten

`run.sh` refuses to submit into a run folder that already exists, or into an experiment folder whose
`experiment.json` differs from the current config. To run again, use `--tag <name>`, which writes to
`results/<experiment>_<tag>/`. Keep the experiment JSON unchanged when you want the results to be comparable.
If you change the workload, make a new experiment file.

### 2.3 Smoke tests first

Before a long experiment (and after changing vLLM or the Rust crate), run a short check with a tag:
`smoke` (real GPU, ~10 min), `mock_smoke` (mocked model plus a py-spy flamegraph, ~10 min), `dp2_smoke`,
`pd_smoke` (2 GPUs).

### 2.4 Python vs Rust KV-cache backend

Python is the default. To run any experiment with the Rust block pool, build the extension (§1.5), then
set the backend **in the submitting shell** (`sbatch --export=ALL` passes it to the job) and give the run the
tag `rust`:

```bash
VLLM_KV_CACHE_BACKEND=rust ./run.sh mock_kv_churn_small --tag rust   # -> results/mock_kv_churn_small_rust/
VLLM_KV_CACHE_BACKEND=rust ./run.sh mock_replay --tag rust           # -> results/mock_replay_rust/
```

Don't edit the experiment JSON for this. The same file, seeds and run names are what make `<experiment>` and
`<experiment>_rust` directly comparable in Grafana (§5.3).

When `VLLM_KV_CACHE_BACKEND` is set, the job sets `VLLM_KV_CACHE_ATTESTATION_DIR=<run>/kv_backend/`. The vLLM
engine writes one `pool-<pid>-*.json` there describing the pool it **actually** built (pool class, block
count, prefix caching, source hashes, Rust binary hash/version/build profile). Right after the server is
healthy, the job checks that file. It aborts with `KV backend check FAILED` instead of producing mislabeled
results. The `slurm-*.out` log shows `KV backend check ok: vllm.v1.core.rust_block_pool.RustBlockPool …`.

The Rust pool supports one plain full-attention KV-cache group, with prefix caching on or off. It refuses
(fails at startup) sliding-window/hybrid models, speculative decoding/EAGLE, KV connectors (so **not** `pd_*`
experiments), context parallelism, KV-cache events, and block-residency metrics. Ordinary Prometheus metrics,
including everything the dashboards use, still work.

---

## 3. Reading an experiment file

`experiments/<name>.json` fully describes an experiment. `bench/resolve.py` validates it: unknown keys are
errors, so a typo fails at submit time. Annotated example (real JSON has no comments):

```jsonc
{
  "description": "one line, shown by ./run.sh --list",
  "notes": "free text: why these settings, what to look for",
  "seed": 0,                                     // required; repeat i of a run uses seed + i
  "server": {
    "model": "Qwen/Qwen2.5-7B-Instruct",         // default
    "max_model_len": 8192,                       // default; also the simulator's clip length
    "args": ["--num-gpu-blocks-override", "1024"],  // extra `vllm serve` flags (here: KV cache = 1024 blocks x 16 tokens)
    "venv": "../vllm/.venv",                     // which vLLM build serves
    "mock_gpu": {"step_ms": 0},                  // optional: skip model execution (mock_gpu.py); see below
    "profile": true,                             // optional: py-spy flamegraph -> profile.svg
    "pd": true                                   // optional: disaggregated prefill/decode on 2 GPUs (needs "gpus": 2)
  },
  "slurm": {"partition": "gpu", "gpus": 1, "cpus": 8, "mem": "64G", "time": "3:00:00"},
  "runs": [                                      // one Slurm job per entry
    {"name": "kv_churn", "mode": "sweep", "scenario": "kv_churn",
     "rates": [20, 40, 60], "repeats": 3, "duration": 120, "warmup": 30, "long_ctx": 4096},
    {"name": "replay_0514", "mode": "replay",
     "start": "2024-05-14 10:00", "hours": 6, "speedup": 6, "rate_scale": 0.0019}
  ]
}
```

**Sweep runs** (`"mode": "sweep"`) send Poisson arrivals at each rate in `rates` (req/s) for
`warmup + duration` seconds. Only requests arriving after `warmup` are measured. Each rate is repeated
`repeats` times. Defaults: `repeats` 3, `duration` 180, `warmup` 45, `prime` true, `short_ctx` 512,
`long_ctx` 3072. The `scenario` picks request lengths:

| scenario | prompt / output lengths | stresses |
|---|---|---|
| `baseline` | all trace rows | everything, realistic mix |
| `scheduler` | trace rows with prompt ≤ `short_ctx` | many short concurrent requests (scheduler, batching) |
| `kv_cache` | trace rows with prompt ≥ `long_ctx` | long contexts (KV-cache capacity) |
| `kv_churn` | synthetic: prompt uniform in [`long_ctx`, `max_model_len` − 16], output 1–16 tokens | KV block allocate/free churn, preemption when the cache is small |

**Replay runs** (`"mode": "replay"`) replay the trace's real arrival times starting at `start` for `hours`,
compressed `speedup`×, keeping a `rate_scale` fraction of requests. Load ≈ trace rate (45–75 req/s) ×
`speedup` × `rate_scale`.

**Mock-GPU runs** (`server.mock_gpu`; experiments named `mock_*`): the server starts with
`--worker-cls mock_gpu.MockWorker --load-format dummy`. After a real startup, the forward pass, logits and
sampler are skipped and every step returns random tokens instantly. The API server, tokenizer, scheduler,
**KV-cache block manager**, worker input prep and detokenizer all still run for real. That makes mock runs
measure vLLM's CPU-side cost, and they're the right place to see a Rust vs Python KV-manager difference.
Their latencies are **not** real inference latencies. A mock run still needs a GPU node.

**Reproducibility.** The same seed, scenario, rate, `duration`, `warmup` and ctx settings produce the same
requests (arrival times, prompt tokens, lengths) in any experiment. That's why experiments that differ only
in `server` settings can be compared request-for-request. Output lengths are fixed (`ignore_eos`).

Full details: [`workload_sim.md`](../vllm_playground/workload_sim.md) ("Running an experiment on the cluster",
"Mock-GPU runs", "kv_churn scenario").

---

## 4. Reading results

Each run lands in `vllm_playground/results/<experiment>[_<tag>]/<run>/`:

| file | contents |
|---|---|
| `../experiment.json` | the config exactly as submitted |
| `sweep_<scenario>_summary.csv` / `replay_<start>_summary.csv` | **start here**: one row per rate × repeat (or replay repeat) with every summary metric |
| `sweep_<scenario>_rate<r>_rep<i>.csv` / `replay_<start>_rep<i>.csv` | one row per request: arrival, lengths, TTFT, TPOT, E2E, normalized latency, mean ITL, error |
| `…_server.csv` | vLLM gauges every second: running (batch), waiting (queue), KV-cache usage, counters |
| `*_run_info.json` | simulator arguments, trace file, host, GPU, vLLM version |
| `server_cmd.txt`, `server.log`, `server_config_lines.txt` | exact `vllm serve` command, full server log, the config lines (attention backend, KV-cache size, …) |
| `env.txt`, `git.txt`, `slurm-<job>.out` | node/GPU/versions/KV backend; commits and uncommitted files at submit time; job log |
| `kv_backend/pool-*.json` | (when a backend was requested) proof of which KV pool the server built |
| `mock_steps.csv`, `mock_steps_summary.{csv,md}` | (mock runs) per-engine-step timing: `cycle_ms`, `worker_ms`, batch size, preemptions. Summarize with `python3 bench/mock_steps.py results/<exp>/<run>` |
| `profile.svg` | (`"profile": true`) py-spy flamegraph; open in a browser |
| `MERGED.md` | some runs in this folder were replaced by a rerun (see `bench/merge_rerun.py`); says which and why |

**Check validity first** in the summary CSV:
- `successes` = `requests` (failed requests are dropped from the latency stats).
- `client_max_lag_ms` is small (a warning prints above 100 ms; if it's large the client, not vLLM, was the
  bottleneck).
- `srv_prefix_cache_hit_rate` ≈ 0 (prompts are random tokens).
- For Rust runs, `slurm-*.out` contains `KV backend check ok`.

**Then the key metrics:** `steady_requests_per_s` (throughput; levels off at saturation while `offered_rps`
keeps rising), `ttft_p50_ms`/`ttft_p99_ms` (queueing + prefill), `tpot_*`/`itl_*` (decode step time),
`e2e_*`, `norm_latency_mean_ms` (the PagedAttention paper's headline curve), `srv_waiting_*` (queue depth),
`srv_kv_cache_usage_*`, `srv_preemptions`. For mock runs, also `mock_steps_summary.md` (µs per engine step,
per request, per token). Every column is defined in
[`workload_sim.md` → Summary metrics](../vllm_playground/workload_sim.md).

---

## 5. Grafana

### 5.1 Start

On your machine (Docker required), with the results copied into `vllm_playground/results/`:

```bash
cd vllm_playground/grafana
docker compose up -d              # reads ../results; first start downloads Grafana + SQLite plugin
docker compose run --rm loader    # after adding/changing results, then refresh the browser
docker compose down               # stop (-v also deletes the stored database)
```

Open <http://localhost:3000>. To load another folder, put `RESULTS_DIR=<folder>` (e.g. `../results_archive`)
in front of **both** `up` and `run --rm loader`. The
loader turns every `*_summary.csv` under that folder into a SQLite database. The experiment name is the first
folder below it, so `results/mock_kv_churn_small_rust/…` shows up as experiment `mock_kv_churn_small_rust`.
Ignore the `_priming` experiment (unmeasured warm-up traffic). The CPU microbenchmark CSVs in
`benchmarks/results/` use a different schema and don't belong in this loader.

### 5.2 Dashboards

| Dashboard | Use it for |
|---|---|
| **vLLM baseline: overview** | One experiment: per scenario, every metric against offered rate (median over repeats), plus a table of every run. Click a run to open it in *run detail*. |
| **vLLM run detail** | Runs over time: arrivals/completions, batch size, queue, KV-cache usage, latency per 10 s window, one dot per request. *Experiment(s)* and *Run* are multi-select, so you can overlay e.g. rate 80 of `mock_kv_churn_small` and `mock_kv_churn_small_rust`. |
| **vLLM: compare experiments** | Several experiments side by side: one bar per experiment at every offered rate for throughput, queue, KV use, TTFT/ITL/TPOT/E2E p50 and p99, preemptions, prefix hit rate; replays side by side; a table of all runs. **This is the main view for A/B comparisons.** |

Sweep runs are placed at 2000-01-01 00:00 UTC, so the time axis reads as elapsed time. Replays are placed at
the trace's own time of day.

### 5.3 Which experiments are comparable

Two runs are request-for-request comparable when they share seed, scenario, rate, duration, warmup and ctx
settings. In the compare dashboard a missing bar means one experiment didn't run that rate.

| Question | Select together | Comparable at |
|---|---|---|
| **Rust vs Python KV manager** | `<exp>` + `<exp>_rust` (e.g. `mock_kv_churn_small` + `mock_kv_churn_small_rust`, `mock_replay` + `mock_replay_rust`) | every run and rate (same JSON, only the backend differs) |
| Async vs sync scheduling; prefix caching on/off | `baseline_v1`, `baseline_v1_sync_sched`, `baseline_v1_no_prefix_cache` | every run, rate and the replay (only `server.args` differ) |
| 2 GPUs: data-parallel vs disaggregated P/D | `dp2_v1` + `pd_v1` | every run, rate and the replay |
| 1 GPU vs 2 GPUs | `baseline_v1` + `dp2_v1` / `pd_v1` | overlapping sweep rates only: scheduler 4, 8, 12; baseline 0.5, 1, 1.5; kv_cache 0.1, 0.2, 0.3, 0.45. The 2-GPU replay uses `rate_scale` 0.0038 (2× load), so compare it per GPU, not request-for-request. |
| KV-cache size (full vs 1,024 blocks), real GPU | `kv_churn` + `kv_churn_small`; `kv_churn_probe` + `kv_churn_small_probe` | every rate |
| KV-cache size, mocked model | `mock_kv_churn_probe` + `mock_kv_churn_small_probe` (all rates); `mock_kv_churn` + `mock_kv_churn_small` | the full sweeps share only rates 20 and 80 |
| Quick checks | `dp2_smoke` + `pd_smoke`; `timing_check` + `timing_check_pd` | every run |

**Not comparable:**
- Mock vs real-GPU experiments. Mock latencies leave out the model, and their rates are 10–100× higher.
- `mock_replay` vs `baseline_v1`'s replay. Same trace window, but ~100× the load.
- A probe vs its full sweep. Different duration/warmup means different request sets, even at the same rate.
  Probes exist to choose the full sweep's rates.

`baseline_v1` and `baseline_v1_sync_sched` had false prefix-cache hits at 4 rates (scheduler 4, baseline 0.5,
kv_cache 0.1/0.15), from before the per-run cache reset. Those runs were rerun and merged in. See `MERGED.md`
in each scenario folder; the reruns' own folders are in `results_archive/`.

---

## 6. Experiment catalogue

`./run.sh --list` prints these, and each file's `notes` explains its settings. Unless noted, the model is
Qwen2.5-7B-Instruct fp16 on one V100-32GB.

| Group | Experiments | What |
|---|---|---|
| Real-GPU baseline | `baseline_v1` | stock vLLM: `scheduler`, `baseline`, `kv_cache` sweeps + 6 h replay of 2024-05-14 |
| Baseline variants | `baseline_v1_sync_sched`, `baseline_v1_no_prefix_cache` (+ `*_rerun`) | async scheduling off; prefix caching off |
| 2 GPUs | `dp2_v1`, `pd_v1` (+ `dp2_smoke`, `pd_smoke`) | 2 data-parallel replicas vs prefill GPU + decode GPU over NIXL |
| KV churn, real GPU | `kv_churn`, `kv_churn_small` (+ `_probe`) | long prompts / 1–16 token outputs, full vs 16,384-token KV cache |
| Mocked model | `mock_baseline`, `mock_kv_churn`, `mock_kv_churn_small`, `mock_replay` (+ `_probe`) | vLLM's CPU side under far higher load than the GPU allows |
| Rust KV backend | `<mock experiment>_rust` (run with `--tag rust`, §2.4) | same as the Python experiment, Rust block pool |
| Checks | `smoke`, `mock_smoke`, `reset_check`, `timing_check`, `timing_check_pd` | short sanity/diagnostic runs |

---

## 7. Rust KV-cache prototype

`rust_kv_cache/` keeps block metadata, reference counts, the free list and the prefix-cache map in a persistent
Rust object. vLLM's Python `KVCacheManager` calls it through a thin adapter (`vllm/vllm/v1/core/rust_block_pool.py`)
when `VLLM_KV_CACHE_BACKEND=rust`. Request handling, scheduling decisions and GPU tensors stay in vLLM. V2
(crate `0.2.0`, native API 2) adds single-block fast paths, reused validation buffers and direct prefix-hash
lookup.

- Origin branches: project `codex/rust-kv-cache-manager-v2`, vLLM submodule
  `codex/vllm-rust-kv-cache-manager-v2` (a separate history in the same GitHub repo; check it out only inside
  `vllm/`, never at the project root).
- [V2 report](../docs/rust-kv-cache-v2-report.md): optimizations, CPU microbenchmarks, validation.
- [V2 guide](../docs/VICTOR-RUST-KV-V2-MORNING.md): Codex's gated real-GPU comparison helper
  (`rust_kv_cache/run_v2_comparison.py`). It runs `smoke`/`baseline_v1`. For our mock experiments use §2.4.
- V1 history: [integration report](../docs/rust-kv-cache-integration-report.md),
  [quickstart](../docs/victor-rust-kv-quickstart.md), [Dec 7 package](../handoff/rust-kv-cache/README.md).
