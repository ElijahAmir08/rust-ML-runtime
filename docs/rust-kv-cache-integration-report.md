# Rust-backed KV-cache bookkeeping for vLLM

This report records V1. See the [V2 report](rust-kv-cache-v2-report.md) and
[V2 morning guide](VICTOR-RUST-KV-V2-MORNING.md) for the current V2 work.

**Project:** Analyzing Rust and vLLM for Inference Optimization  
**Team:** Elijah-Amir Hodges and Victor Nardi  
**Course:** UCSB CMPSC 263 — Runtime Systems  
**Instructor:** Chandra Krintz

This work adds a selectable Rust-backed `BlockPool` to the actual vLLM cache
manager construction path. The scheduler, `KVCacheManager`, coordinator, and
request-to-block mappings remain in Python. Rust owns the selected pool's block
metadata, free-list order, reference counts, and prefix-cache lookup state.

The implementation passes the limited CPU tests described below. Normal vLLM
package tests and GPU inference remain unverified. The measured results in this
report are CPU component and manager-workflow results, not inference speedups.

## Starting point and isolation

The implementation was developed on local branch
`feature/rust-kv-cache-manager`, based on parent `main` commit
`edb037312f9e828a958ba0eb111db4f90ec62ef4`. A read-only remote check on
December 7 confirmed that GitHub's `main` matched that commit. The original
vLLM feature branch used the same name and started at
`a26e8dc7ff2111a005144d775ecf9cebf56c45b2`.

Both original working trees were clean. Separate checkouts were created in the
ChatGPT workspace, sharing existing local Git objects rather than downloading
another vLLM history. The Desktop working trees, `main`, and `finalizing-report`
were not switched or edited. During the initial December 7 implementation,
no remote branches were pushed and no pull requests were created. Previous FIFO
implementations, tests, figures, logs, and saved results remain unchanged.

On December 8, the review publication was prepared on parent branch
`codex/rust-kv-cache-manager`, starting from `finalizing-report` at `7384c64`
and merging the complete Rust feature history through `85b00a0`. The vLLM
companion branch, `codex/vllm-rust-kv-cache-manager`, uses merge commit
`5fa5d20152deb8ef97cb066e54ed74348eba9d0a`, combining the original Rust commit
`374fdcd41cd38ff73b3406ee3305cc189bc4f075` with Victor's newer metrics work at
`6257033`. The review setup uses `ElijahAmir08/rust-ML-runtime` for both histories,
with separate root directory trees. The companion vLLM branch was pushed there
on December 8. The feature's submodule URL points to that repository and remains
pinned by its recorded vLLM commit.

The December 7 CPU datasets retain their original source and binary hashes;
they were not retimed or rewritten for this publication merge. Merging newer
source and making it available for review do not establish an inference
improvement. After the publication merge, the 15 Rust tests and 46 limited CPU
source-harness checks were rerun and passed; Ruff also passed. Normal vLLM
package tests and GPU inference remain unverified. The current checkout
instructions are in the [partner quickstart](victor-rust-kv-quickstart.md).

## Why replace the pool together

The previous FIFO study showed that individual PyO3 queue calls can lose to
Python's optimized deque. The actual free-block queue is different: it is a
Python intrusive doubly linked list supporting removal from the middle. Pool
allocation also updates references and evicts cached metadata. Replacing only
the queue would leave those Python loops in place.

The new component performs related updates in one native call. It is an
integrated subset of KV-cache management, not a full Rust scheduler or a rewrite
of GPU KV storage. Whether it reduces GPU waiting still requires profiling in
the real model environment.

## Execution path and changed behavior

The relevant source files are:

- [`KVCacheManager`](../vllm/vllm/v1/core/kv_cache_manager.py): retains its existing
  token arithmetic, capacity checks, skipped-block cleanup, and cache commitment.
- [`KVCacheCoordinator`](../vllm/vllm/v1/core/kv_cache_coordinator.py): selects the
  original pool or `RustBlockPool` at construction. The unitary full-attention
  coordinator uses a batched native prefix scan when the Rust pool is selected.
- [`SingleTypeKVCacheManager`](../vllm/vllm/v1/core/single_type_kv_cache_manager.py):
  retains request maps and allocation sequencing. Full-attention common-prefix
  counting can use one native operation.
- [`Scheduler`](../vllm/vllm/v1/core/sched/scheduler.py): retains admission,
  preemption, token budgets, and output construction. It rejects unsupported
  connector, speculative, and encoder-decoder configurations for the Rust mode.
- [`envs.py`](../vllm/vllm/envs.py): registers `VLLM_KV_CACHE_BACKEND`, defaulting
  to Python. This CPU-only selection does not alter the GPU compilation key.
- [`rust_block_pool.py`](../vllm/vllm/v1/core/rust_block_pool.py): provides the pool
  adapter, canonical block views, and startup configuration checks.
- [`Rust core`](../rust_kv_cache/src/lib.rs): owns persistent pool bookkeeping.

Running and waiting requests still enter `KVCacheManager.allocate_slots()`.
It removes skipped blocks, asks the coordinator for the required capacity,
checks the pool, attaches computed blocks, allocates additional blocks, and
commits cache metadata when permitted. In particular, skipped-block cleanup can
happen before an insufficient-capacity return. No whole-manager rollback
semantics were introduced.

## State ownership and interface

Rust stores indexed block metadata and a doubly linked free list using block
IDs. Normal allocation, touch, and release update multiple blocks per call.
Prefix-cache keys use the existing precomputed hash bytes plus the original
four-byte big-endian group ID. Token hashing, salts, and request hash generation
are not replaced.

The native cache preserves the earliest inserted remaining block when several
physical blocks have the same hash. A singleton entry avoids an inner-map
allocation; expanded entries use an ordered map with expected constant-time
insertion and removal. Removing duplicates does not change physical block IDs.

The pool creates one Python view per physical block and returns that same object
on allocation and lookup. `ref_cnt` and hash properties read the native owner.
No separately updated Python copy of those fields is maintained. The null block
remains block 0 and never enters the free list. Its signed counter behavior is
preserved separately from normal-block underflow checks.

The main native methods are `get_new_blocks`, `touch`, `free_blocks`,
`cache_hashes`, `get_cached_block`, `cached_prefix`, `evict_blocks`, and
`reset_prefix_cache`. Extra inspection methods support differential tests and
the Python compatibility views. Calls remain serialized with the GIL; no unsafe
Rust or GIL-release experiment was added.

## Supported configurations and limits

The integration accepts one exact `FullAttentionSpec` group, equal hash and
attention block sizes, DCP/PCP size 1, and decoder-only execution. Prefix caching
can be enabled or disabled. Events, residency metrics, sliding/chunked attention,
MLA, sinks, hybrid groups, speculative decoding, and KV-transfer connectors are
rejected for Rust. Unsupported settings do not silently use incomplete state.

Python remains the default and does not need the extension installed. The
original pool implementation remains available unchanged.

Some private/debug behavior is intentionally narrower: block IDs and null flags
are read-only, foreign pool objects are rejected, and `_cache` exposes an
inspection snapshot rather than a mutable native dictionary. Invalid batches
are checked before mutation, including duplicate release patterns that would
corrupt the upstream free list. These differences do not establish compatibility
with arbitrary external consumers of private pool fields.

## Correctness validation

The native tests cover ordering, arbitrary unlink, shared references, exhaustion,
null handling, duplicate hashes, reuse, eviction, reset, overflow, invalid-input
atomicity, and long seeded operation sequences.

The CPU source-harness tests execute the checked-out allocator, coordinator,
single-type manager, cache-interface, and `KVCacheManager` definitions. They
compare Python and Rust after repeated operations, including complete output
records, free order and links, references, hashes, duplicate lookup order, and
canonical object identity. They also exercise prefix sharing, common-prefix
counts, capacity checks for cached free hits, delayed cache commitment, zeroing
ID drains, prefix statistics, and unsupported settings.

The harness bypasses heavyweight package imports and uses lightweight requests
with prepared hashes and a dtype placeholder. It does not replace the target
allocation algorithms, but it also does not test production Request hashing,
GPU tensors, normal vLLM imports, or inference. Nine existing source test bodies
run unchanged, and two original map-test bodies also run against Rust views.

Ten additional normal-import cases are provided in
[`test_rust_block_pool.py`](../vllm/tests/v1/core/test_rust_block_pool.py). They
have not passed in a supported vLLM environment. Local collection stopped before
tests ran because `gguf` was missing; installing that dependency was rejected by
automatic approval review. There is also a platform mismatch: the local host
uses Windows, Python 3.14, and PyTorch 2.11 CPU, whereas this vLLM checkout
requires Python below 3.14 and declares PyTorch 2.10.0 for its build. No normal
vLLM suite or V100 inference pass is claimed.

| Validation group | Outcome |
| --- | --- |
| New Rust unit tests | 15 passed |
| Limited CPU source-harness checks | 46 passed |
| Existing FIFO Rust/Python/benchmark tests | 44 passed |
| New normal-import vLLM pytest cases | 10 authored; collection blocked, zero ran |
| GPU inference smoke or A/B comparison | Not run |

The 105 passing checks combine the three completed groups; they do not include
normal-import or GPU tests. The original FIFO study was rebuilt only to check
regressions; its performance study was not rerun. Ruff formatting/checks and
Clippy with warnings denied passed on the relevant new code. The full upstream
pre-commit/mypy suite was not run in this unsupported environment.

## Benchmark design

The release extension is timed through Python, including extraction, adapter
work, native bookkeeping, and result construction. The final runs record source
hashes, lockfiles, the loaded native `.pyd` binary hash, wrapper hash, environment,
arguments, raw samples, and summary statistics. A debug or unidentified build is
rejected. Each experiment has two process runs using the same code and different
case-order seeds; their measurements are reported separately.

The local build used Rust/Cargo 1.99.1, PyO3 0.29.3, and Maturin 1.16.0.

The pool experiment uses 4,097 physical blocks including reserved block 0,
batches of 1, 8, 32, and 128, 300 iterations per sample, two warm-ups, and nine
measured trials. Cases include allocation, free, touch, insertion, individual
hit/miss lookup, full/partial/first-miss prefix scans, and complete
allocate/cache/free cycles. Inputs are prepared outside timing. Isolated phases
exclude their cleanup; the compound timer includes the full repeated cycle.
Results are normalized per configured input block. For an early-miss scan,
that is not the number of hashes actually visited; multiply by batch size for
time per complete scan.

The manager experiment runs the actual CPU manager/coordinator/single-type/pool
workflow with one active request at a time. It includes prefix lookup, prefill
allocation, ID export, common-prefix counting, two decode steps, and release.
It uses 8, 32, or 128 prompt blocks, 100 request workflows per sample, two
warm-ups, and nine trials. Cold requests have unique prefixes; warm requests
share a seeded prefix. Hash fixtures, construction, cache reset, and validation
are outside timing. Results are per complete request workflow. A separate
short-prompt probe uses one 16-token prompt block and 300 workflows per sample,
with the same two warm-ups and nine trials in each of two processes.
For `B` prompt blocks, cold requests contain `B * 16` prompt tokens and warm
requests contain `B * 16 + 1` tokens. The extra warm token forces work after
the shared full blocks; the one-block probe therefore uses 16/17 prompt tokens.

Cyclic GC is disabled per sample and restored; reference counting remains
active. Quartiles describe trial variability, not confidence intervals. Timer
diagnostics are not subtracted. Windows frequency, affinity, and background load
are not controlled. Synthetic prehashed inputs and one active request do not
represent the complete serving workload.

## Results

The final datasets are [pool run 1](../benchmarks/results/rust-kv-cache/pool-final-1/), [pool run 2](../benchmarks/results/rust-kv-cache/pool-final-2/), [manager run 1](../benchmarks/results/rust-kv-cache/manager-final-1/), and [manager run 2](../benchmarks/results/rust-kv-cache/manager-final-2/). The additional [one-block run 1](../benchmarks/results/rust-kv-cache/manager-short-1/) and [one-block run 2](../benchmarks/results/rust-kv-cache/manager-short-2/) address the short-prompt motivation. Together the six datasets contain 2,112 raw rows including warm-ups and 192 summary rows. Each pair uses seeds 263 and 264. All six record the same release binary and source hashes. Saved medians and inclusive quartiles were independently recomputed from raw samples.

The table shows Python median time divided by Rust median time. Values above 1 favor Rust. Each cell is **run 1 / run 2**, without pooling the trials. These are selected batch sizes; all four sizes are in the CSVs.

| Pool operation | Batch 1 | Batch 32 | Batch 128 |
| --- | ---: | ---: | ---: |
| Allocate | 1.66 / 1.60 | 3.04 / 3.11 | 3.16 / 3.11 |
| Free | 1.13 / 1.11 | 1.20 / 1.18 | 1.25 / 1.21 |
| Touch | 0.67 / 0.66 | 1.86 / 1.83 | 2.02 / 2.04 |
| Cache insertion | 1.01 / 1.01 | 1.54 / 1.60 | 1.63 / 1.65 |
| Individual cached-hit lookups | 0.89 / 0.89 | 0.97 / 0.99 | 1.01 / 0.99 |
| Individual cache-miss lookups | 1.03 / 1.05 | 1.09 / 1.12 | 1.11 / 1.12 |
| Complete prefix, all hits | 1.35 / 1.39 | 2.71 / 2.63 | 3.20 / 3.15 |
| Complete prefix, first miss | 1.23 / 1.30 | 1.16 / 1.26 | 1.24 / 1.27 |
| Complete prefix, partial hit | 1.23 / 1.25 | 1.99 / 1.99 | 2.42 / 2.39 |
| Allocate/cache/free cycle | 1.19 / 1.19 | 1.81 / 1.81 | 1.88 / 1.87 |

Allocation and the complete prefix scan benefited from moving related work into native calls. The combined allocate/cache/free cycle was about 1.19–1.88x faster in these selected cases. Scalar touch remained slower, and individual cache-hit lookups generally did not improve. Near-1.00 ratios should not be treated as clear improvements.

The complete manager workflow has a smaller benefit because request maps, ID exports, scheduling-related calculations, and Python control flow remain. Times below are **microseconds per complete request workflow**, not per block or token.

| Workflow | Prompt blocks | Python / Rust, run 1 (µs) | Python / Rust, run 2 (µs) | Python time / Rust time, runs 1 / 2 |
| --- | ---: | ---: | ---: | ---: |
| Cold unique prefix | 1 | 27.88 / 26.26 | 31.58 / 30.65 | 1.06 / 1.03 |
| Cold unique prefix | 8 | 38.19 / 35.40 | 37.66 / 34.78 | 1.08 / 1.08 |
| Cold unique prefix | 32 | 65.41 / 57.42 | 64.26 / 57.54 | 1.14 / 1.12 |
| Cold unique prefix | 128 | 186.72 / 156.46 | 184.24 / 153.17 | 1.19 / 1.20 |
| Warm shared prefix | 1 | 27.96 / 28.46 | 27.05 / 27.54 | 0.98 / 0.98 |
| Warm shared prefix | 8 | 37.83 / 36.69 | 37.44 / 36.82 | 1.03 / 1.02 |
| Warm shared prefix | 32 | 66.06 / 56.86 | 72.30 / 58.34 | 1.16 / 1.24 |
| Warm shared prefix | 128 | 187.49 / 144.85 | 186.78 / 142.16 | 1.29 / 1.31 |

Across the sixteen size/workflow/run comparisons, ratios ranged from 0.98x to 1.31x. Rust had lower medians in fourteen cases, but the warm one-block workflow was about 2% slower in both runs. Cold one-block improvements were only about 3–6%. These small differences are not claims of statistical significance. These workflows contain no token generation or GPU execution.

For the warm one-block case, variability was:

| Run | Python median [Q1, Q3] µs | Rust median [Q1, Q3] µs | Python / Rust CV (%) |
| --- | ---: | ---: | ---: |
| 1 | 27.96 [27.32, 28.86] | 28.46 [28.10, 29.32] | 4.91 / 2.91 |
| 2 | 27.05 [26.62, 28.76] | 27.54 [26.61, 27.67] | 4.46 / 11.21 |

This supports investigating a larger bookkeeping boundary, while preserving the distinction between a pool operation, a complete CPU manager workflow, and actual inference. No measured throughput, TTFT, ITL, or GPU-idle improvement is reported.

## Optimization findings

The initial adapter regressed on freeing and cache insertion. Reusing indexed
validation scratch space removed per-call validation maps and temporary arrays.
Cache-key packing moved into the native batch call, and Python stopped creating
a temporary one-element list per cached block.

Testing cache misses exposed another issue: converting every candidate hash
before an immediate miss made a long cold-prefix scan substantially slower.
The adapter now probes the first hash before transferring the remaining scan.
This trades a second call on a full hit for bounded conversion on a first miss.
The duplicate-hash map was also changed to avoid linear deletion costs as
identical cached blocks accumulate.

Earlier exploratory result directories are preserved, not overwritten. Their
initial artifact metadata hashed the Python import wrapper rather than the
loaded native library; they are not the final reproducibility evidence. Use the
final runs for conclusions. The component results alone do not establish the
manager-workflow result, and neither establishes an inference result.

## Build, enable, and test

Follow the [crate guide](../rust_kv_cache/README.md) in the same environment that
runs the modified vLLM checkout. Build the extension on the target platform with
Maturin's release mode. Set `VLLM_KV_CACHE_BACKEND=rust` before starting the engine;
set it to `python` or unset it to restore the original pool. Normal vLLM tests
and inference still need to run in Victor's supported environment.

The [inference driver](../rust_kv_cache/benchmark_inference.py) compares Python
and Rust in separate processes using identical local model paths, fixed token
fixtures, seed, dtype, and engine settings. It verifies the actual Python pool
class and native owner, and checks exact greedy output-token IDs. Timed runs
measure batch latency and throughput; optional separate runs export CPU/CUDA
traces. It does not derive TTFT, ITL, or GPU idle fractions from batch timings.

For streaming TTFT and ITL, use the pinned checkout's existing serving benchmark
in matched server runs. Its local implementation is
[`serve.py`](../vllm/vllm/benchmarks/serve.py). A serving result must be measured
separately from the offline driver and must use the same request stream and
server configuration for both backends.

## What must still be measured

No GPU run was available. The local GPU is an RTX 2080 Ti, not the target V100,
and the installed PyTorch is CPU-only. The target Linux environment, model,
normal imports, and backend behavior must be verified there before presenting
an inference improvement.

CPU/GPU traces should establish whether pool bookkeeping is on the critical
path. Nested inclusive profiler ranges must not be added together, and total
CPU work is not automatically GPU waiting. If a measured fraction `f` of a
serialized critical path improves by `s`, the idealized bound is
`1 / ((1 - f) + f / s)`. No value of `f` is inferred here, and overlap can make
the usable fraction smaller than the measured CPU fraction.

Further tests should cover realistic concurrency, short decode steps, many
shared prefixes, cancellation, and memory overhead of native state plus block
views. Larger integrated gains may require moving request-local bookkeeping as
well, but that would widen the correctness contract.

## Suggested 10–15 minute demonstration

1. Show the original FIFO result and explain why per-operation language calls
   did not help (one minute).
2. Trace scheduler → manager → coordinator → selected pool. Explain what state
   moved and what remains in Python (two minutes).
3. Run native and CPU differential tests, stating the source-harness limits
   (two minutes).
4. Show pool and complete-manager results, including slower cases and the
   difference between those measurements (two to three minutes).
5. In Victor's environment, build the Linux extension, run normal tests, then
   compare the Python and Rust inference commands from the guide. Show exact
   output equivalence and actual selected pool (three minutes, if validated).
6. Inspect CPU/CUDA traces and state whether GPU waiting changed. If those runs
   are unavailable, say that clearly and present them as remaining work
   (one to two minutes).

OpenAI Codex assisted with implementation, tests, benchmarks, analysis, and
documentation. The code and runtime limitations need team review before
publication or submission.
