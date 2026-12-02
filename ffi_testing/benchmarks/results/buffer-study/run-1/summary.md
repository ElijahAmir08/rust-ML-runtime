# Buffer vs tuple interface

Median [Q1, Q3] ns/request; lower is faster. Quartiles describe trials, not confidence intervals. Every Rust mode runs the same rust_scheduler code.

## Complete FIFO simulation

`python_reference` and `rust_tuples` return a list of tuples; the buffer modes return a uint64 array. `prealloc` reuses one output array; `alloc` creates one per call; `from_list` also builds the input array from the Python tuples inside the timed call.

| Requests | Mode | Time | Python / mode |
| ---: | --- | ---: | ---: |
| 100 | python_reference | 194.06 [193.31, 194.15] | 1.00x |
| 100 | rust_tuples | 115.78 [108.88, 121.78] | 1.68x |
| 100 | rust_buffer_prealloc | 28.45 [23.95, 33.31] | 6.82x |
| 100 | rust_buffer_alloc | 27.38 [27.19, 27.69] | 7.09x |
| 100 | rust_buffer_from_list | 253.26 [252.83, 253.71] | 0.77x |
| 1000 | python_reference | 187.91 [186.13, 191.00] | 1.00x |
| 1000 | rust_tuples | 78.30 [77.48, 78.56] | 2.40x |
| 1000 | rust_buffer_prealloc | 12.69 [12.65, 12.79] | 14.81x |
| 1000 | rust_buffer_alloc | 13.23 [13.17, 13.25] | 14.20x |
| 1000 | rust_buffer_from_list | 227.85 [226.50, 228.49] | 0.82x |
| 10000 | python_reference | 197.89 [197.41, 203.60] | 1.00x |
| 10000 | rust_tuples | 88.79 [88.26, 91.36] | 2.23x |
| 10000 | rust_buffer_prealloc | 16.16 [16.12, 16.28] | 12.25x |
| 10000 | rust_buffer_alloc | 16.11 [15.16, 16.15] | 12.28x |
| 10000 | rust_buffer_from_list | 228.41 [227.22, 229.53] | 0.87x |
| 100000 | python_reference | 203.08 [201.58, 204.13] | 1.00x |
| 100000 | rust_tuples | 132.79 [126.73, 137.17] | 1.53x |
| 100000 | rust_buffer_prealloc | 22.80 [22.45, 24.55] | 8.91x |
| 100000 | rust_buffer_alloc | 33.40 [31.99, 36.34] | 6.08x |
| 100000 | rust_buffer_from_list | 255.68 [251.15, 264.16] | 0.79x |

## Queue fill/drain in batches

Prepared batches (list slices or array views), built outside timing. `deque_batch` and `rust_tuples_batch` dequeue into Python lists of tuples; `rust_buffer_batch` writes into views of one preallocated array.

| Requests | Batch | Mode | Enqueue | Dequeue |
| ---: | ---: | --- | ---: | ---: |
| 100 | 100 | deque_batch | 6.46 [6.43, 6.63] | 32.41 [32.28, 32.68] |
| 100 | 100 | rust_tuples_batch | 34.66 [34.27, 34.79] | 40.95 [40.43, 41.18] |
| 100 | 100 | rust_buffer_batch | 10.85 [10.78, 10.95] | 6.75 [6.71, 6.80] |
| 1000 | 256 | deque_batch | 5.48 [5.45, 5.53] | 28.10 [27.86, 28.21] |
| 1000 | 256 | rust_tuples_batch | 29.44 [28.90, 29.53] | 38.37 [38.02, 38.45] |
| 1000 | 256 | rust_buffer_batch | 5.61 [5.59, 5.62] | 4.06 [4.05, 4.07] |
| 1000 | 1000 | deque_batch | 5.31 [5.29, 5.32] | 31.95 [31.77, 32.01] |
| 1000 | 1000 | rust_tuples_batch | 28.46 [27.71, 28.55] | 37.28 [37.17, 37.63] |
| 1000 | 1000 | rust_buffer_batch | 4.93 [4.92, 4.96] | 3.58 [3.57, 3.61] |
| 10000 | 256 | deque_batch | 6.00 [5.86, 6.07] | 30.54 [29.96, 30.66] |
| 10000 | 256 | rust_tuples_batch | 29.71 [29.67, 29.87] | 48.58 [48.09, 48.79] |
| 10000 | 256 | rust_buffer_batch | 5.23 [5.21, 5.25] | 3.93 [3.92, 3.93] |
| 10000 | 10000 | deque_batch | 5.68 [5.64, 5.74] | 35.71 [35.37, 35.87] |
| 10000 | 10000 | rust_tuples_batch | 28.30 [28.16, 28.34] | 45.58 [45.31, 46.14] |
| 10000 | 10000 | rust_buffer_batch | 4.45 [4.45, 4.48] | 3.23 [3.22, 3.24] |
| 100000 | 256 | deque_batch | 6.10 [5.98, 6.15] | 29.62 [29.47, 29.76] |
| 100000 | 256 | rust_tuples_batch | 29.89 [29.62, 30.09] | 52.08 [50.85, 52.84] |
| 100000 | 256 | rust_buffer_batch | 5.48 [5.44, 6.21] | 4.25 [4.18, 4.26] |
| 100000 | 100000 | deque_batch | 5.90 [5.88, 5.97] | 36.22 [35.99, 36.51] |
| 100000 | 100000 | rust_tuples_batch | 36.31 [33.61, 38.12] | 55.83 [54.27, 56.05] |
| 100000 | 100000 | rust_buffer_batch | 4.61 [4.55, 5.06] | 3.51 [3.46, 3.55] |
