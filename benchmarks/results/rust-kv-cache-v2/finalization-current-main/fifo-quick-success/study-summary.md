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
| deque_batch | 103 | prepared | dequeue | 38.07 [37.84, 38.27] |
| deque_batch | 103 | prepared | enqueue | 6.57 [6.53, 6.74] |
| deque_copy_batch | 103 | prepared | dequeue | 76.07 [74.86, 76.16] |
| deque_copy_batch | 103 | prepared | enqueue | 43.75 [43.53, 44.16] |
| deque_copy_single | 1 | individual | dequeue | 70.13 [69.92, 70.47] |
| deque_copy_single | 1 | individual | enqueue | 43.88 [43.88, 45.13] |
| deque_single | 1 | individual | dequeue | 34.03 [33.74, 38.36] |
| deque_single | 1 | individual | enqueue | 25.98 [25.03, 31.78] |
| rust_batch | 103 | prepared | dequeue | 45.71 [45.63, 45.90] |
| rust_batch | 103 | prepared | enqueue | 34.14 [34.13, 34.91] |
| rust_single | 1 | individual | dequeue | 95.71 [94.02, 97.34] |
| rust_single | 1 | individual | enqueue | 82.63 [82.24, 84.01] |

### Full simulation pipeline

Includes input loading, computation, and complete Python output records.

| Requests | Mode | Time |
| ---: | --- | ---: |
| 17 | python_reference | 233.21 [230.55, 252.28] |
| 17 | rust_bulk_simulation | 156.76 [153.68, 160.88] |
| 17 | rust_queue_python_simulation | 457.35 [451.47, 522.43] |
| 103 | python_reference | 223.06 [221.91, 310.25] |
| 103 | rust_bulk_simulation | 98.25 [96.80, 99.48] |
| 103 | rust_queue_python_simulation | 385.24 [375.24, 393.01] |

### Native Rust diagnostic

Queue phases include native result allocation. Simulation excludes queue preload.
These scopes differ from the complete Python-facing pipeline; do not subtract them as exact FFI overhead.

| Requests | Operation | Time |
| ---: | --- | ---: |
| 100 | dequeue | 7.01 [6.93, 7.05] |
| 100 | enqueue | 6.58 [6.54, 6.61] |
| 100 | simulate_fifo | 6.88 [6.66, 7.27] |
| 1000 | dequeue | 4.11 [4.06, 4.17] |
| 1000 | enqueue | 3.86 [3.82, 3.88] |
| 1000 | simulate_fifo | 4.08 [4.04, 4.24] |
| 10000 | dequeue | 5.74 [5.00, 5.97] |
| 10000 | enqueue | 5.74 [4.91, 5.89] |
| 10000 | simulate_fifo | 6.76 [5.29, 7.57] |
| 100000 | dequeue | 11.58 [11.25, 12.17] |
| 100000 | enqueue | 12.25 [11.84, 13.27] |
| 100000 | simulate_fifo | 17.81 [16.64, 19.60] |

### Interleaved queue, maintained depth 103

Paired time is enqueue + dequeue time per remove/add pair, not whole-trace wall time.
Separate per-burst clock reads particularly affect burst size one; no timer cost is subtracted.

| Mode | Burst | Paired time |
| --- | ---: | ---: |
| deque_batch | 1 | 380.00 [372.50, 387.50] |
| deque_batch | 8 | 80.00 [79.06, 83.44] |
| deque_single | 1 | 390.00 [385.00, 395.00] |
| deque_single | 8 | 109.38 [101.56, 110.94] |
| rust_batch | 1 | 535.00 [530.00, 552.50] |
| rust_batch | 8 | 130.00 [128.75, 131.25] |
| rust_single | 1 | 505.00 [500.00, 507.50] |
| rust_single | 8 | 213.12 [209.38, 213.75] |

## Files

Each workload directory contains raw samples, summary CSV/Markdown, and environment information.
suite.json records exact commands, source hashes, binary hashes, and overall status.
logs/ contains the release build, tests, and each run's output.

