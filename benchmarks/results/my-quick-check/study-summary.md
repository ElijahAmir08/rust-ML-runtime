# Independent queue study results

This is a local numeric queue/simulation study, not an inference benchmark.
Entries are median [Q1, Q3] ns/request unless stated otherwise.
Each run is a separate process. Quartiles are not confidence intervals.

**Quick smoke run: use full defaults for report measurements.**

Native runs use the constants in benchmark_native.rs, including during --quick.

## Process set 1

### Fill/drain queue, 103 requests

| Mode | Batch | Input | Operation | Time |
| --- | ---: | --- | --- | ---: |
| deque_batch | 103 | prepared | dequeue | 42.53 [42.26, 63.40] |
| deque_batch | 103 | prepared | enqueue | 7.39 [7.25, 9.55] |
| deque_copy_batch | 103 | prepared | dequeue | 80.51 [79.71, 81.75] |
| deque_copy_batch | 103 | prepared | enqueue | 53.60 [50.73, 53.78] |
| deque_copy_single | 1 | individual | dequeue | 80.54 [79.23, 89.93] |
| deque_copy_single | 1 | individual | enqueue | 55.38 [53.04, 57.13] |
| deque_single | 1 | individual | dequeue | 38.31 [37.94, 38.57] |
| deque_single | 1 | individual | enqueue | 24.50 [24.07, 24.80] |
| rust_batch | 103 | prepared | dequeue | 52.05 [47.82, 86.89] |
| rust_batch | 103 | prepared | enqueue | 47.12 [41.54, 109.87] |
| rust_single | 1 | individual | dequeue | 105.78 [101.00, 107.35] |
| rust_single | 1 | individual | enqueue | 97.62 [95.44, 103.37] |

### Full simulation pipeline

Includes input loading, computation, and complete Python output records.

| Requests | Mode | Time |
| ---: | --- | ---: |
| 17 | python_reference | 273.22 [247.99, 336.22] |
| 17 | rust_bulk_simulation | 144.50 [141.18, 178.01] |
| 17 | rust_queue_python_simulation | 874.79 [624.37, 924.37] |
| 103 | python_reference | 181.98 [179.61, 304.64] |
| 103 | rust_bulk_simulation | 95.21 [93.38, 96.08] |
| 103 | rust_queue_python_simulation | 358.09 [343.12, 475.65] |

### Native Rust diagnostic

Queue phases include native result allocation. Simulation excludes queue preload.
These scopes differ from the complete Python-facing pipeline; do not subtract them as exact FFI overhead.

| Requests | Operation | Time |
| ---: | --- | ---: |
| 100 | enqueue | 6.98 [6.68, 7.72] |
| 100 | dequeue | 7.27 [6.93, 8.18] |
| 100 | simulate_fifo | 6.68 [6.65, 7.22] |
| 1000 | enqueue | 4.19 [4.00, 4.39] |
| 1000 | dequeue | 4.50 [4.27, 4.67] |
| 1000 | simulate_fifo | 4.10 [4.04, 4.12] |
| 10000 | enqueue | 8.43 [6.60, 8.94] |
| 10000 | dequeue | 6.00 [5.17, 6.17] |
| 10000 | simulate_fifo | 7.71 [6.12, 8.18] |
| 100000 | enqueue | 16.11 [15.45, 18.47] |
| 100000 | dequeue | 16.07 [13.78, 17.58] |
| 100000 | simulate_fifo | 20.22 [19.24, 20.91] |

### Interleaved queue, maintained depth 103

Paired time is enqueue + dequeue time per remove/add pair, not whole-trace wall time.
Separate per-burst clock reads particularly affect burst size one; no timer cost is subtracted.

| Mode | Burst | Paired time |
| --- | ---: | ---: |
| deque_batch | 1 | 325.00 [320.00, 327.50] |
| deque_batch | 8 | 76.25 [74.69, 76.88] |
| deque_single | 1 | 360.00 [357.50, 367.50] |
| deque_single | 8 | 96.25 [94.69, 177.81] |
| rust_batch | 1 | 535.00 [510.00, 607.50] |
| rust_batch | 8 | 205.00 [164.06, 228.44] |
| rust_single | 1 | 455.00 [427.50, 455.00] |
| rust_single | 8 | 210.00 [206.56, 375.31] |

## Files

Each workload directory contains raw samples, summary CSV/Markdown, and environment information.
suite.json records exact commands, source hashes, binary hashes, and overall status.
logs/ contains the release build, tests, and each run's output.
