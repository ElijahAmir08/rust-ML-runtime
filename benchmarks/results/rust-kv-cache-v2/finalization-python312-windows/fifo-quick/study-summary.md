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
| deque_batch | 103 | prepared | dequeue | 38.50 [38.35, 43.36] |
| deque_batch | 103 | prepared | enqueue | 6.40 [6.36, 6.66] |
| deque_copy_batch | 103 | prepared | dequeue | 73.35 [72.44, 73.79] |
| deque_copy_batch | 103 | prepared | enqueue | 41.87 [41.60, 42.37] |
| deque_copy_single | 1 | individual | dequeue | 70.24 [69.14, 70.71] |
| deque_copy_single | 1 | individual | enqueue | 42.45 [42.23, 42.63] |
| deque_single | 1 | individual | dequeue | 33.48 [33.39, 34.05] |
| deque_single | 1 | individual | enqueue | 24.03 [24.01, 24.11] |
| rust_batch | 103 | prepared | dequeue | 46.04 [46.00, 46.28] |
| rust_batch | 103 | prepared | enqueue | 36.42 [34.92, 36.75] |
| rust_single | 1 | individual | dequeue | 91.26 [90.61, 92.23] |
| rust_single | 1 | individual | enqueue | 84.71 [83.69, 86.75] |

### Full simulation pipeline

Includes input loading, computation, and complete Python output records.

| Requests | Mode | Time |
| ---: | --- | ---: |
| 17 | python_reference | 636.86 [592.16, 661.37] |
| 17 | rust_bulk_simulation | 204.66 [192.77, 360.66] |
| 17 | rust_queue_python_simulation | 1144.12 [899.51, 1359.31] |
| 103 | python_reference | 414.24 [399.03, 511.97] |
| 103 | rust_bulk_simulation | 132.69 [127.10, 151.98] |
| 103 | rust_queue_python_simulation | 648.74 [529.81, 821.26] |

### Native Rust diagnostic

Queue phases include native result allocation. Simulation excludes queue preload.
These scopes differ from the complete Python-facing pipeline; do not subtract them as exact FFI overhead.

| Requests | Operation | Time |
| ---: | --- | ---: |
| 100 | enqueue | 7.57 [7.38, 7.97] |
| 100 | dequeue | 8.09 [7.84, 8.63] |
| 100 | simulate_fifo | 7.38 [7.13, 7.84] |
| 1000 | enqueue | 4.48 [4.20, 4.80] |
| 1000 | dequeue | 4.94 [4.68, 5.37] |
| 1000 | simulate_fifo | 4.90 [4.35, 5.25] |
| 10000 | enqueue | 10.49 [9.91, 11.86] |
| 10000 | dequeue | 7.42 [6.84, 7.59] |
| 10000 | simulate_fifo | 9.89 [8.88, 12.11] |
| 100000 | enqueue | 21.09 [20.78, 25.11] |
| 100000 | dequeue | 22.62 [18.03, 25.59] |
| 100000 | simulate_fifo | 29.96 [29.66, 31.02] |

### Interleaved queue, maintained depth 103

Paired time is enqueue + dequeue time per remove/add pair, not whole-trace wall time.
Separate per-burst clock reads particularly affect burst size one; no timer cost is subtracted.

| Mode | Burst | Paired time |
| --- | ---: | ---: |
| deque_batch | 1 | 375.00 [367.50, 377.50] |
| deque_batch | 8 | 84.38 [80.94, 84.69] |
| deque_single | 1 | 385.00 [382.50, 385.00] |
| deque_single | 8 | 128.12 [112.19, 129.06] |
| rust_batch | 1 | 510.00 [505.00, 522.50] |
| rust_batch | 8 | 131.25 [128.44, 132.81] |
| rust_single | 1 | 490.00 [475.00, 500.00] |
| rust_single | 8 | 213.75 [210.94, 217.81] |

## Files

Each workload directory contains raw samples, summary CSV/Markdown, and environment information.
suite.json records exact commands, source hashes, binary hashes, and overall status.
logs/ contains the release build, tests, and each run's output.
