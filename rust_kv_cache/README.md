# Rust KV-cache bookkeeping

This is the V2 crate: version `0.2.0`, native API `2`. It provides persistent
CPU-side block bookkeeping for the pinned vLLM source. Python is the default;
`VLLM_KV_CACHE_BACKEND=rust` selects the Rust-backed pool in supported configurations.

Start with [Reproducing results](../docs/REPRODUCING-RESULTS.md) for Windows and
Linux release builds, `demo-kv`, CPU experiments, and correctness tests. The
[implementation guide](../docs/RUST-KV-IMPLEMENTATION.md) explains ownership,
PyO3, prefix caching, reference counts, and the V2 optimizations.

```bash
python -m maturin develop --manifest-path rust_kv_cache/Cargo.toml --release --locked
python -c "import _rust_kv_cache as m; print(m.__version__, m.API_VERSION, m.BUILD_PROFILE)"
demo-kv
```

Expected extension metadata: `0.2.0 2 release`. Build inside the activated
virtual environment on the target platform. Windows binaries cannot be reused
on Linux. The CPU source-harness demo needs the recursively checked-out vLLM
source, but does not install or run the full vLLM package.

For actual Linux GPU inference and the existing HTTP/Grafana workloads, follow
[Victor's V2 guide](../docs/VICTOR-RUST-KV-V2-MORNING.md). Use the serving
process's existing environment and matching compiled vLLM extensions.

Rust owns block metadata, reference counts, cached hashes, and free-list order.
Python retains request mappings, scheduling decisions, and GPU tensors. The
supported integration is one plain full-attention group. Unsupported hybrid,
sliding-window, speculative, connector, context-parallel, cache-event, and
residency-metric configurations fail explicitly.

The [V2 report](../docs/rust-kv-cache-v2-report.md) and
[saved validation](../benchmarks/results/rust-kv-cache-v2/validation/README.md)
separate CPU measurements, normal package tests, local CUDA correctness, and
target V100 serving work that remains unverified. The older
[V1 report](../docs/rust-kv-cache-integration-report.md),
[V1 quickstart](../docs/victor-rust-kv-quickstart.md), and
[V1 handoff](../docs/rust-kv-cache-handoff.md) remain as historical records.
