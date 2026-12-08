# rust-ML-runtime

Disclaimer from Victor: Much of my code is generated via Claude. However, I verify it myself.


**Team:** Elijah-Amir Hodges and Victor Nardi
UCSB CMPSC 263 Runtime Systems project investigating Rust/Python interoperability with vLLM

## Research Question

Can moving related CPU-side bookkeeping into Rust improve the runtime after
including Python/Rust conversion costs?

## Rust KV-cache prototype

An optional Rust-backed block pool is integrated into the pinned vLLM source.
Python remains the default. The implementation has local CPU correctness and
benchmark coverage; normal vLLM tests and V100 inference remain unverified.
See the [integration report](docs/rust-kv-cache-integration-report.md) and
[build/test guide](rust_kv_cache/README.md) for scope, results, and reproduction.
The [Victor quickstart](docs/victor-rust-kv-quickstart.md) gives the exact transfer,
GPU validation, workload, and Grafana steps.
The [complete partner package](handoff/rust-kv-cache/README.md) contains the
downloadable ZIP and both local feature histories.

