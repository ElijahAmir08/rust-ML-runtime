# Experimental Rust KV-cache bookkeeping

This is the V2 crate (`0.2.0`, native API 2). Use
[Victor's V2 morning guide](../docs/VICTOR-RUST-KV-V2-MORNING.md) for the current
checkout and the gated comparison helper. The
[V2 report](../docs/rust-kv-cache-v2-report.md) records the CPU results and
normal-package/GPU validation status. The older quickstart below describes V1.

This crate implements persistent CPU-side block-pool state for the pinned vLLM
checkout. It replaces the pool inside vLLM's existing Python cache manager when
`VLLM_KV_CACHE_BACKEND=rust`. Python is the default.

For Victor's existing GPU and Grafana workflow, start with the
[partner quickstart](../docs/victor-rust-kv-quickstart.md). It includes the GitHub
review checkout, historical offline bundle import, environment checks, tests,
matched workload runs, and dashboard commands. The parent review branch is
`codex/rust-kv-cache-manager`; its pinned vLLM history is hosted on the same
repository's separate `codex/vllm-rust-kv-cache-manager` companion branch.

Rust owns free-block order, reference counts, cached hashes, and duplicate-hash
lookup order. Python keeps request mappings and scheduling decisions. Canonical
Python block views read native state; GPU tensors and kernels are unchanged.

The supported integration is one plain full-attention cache group, with matching
hash/block sizes and no context parallelism, speculative decoding, KV connector,
encoder-decoder model, cache events, or residency metrics. Unsupported settings
raise before inference. This is a BlockPool replacement, not a complete rewrite
of `KVCacheManager`.

## Build in the vLLM environment

Activate the environment that runs the checked-out vLLM source. The pinned vLLM
package requires Python `>=3.10,<3.14`; use Victor's existing supported Linux
environment for inference. Install Maturin there if necessary, then build:

A Rust/Cargo toolchain supporting edition 2024 is also required. The local
validation used Rust and Cargo 1.99.1. Apply the vLLM feature changes to the
working source installation, preserving its existing GPU build artifacts.

```bash
python -m maturin develop --manifest-path rust_kv_cache/Cargo.toml --release --locked
python -c "import _rust_kv_cache; print(_rust_kv_cache.BUILD_PROFILE)"
```

The output must be `release`. Build on the target machine: a Windows `.pyd`
cannot be used as a Linux extension. An offline build also accepts `--offline`
when the Cargo dependencies are already cached.

On the allocated GPU node, check the same Python environment used by the server:

```bash
python -B rust_kv_cache/check_backend.py --backend rust --require-cuda --output target/backend-check-rust.json
```

This uses normal imports, rejects an old installed vLLM copy, verifies the pool
and native owner, and exercises allocation, shared-prefix reuse, and freeing.
It is a CPU manager preflight, not a model inference or running-server check.

## Correctness checks

From the parent project root:

```bash
cargo test --manifest-path rust_kv_cache/Cargo.toml --locked
cargo clippy --manifest-path rust_kv_cache/Cargo.toml --locked --all-targets -- -D warnings
python -B -m unittest discover -s rust_kv_cache/tests -v
```

The unittest command is explicitly a limited CPU source harness. It loads the
actual checked-out block, pool, coordinator, and manager definitions while
bypassing heavyweight package imports. Prehashed lightweight requests replace
model inputs. It does not test normal vLLM imports, production request hashing,
GPU tensors, inference, or the complete upstream test suite.

In a working vLLM environment, also run the new normal-import tests:

```bash
cd vllm
python -c "import vllm; print(vllm.__file__)"
python -m pytest --noconftest -q tests/v1/core/test_rust_block_pool.py
cd ..
```

Verify the extension import first: this module skips when the optional extension
is missing. Confirm that `vllm.__file__` belongs to the modified checkout rather
than an older installed copy. These normal-import tests have not passed on the
local Windows host.

## CPU experiments

Use fresh output directories; the scripts refuse to overwrite results.

```bash
python -B rust_kv_cache/benchmark_pool.py --source-harness --iterations 300 --warmups 2 --trials 9 --seed 263 --output benchmarks/results/rust-kv-cache/pool-new
python -B rust_kv_cache/benchmark_manager.py --source-harness --iterations 100 --warmups 2 --trials 9 --seed 263 --output benchmarks/results/rust-kv-cache/manager-new
```

The pool driver can omit `--source-harness` in a working vLLM environment. The
manager workflow driver deliberately requires the source harness. Both measure
Python-facing execution, including native conversions, and save raw samples,
summaries, source hashes, and the actual native binary hash. The workload scripts
do not fetch models or claim inference speedups.

## Real inference comparison

Use the existing local model directory in Victor's environment. Run Python and
Rust in separate processes with identical arguments:

```bash
python -B rust_kv_cache/benchmark_inference.py --backend python --model "$MODEL" --output benchmarks/results/rust-kv-cache/inference-python --profile
python -B rust_kv_cache/benchmark_inference.py --backend rust --model "$MODEL" --compare-to benchmarks/results/rust-kv-cache/inference-python/outputs.json --output benchmarks/results/rust-kv-cache/inference-rust --profile
```

`MODEL` must name an existing model directory. The driver disables downloads,
uses the same in-process engine configuration, checks the actual selected pool,
and compares exact greedy output-token IDs. It measures complete generation
latency and throughput. Optional separate profiler runs export CPU/CUDA traces.
It does not calculate TTFT, inter-token latency, or GPU idle percentage from
batch timing. Repeat with `--cache-state warm` and new result directories.

For ordinary vLLM use, select the backend before starting the engine:

```bash
export VLLM_KV_CACHE_BACKEND=python
# or: export VLLM_KV_CACHE_BACKEND=rust
```

PowerShell uses `$env:VLLM_KV_CACHE_BACKEND = 'rust'`. Unset the variable or select
`python` to restore the original pool. A missing extension fails clearly only
when Rust is requested.

See the [integration report](../docs/rust-kv-cache-integration-report.md) for
measured results, validation scope, limitations, and the video demonstration.

Implementation, testing, benchmarking, and documentation were developed with
OpenAI Codex assistance.
