# Rust KV-cache CPU experiments

Primary final datasets:

- `pool-final-1/` and `pool-final-2/`: 10 operations × 4 batch sizes × 2 backends; 880 raw rows and 80 summaries per process.
- `manager-final-1/` and `manager-final-2/`: 2 workflows × 3 prompt sizes × 2 backends; 132 raw rows and 12 summaries per process.
- `manager-short-1/` and `manager-short-2/`: one-block short-prompt workflows; 44 raw rows and four summaries per process.

Each case has two warm-ups and nine measured trials. Seeds are 263 and 264.
The loaded native binary and benchmarked sources were identical in all six
final runs. Every environment JSON records actual binary, optional wrapper,
source/configuration hashes, timing boundaries, and the source-harness scope.

The measurements include Python/PyO3 conversion and adapter overhead. They do
not run a model, production Request hashing, GPU kernels, or normal vLLM imports.
Manager workflows execute the actual checked-out CPU method definitions with
prehashed requests. Ratios are computed from per-process medians, not pooled
trials. Q1–Q3 describes trial variation, not confidence intervals.

Earlier directories (`baseline-1`, `optimized-1`, `extended-1`, `final-1`, and
`manager-preliminary-1`) preserve exploratory measurements from intermediate
implementations. Their artifact field hashes Maturin's Python wrapper rather
than the native binary. Do not use them as final binary provenance or rebuild
those exact intermediate versions from the current source. They are kept to
show regressions and design changes; the six primary datasets above are
the primary results.

See [the integration report](../../../docs/rust-kv-cache-integration-report.md)
for numerical tables, limitations, and reproduction instructions.
