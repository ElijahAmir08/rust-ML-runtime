# Analyzing Rust and vLLM for Inference Optimization

**Elijah-Amir Hodges and Victor Nardi — UCSB CMPSC 263, Chandra Krintz**

When is moving CPU-side work from Python to Rust worthwhile, and when does that
improvement matter for LLM inference? This project studies that question through
FIFO queue experiments and a Rust-backed vLLM KV-cache block pool.

## Quick start

Clone the finalization branch with its pinned vLLM source:

```bash
git clone --branch codex/rust-kv-cache-manager-v2-finalize --recurse-submodules \
    https://github.com/ElijahAmir08/rust-ML-runtime.git
cd rust-ML-runtime
```

Create and activate a Python 3.12 virtual environment. With Rust/Cargo and the
platform build tools installed:

```bash
python -m pip install 'maturin>=1.16,<2'
python -m maturin develop --manifest-path rust_kv_cache/Cargo.toml --release --locked
demo-kv
```

The portable fallback is `python scripts/demo_kv.py`. No GPU, PyTorch, or full
vLLM installation is needed for this CPU demo; the pinned vLLM **source** is
needed. See [Reproducing the results](docs/REPRODUCING-RESULTS.md) for complete
Windows PowerShell and Linux Bash setup, tests, and full experiments.

The demo compares Python and Rust during cold and shared-prefix CPU manager
workflows, including PyO3 overhead. It saves fresh results and prints measured
medians. **These are not end-to-end GPU inference speedups.**

## Contributions and findings

- **Original tuple-based FIFO and PyO3:** individual and batched Rust queue calls compared with
  Python's C-backed `collections.deque`. Fine-grained calls were slower in the
  matched experiments; batching reduced overhead but did not beat deque.
  Additional buffer-layout experiments are preserved under `ffi_testing/`.
- **Bulk FIFO simulation:** moving queue operations and scheduling calculations
  into Rust produced CPU improvements after including conversion costs.
- **vLLM analysis:** examined scheduling, CPU/GPU waiting, and the cache operations
  that might benefit from moving related bookkeeping behind one interface.
- **Rust KV-cache integration:** persistent block metadata, free-list order,
  reference counts, and prefix lookup in Rust, with Python block views and an
  optional backend. Scheduling and GPU cache tensors remain in vLLM.
- **V2 optimization:** scalar fast paths and bulk checks reduced native calls
  from about 139 to 11 in the profiled warm 128-block manager workflow. The
  measured CPU manager workflows improved, with individual-operation tradeoffs.
- **GPU correctness:** Python/Rust outputs, prefix reuse, and cleanup matched
  during actual local CUDA inference with a tiny random Qwen2 model. Production
  V100/Qwen2.5-7B serving performance remains unverified.

## Explore the project

| Topic | Entry point |
|---|---|
| Setup, original FIFO experiments, KV-cache benchmarks, and tests | [Reproducing results](docs/REPRODUCING-RESULTS.md) |
| Rust/Python architecture and ownership | [Implementation guide](docs/RUST-KV-IMPLEMENTATION.md) |
| Short presentation walkthrough | [Final demo](docs/FINAL-DEMO.md) |
| V2 methods, measurements, variability, and limitations | [V2 report](docs/rust-kv-cache-v2-report.md) |
| Original queue and simulation findings | [FIFO study](docs/local-study-report.md) |
| Serving, workloads, mock-model experiments, and Grafana | [Serving reference](docs/SERVING-AND-GRAFANA.md) |
| V100 gated Python/Rust comparison | [Victor's V2 guide](docs/VICTOR-RUST-KV-V2-MORNING.md) |
| Branches, validation, and future merge procedure | [Merge readiness](docs/MAIN-MERGE-READINESS.md) |

The `vllm/` submodule pins modified source on the class repository's separate
`codex/vllm-rust-kv-cache-manager-v2` companion branch. Keep the recorded gitlink;
do not use `git submodule update --remote` or merge the companion branch into
the project root. Older V1 experiments and their saved evidence remain available.

Victor's original attribution: much of his code was generated using Claude and
verified by him. AI assistance for other contributions is recorded in the
existing commits and project documentation.
