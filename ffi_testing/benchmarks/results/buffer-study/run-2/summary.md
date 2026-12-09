# Buffer vs tuple interface

Median [Q1, Q3] ns/request; lower is faster. Quartiles describe trials, not confidence intervals. Every Rust mode runs the same rust_scheduler code.

## Complete FIFO simulation

`python_reference` and `rust_tuples` return a list of tuples; the buffer modes return a uint64 array. `prealloc` reuses one output array; `alloc` creates one per call; `from_list` also builds the input array from the Python tuples inside the timed call.

| Requests | Mode | Time | Python / mode |
| ---: | --- | ---: | ---: |
| 100 | python_reference | 195.13 [194.78, 197.18] | 1.00x |
| 100 | rust_tuples | 118.94 [116.35, 125.77] | 1.64x |
| 100 | rust_buffer_prealloc | 32.23 [28.18, 34.45] | 6.05x |
| 100 | rust_buffer_alloc | 27.21 [27.10, 27.49] | 7.17x |
| 100 | rust_buffer_from_list | 254.98 [254.69, 256.56] | 0.77x |
| 1000 | python_reference | 192.01 [191.12, 192.36] | 1.00x |
| 1000 | rust_tuples | 78.68 [77.50, 79.52] | 2.44x |
| 1000 | rust_buffer_prealloc | 13.19 [13.12, 13.23] | 14.56x |
| 1000 | rust_buffer_alloc | 13.52 [13.50, 13.61] | 14.21x |
| 1000 | rust_buffer_from_list | 229.01 [228.25, 230.69] | 0.84x |
| 10000 | python_reference | 201.00 [200.65, 202.20] | 1.00x |
| 10000 | rust_tuples | 89.30 [87.65, 89.86] | 2.25x |
| 10000 | rust_buffer_prealloc | 15.72 [15.61, 15.81] | 12.79x |
| 10000 | rust_buffer_alloc | 15.52 [15.41, 15.68] | 12.95x |
| 10000 | rust_buffer_from_list | 227.23 [225.40, 231.08] | 0.88x |
| 100000 | python_reference | 207.46 [204.11, 211.20] | 1.00x |
| 100000 | rust_tuples | 111.68 [109.74, 127.56] | 1.86x |
| 100000 | rust_buffer_prealloc | 15.81 [15.22, 17.03] | 13.13x |
| 100000 | rust_buffer_alloc | 16.64 [15.64, 29.20] | 12.47x |
| 100000 | rust_buffer_from_list | 252.31 [251.56, 253.17] | 0.82x |

## Queue fill/drain in batches

Prepared batches (list slices or array views), built outside timing. `deque_batch` and `rust_tuples_batch` dequeue into Python lists of tuples; `rust_buffer_batch` writes into views of one preallocated array.

| Requests | Batch | Mode | Enqueue | Dequeue |
| ---: | ---: | --- | ---: | ---: |
| 100 | 100 | deque_batch | 6.53 [6.51, 6.55] | 32.38 [32.16, 32.41] |
| 100 | 100 | rust_tuples_batch | 34.88 [34.80, 35.00] | 40.32 [40.28, 40.70] |
| 100 | 100 | rust_buffer_batch | 11.28 [11.25, 11.41] | 7.20 [7.15, 7.25] |
| 1000 | 256 | deque_batch | 5.55 [5.53, 5.57] | 28.23 [27.99, 28.41] |
| 1000 | 256 | rust_tuples_batch | 29.44 [29.24, 29.49] | 38.66 [38.49, 38.80] |
| 1000 | 256 | rust_buffer_batch | 5.54 [5.50, 5.61] | 4.40 [4.39, 4.40] |
| 1000 | 1000 | deque_batch | 5.39 [5.38, 5.40] | 32.40 [32.13, 32.44] |
| 1000 | 1000 | rust_tuples_batch | 28.61 [28.02, 28.66] | 37.34 [36.71, 37.60] |
| 1000 | 1000 | rust_buffer_batch | 4.96 [4.88, 5.05] | 3.90 [3.89, 3.90] |
| 10000 | 256 | deque_batch | 6.01 [5.97, 6.04] | 29.95 [29.89, 30.20] |
| 10000 | 256 | rust_tuples_batch | 29.37 [29.26, 29.69] | 48.87 [47.93, 49.05] |
| 10000 | 256 | rust_buffer_batch | 4.84 [4.74, 4.88] | 4.22 [4.22, 4.26] |
| 10000 | 10000 | deque_batch | 5.83 [5.80, 5.87] | 36.07 [35.62, 36.32] |
| 10000 | 10000 | rust_tuples_batch | 29.29 [29.11, 29.58] | 45.82 [45.55, 46.20] |
| 10000 | 10000 | rust_buffer_batch | 4.04 [3.96, 4.06] | 3.49 [3.49, 3.50] |
| 100000 | 256 | deque_batch | 6.19 [6.12, 6.21] | 29.79 [29.63, 30.08] |
| 100000 | 256 | rust_tuples_batch | 30.57 [30.49, 30.96] | 52.12 [50.85, 54.14] |
| 100000 | 256 | rust_buffer_batch | 5.50 [5.43, 5.58] | 4.56 [4.53, 4.56] |
| 100000 | 100000 | deque_batch | 5.91 [5.78, 6.04] | 36.19 [36.06, 36.34] |
| 100000 | 100000 | rust_tuples_batch | 31.18 [30.35, 32.00] | 55.85 [54.95, 57.06] |
| 100000 | 100000 | rust_buffer_batch | 4.65 [4.59, 4.68] | 3.80 [3.79, 3.81] |
