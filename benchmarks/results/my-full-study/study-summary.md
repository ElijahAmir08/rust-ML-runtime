# Independent queue study results

This is a local numeric queue/simulation study, not an inference benchmark.
Entries are median [Q1, Q3] ns/request unless stated otherwise.
Each run is a separate process. Quartiles are not confidence intervals.

Native runs use the constants in benchmark_native.rs, including during --quick.

## Process set 1

### Fill/drain queue, 100,000 requests

| Mode | Batch | Input | Operation | Time |
| --- | ---: | --- | --- | ---: |
| deque_batch | 256 | prepared | dequeue | 40.98 [39.62, 41.27] |
| deque_batch | 256 | prepared | enqueue | 8.25 [7.96, 8.44] |
| deque_batch | 1024 | prepared | dequeue | 46.19 [43.25, 50.77] |
| deque_batch | 1024 | prepared | enqueue | 8.30 [7.58, 9.69] |
| deque_copy_batch | 256 | prepared | dequeue | 86.79 [82.20, 89.52] |
| deque_copy_batch | 256 | prepared | enqueue | 60.14 [59.18, 61.84] |
| deque_copy_batch | 1024 | prepared | dequeue | 85.92 [84.00, 87.85] |
| deque_copy_batch | 1024 | prepared | enqueue | 56.81 [54.50, 60.30] |
| deque_copy_single | 1 | individual | dequeue | 80.87 [78.35, 81.73] |
| deque_copy_single | 1 | individual | enqueue | 58.81 [58.16, 59.70] |
| deque_single | 1 | individual | dequeue | 40.44 [37.99, 45.60] |
| deque_single | 1 | individual | enqueue | 23.57 [23.33, 25.57] |
| rust_batch | 256 | prepared | dequeue | 56.75 [55.15, 59.95] |
| rust_batch | 256 | prepared | enqueue | 37.23 [36.33, 39.30] |
| rust_batch | 1024 | prepared | dequeue | 56.84 [55.11, 62.00] |
| rust_batch | 1024 | prepared | enqueue | 37.39 [35.72, 40.08] |
| rust_single | 1 | individual | dequeue | 110.38 [107.52, 111.15] |
| rust_single | 1 | individual | enqueue | 93.96 [92.78, 95.58] |

### Full simulation pipeline

Includes input loading, computation, and complete Python output records.

| Requests | Mode | Time |
| ---: | --- | ---: |
| 100 | python_reference | 169.21 [168.72, 170.14] |
| 100 | rust_bulk_simulation | 84.11 [80.57, 89.29] |
| 100 | rust_queue_python_simulation | 320.38 [317.73, 380.42] |
| 1000 | python_reference | 175.92 [167.85, 180.87] |
| 1000 | rust_bulk_simulation | 77.69 [76.83, 81.95] |
| 1000 | rust_queue_python_simulation | 318.01 [314.59, 324.25] |
| 10000 | python_reference | 185.51 [179.47, 197.51] |
| 10000 | rust_bulk_simulation | 132.66 [130.08, 142.69] |
| 10000 | rust_queue_python_simulation | 336.59 [333.49, 347.27] |
| 100000 | python_reference | 184.87 [183.26, 187.18] |
| 100000 | rust_bulk_simulation | 139.13 [135.35, 145.45] |
| 100000 | rust_queue_python_simulation | 344.33 [340.21, 355.87] |

### Native Rust diagnostic

Queue phases include native result allocation. Simulation excludes queue preload.
These scopes differ from the complete Python-facing pipeline; do not subtract them as exact FFI overhead.

| Requests | Operation | Time |
| ---: | --- | ---: |
| 100 | enqueue | 6.60 [6.51, 7.96] |
| 100 | dequeue | 7.11 [6.94, 8.35] |
| 100 | simulate_fifo | 6.69 [6.63, 6.75] |
| 1000 | enqueue | 3.91 [3.86, 3.96] |
| 1000 | dequeue | 4.39 [4.37, 4.46] |
| 1000 | simulate_fifo | 4.09 [4.06, 4.20] |
| 10000 | enqueue | 8.62 [7.79, 11.24] |
| 10000 | dequeue | 6.46 [6.31, 7.95] |
| 10000 | simulate_fifo | 7.46 [6.87, 8.91] |
| 100000 | enqueue | 13.97 [13.21, 15.23] |
| 100000 | dequeue | 13.83 [12.98, 15.35] |
| 100000 | simulate_fifo | 17.23 [16.75, 18.17] |

### Interleaved queue, maintained depth 10,000

Paired time is enqueue + dequeue time per remove/add pair, not whole-trace wall time.
Separate per-burst clock reads particularly affect burst size one; no timer cost is subtracted.

| Mode | Burst | Paired time |
| --- | ---: | ---: |
| deque_batch | 1 | 322.40 [317.90, 325.25] |
| deque_batch | 8 | 75.40 [74.97, 80.38] |
| deque_batch | 32 | 49.87 [49.58, 52.34] |
| deque_single | 1 | 333.10 [331.75, 356.90] |
| deque_single | 8 | 91.89 [91.59, 93.41] |
| deque_single | 32 | 69.45 [65.63, 77.26] |
| rust_batch | 1 | 475.30 [466.90, 477.45] |
| rust_batch | 8 | 123.30 [118.64, 128.52] |
| rust_batch | 32 | 73.56 [73.06, 73.88] |
| rust_single | 1 | 458.25 [455.70, 492.90] |
| rust_single | 8 | 208.62 [207.43, 213.67] |
| rust_single | 32 | 177.39 [176.32, 179.62] |

## Process set 2

### Fill/drain queue, 100,000 requests

| Mode | Batch | Input | Operation | Time |
| --- | ---: | --- | --- | ---: |
| deque_batch | 256 | prepared | dequeue | 40.09 [39.21, 41.35] |
| deque_batch | 256 | prepared | enqueue | 8.04 [7.72, 8.62] |
| deque_batch | 1024 | prepared | dequeue | 43.90 [43.13, 44.20] |
| deque_batch | 1024 | prepared | enqueue | 8.21 [7.75, 9.22] |
| deque_copy_batch | 256 | prepared | dequeue | 86.45 [85.62, 133.87] |
| deque_copy_batch | 256 | prepared | enqueue | 63.79 [62.87, 64.86] |
| deque_copy_batch | 1024 | prepared | dequeue | 86.87 [82.60, 87.38] |
| deque_copy_batch | 1024 | prepared | enqueue | 60.35 [56.29, 63.23] |
| deque_copy_single | 1 | individual | dequeue | 81.23 [78.48, 85.30] |
| deque_copy_single | 1 | individual | enqueue | 58.55 [57.50, 65.35] |
| deque_single | 1 | individual | dequeue | 37.45 [36.36, 39.14] |
| deque_single | 1 | individual | enqueue | 22.97 [22.28, 24.07] |
| rust_batch | 256 | prepared | dequeue | 55.74 [55.51, 57.10] |
| rust_batch | 256 | prepared | enqueue | 36.75 [35.47, 38.22] |
| rust_batch | 1024 | prepared | dequeue | 58.62 [57.07, 60.29] |
| rust_batch | 1024 | prepared | enqueue | 38.40 [37.92, 40.68] |
| rust_single | 1 | individual | dequeue | 112.05 [109.05, 113.93] |
| rust_single | 1 | individual | enqueue | 93.14 [91.51, 97.57] |

### Full simulation pipeline

Includes input loading, computation, and complete Python output records.

| Requests | Mode | Time |
| ---: | --- | ---: |
| 100 | python_reference | 175.48 [169.78, 177.22] |
| 100 | rust_bulk_simulation | 92.14 [85.05, 98.99] |
| 100 | rust_queue_python_simulation | 322.06 [315.96, 378.05] |
| 1000 | python_reference | 179.88 [169.65, 200.72] |
| 1000 | rust_bulk_simulation | 81.15 [80.15, 93.13] |
| 1000 | rust_queue_python_simulation | 319.03 [315.10, 330.15] |
| 10000 | python_reference | 182.98 [180.93, 186.07] |
| 10000 | rust_bulk_simulation | 136.84 [134.93, 142.46] |
| 10000 | rust_queue_python_simulation | 335.69 [334.48, 353.54] |
| 100000 | python_reference | 187.92 [187.47, 195.68] |
| 100000 | rust_bulk_simulation | 138.19 [128.58, 146.40] |
| 100000 | rust_queue_python_simulation | 347.57 [342.64, 368.57] |

### Native Rust diagnostic

Queue phases include native result allocation. Simulation excludes queue preload.
These scopes differ from the complete Python-facing pipeline; do not subtract them as exact FFI overhead.

| Requests | Operation | Time |
| ---: | --- | ---: |
| 100 | enqueue | 6.44 [6.42, 6.51] |
| 100 | dequeue | 6.93 [6.89, 7.02] |
| 100 | simulate_fifo | 6.69 [6.61, 6.76] |
| 1000 | enqueue | 3.98 [3.90, 4.13] |
| 1000 | dequeue | 4.18 [4.14, 4.39] |
| 1000 | simulate_fifo | 4.18 [3.97, 4.37] |
| 10000 | enqueue | 8.54 [6.47, 9.39] |
| 10000 | dequeue | 5.67 [5.05, 6.36] |
| 10000 | simulate_fifo | 7.12 [5.76, 7.92] |
| 100000 | enqueue | 13.11 [12.74, 13.48] |
| 100000 | dequeue | 11.89 [11.64, 12.25] |
| 100000 | simulate_fifo | 16.18 [15.91, 17.00] |

### Interleaved queue, maintained depth 10,000

Paired time is enqueue + dequeue time per remove/add pair, not whole-trace wall time.
Separate per-burst clock reads particularly affect burst size one; no timer cost is subtracted.

| Mode | Burst | Paired time |
| --- | ---: | ---: |
| deque_batch | 1 | 330.30 [323.85, 341.20] |
| deque_batch | 8 | 77.87 [75.98, 92.22] |
| deque_batch | 32 | 51.47 [49.58, 55.23] |
| deque_single | 1 | 331.65 [329.35, 336.25] |
| deque_single | 8 | 91.20 [91.03, 93.26] |
| deque_single | 32 | 65.98 [65.01, 72.56] |
| rust_batch | 1 | 476.15 [472.30, 479.40] |
| rust_batch | 8 | 124.12 [119.07, 125.57] |
| rust_batch | 32 | 74.94 [72.78, 77.31] |
| rust_single | 1 | 464.15 [459.95, 472.25] |
| rust_single | 8 | 204.31 [202.11, 208.27] |
| rust_single | 32 | 183.37 [176.20, 184.21] |

## Files

Each workload directory contains raw samples, summary CSV/Markdown, and environment information.
suite.json records exact commands, source hashes, binary hashes, and overall status.
logs/ contains the release build, tests, and each run's output.
