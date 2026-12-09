# Analyzing Rust and vLLM for Inference Optimization

**Elijah-Amir Hodges and Victor Nardi — UCSB CMPSC 263 (Runtime Systems), Chandra Krintz**

When is moving CPU-side work from Python to Rust worthwhile, and when does that improvement matter for LLM
inference? We study this from three directions:

1. **FIFO queues across the Python/Rust boundary.** How much does each [PyO3](https://pyo3.rs/) call cost, and
   where should the boundary be?
2. **vLLM serving experiments.** Where does [vLLM](https://docs.vllm.ai/en/latest/) spend its time under
   realistic and stress workloads, on real GPUs and with the model mocked out?
3. **A Rust KV-cache block pool inside vLLM.** Does replacing vLLM's Python block bookkeeping with Rust help,
   in microbenchmarks and in serving?

> **Reproducing anything:** see **[docs/REPRODUCING-RESULTS.md](docs/REPRODUCING-RESULTS.md)**. It lists every
> experiment, what it needs, and the exact commands.

---

## The experiments at a glance

| Family | What we measure | Hardware | Code | Read more |
|---|---|---|---|---|
| **FIFO / PyO3 study** | Rust queue vs Python's [`collections.deque`](https://docs.python.org/3/library/collections.html#collections.deque), per-call vs batched vs one bulk call | any CPU | [`ffi_testing/`](ffi_testing/) | [FIFO study report](docs/local-study-report.md) |
| **vLLM serving baselines** | throughput, TTFT, TPOT/ITL, queueing, KV-cache use for Qwen2.5-7B on V100s: rate sweeps, trace replay, async vs sync scheduling, prefix cache on/off, data-parallel vs [disaggregated prefill/decode](https://docs.vllm.ai/en/latest/features/disagg_prefill.html) | Slurm GPU nodes (V100) | [`vllm_playground/`](vllm_playground/) | [Serving & Grafana guide](docs/SERVING-AND-GRAFANA.md) |
| **Mock-GPU experiments** | vLLM's CPU-side cost (scheduler, KV block manager, I/O) with the model execution skipped, so load can go 10–100× higher | GPU node (model mocked) | [`vllm_playground/mock_gpu.py`](vllm_playground/mock_gpu.py) | [Mock-GPU runs](vllm_playground/workload_sim.md#mock-gpu-runs-vllms-cpu-cost) |
| **Rust KV-cache: CPU benchmarks** | Python vs Rust block pool and full manager workflow, including PyO3 overhead | any CPU | [`rust_kv_cache/`](rust_kv_cache/) | [Implementation guide](docs/RUST-KV-IMPLEMENTATION.md), [V2 report](docs/rust-kv-cache-v2-report.md) |
| **Rust KV-cache: in serving** | the same serving/mock experiments with `VLLM_KV_CACHE_BACKEND=rust`, compared run-for-run with Python in Grafana | Slurm GPU nodes | `vllm_playground/` + `rust_kv_cache/` | [Reproducing → I](docs/REPRODUCING-RESULTS.md#i-python-vs-rust-kv-cache-in-serving) |

## Findings so far

- **Per-call PyO3 is expensive.** Individual Rust queue calls were slower than `deque`. Batching reduced the
  overhead but didn't beat `deque`.
- **Move the whole loop, not single operations.** Running the full FIFO simulation in one Rust call was about
  1.3–2.3× faster than Python, including conversion costs.
- **Rust KV-cache V2.** Scalar fast paths and bulk checks cut native calls from ~139 to 11 in the profiled
  warm 128-block manager workflow, and the measured CPU manager workflows improved. Python and Rust produced
  identical tokens during real CUDA inference with a small random-weight model.
- **Open:** whether these CPU savings change end-to-end serving latency on V100 with Qwen2.5-7B. The
  Rust-vs-Python serving experiments (mock and real GPU) answer this. CPU speedups above are **not** inference
  speedups.

## Quick start

**5-minute CPU demo (no GPU, no full vLLM install).** Compares the Python and Rust KV-cache managers. Needs
Python 3.12, [Rust](https://www.rust-lang.org/tools/install) and [maturin](https://www.maturin.rs/).

```bash
git clone --recurse-submodules https://github.com/ElijahAmir08/rust-ML-runtime.git
cd rust-ML-runtime
python3.12 -m venv .venv && source .venv/bin/activate
python -m pip install 'maturin>=1.16,<2'
python -m maturin develop --manifest-path rust_kv_cache/Cargo.toml --release --locked
demo-kv                      # or: python scripts/demo_kv.py
```

**Serving experiments on the GPU cluster.** Set up the vLLM environment once with
[`vllm_playground/setup_vllm.md`](vllm_playground/setup_vllm.md). Then, from `vllm_playground/`:

```bash
./run.sh --list                                            # every experiment, one line each
./run.sh --dry-run mock_kv_churn_small                     # what would be submitted
./run.sh mock_kv_churn_small                               # submit (one Slurm job per run)
VLLM_KV_CACHE_BACKEND=rust ./run.sh mock_kv_churn_small --tag rust   # same experiment, Rust block pool
```

Results land in `vllm_playground/results/<experiment>[_<tag>]/`. Browse them in
[Grafana](https://grafana.com/docs/grafana/latest/) on your own machine: `cd vllm_playground/grafana && docker compose up`,
then open <http://localhost:3000>. The [Serving & Grafana guide](docs/SERVING-AND-GRAFANA.md#53-which-experiments-are-comparable)
lists which experiments can be compared side by side.

## Where to find things

| I want to… | Go to |
|---|---|
| Recreate any experiment | [docs/REPRODUCING-RESULTS.md](docs/REPRODUCING-RESULTS.md) |
| Set up vLLM on the cluster | [vllm_playground/setup_vllm.md](vllm_playground/setup_vllm.md) (based on vLLM's [developer install](https://docs.vllm.ai/en/latest/contributing/index.html)) |
| Run serving experiments, read results, use Grafana | [docs/SERVING-AND-GRAFANA.md](docs/SERVING-AND-GRAFANA.md) |
| Understand the workload simulator and every metric | [vllm_playground/workload_sim.md](vllm_playground/workload_sim.md) |
| Write or read an experiment file | [Serving guide §3](docs/SERVING-AND-GRAFANA.md#3-reading-an-experiment-file) |
| Understand the Rust KV-cache design | [docs/RUST-KV-IMPLEMENTATION.md](docs/RUST-KV-IMPLEMENTATION.md) |
| See KV-cache measurements and limits | [docs/rust-kv-cache-v2-report.md](docs/rust-kv-cache-v2-report.md) |
| Give the 2-minute demo | [docs/FINAL-DEMO.md](docs/FINAL-DEMO.md) |
| Read the FIFO study | [docs/local-study-report.md](docs/local-study-report.md) |
| Read the final report draft | [docs/final-project-report.md](docs/final-project-report.md) |

## Repository layout

```
rust-ML-runtime/
├── vllm/              git submodule: our vLLM 0.18.1 fork (V100 fixes, extra metrics, opt-in Rust block pool)
├── vllm_playground/   serving experiments: run.sh, experiments/*.json, workload_sim/, mock_gpu.py, results/, grafana/
├── rust_kv_cache/     Rust (PyO3) KV-cache block pool + CPU benchmarks + demo-kv
├── ffi_testing/       FIFO / PyO3 boundary study (ffi_probe, rust_scheduler, benchmarks)
├── benchmarks/        saved Rust KV-cache CPU benchmark results
├── docs/              reports, guides, learning logs
└── scripts/           demo_kv.py (portable demo launcher)
```

The `vllm/` submodule is pinned to commit `85f3b5fc4` on this repository's `codex/vllm-rust-kv-cache-manager-v2`
branch. Use `git submodule update --init` (never `--remote`) to get exactly that commit.

## Background reading

- **vLLM:** [documentation](https://docs.vllm.ai/en/latest/), [PagedAttention paper](https://arxiv.org/abs/2309.06180)
  (the KV-cache block design we modify), [automatic prefix caching design](https://docs.vllm.ai/en/latest/design/prefix_caching.html),
  [metrics design](https://docs.vllm.ai/en/latest/design/metrics.html) (the Prometheus metrics our dashboards plot).
- **Python ↔ Rust:** [PyO3 user guide](https://pyo3.rs/), [maturin](https://www.maturin.rs/).
- **Workload:** [Azure LLM inference trace 2024](https://github.com/Azure/AzurePublicDataset/blob/master/AzureLLMInferenceDataset2024.md)
  (request lengths and arrival times), served model [Qwen2.5-7B-Instruct](https://huggingface.co/Qwen/Qwen2.5-7B-Instruct).
- **Tools:** [Slurm `sbatch`](https://slurm.schedmd.com/sbatch.html), [uv](https://docs.astral.sh/uv/),
  [Docker Compose](https://docs.docker.com/compose/), [Grafana](https://grafana.com/docs/grafana/latest/),
  [py-spy](https://github.com/benfred/py-spy) (flamegraphs), [NIXL](https://github.com/ai-dynamo/nixl) (P/D KV transfer).

---

Victor's original attribution: much of his code was generated using Claude and verified by him. AI assistance
for other contributions is recorded in the commits and project documentation.
