# Buffer vs tuple interface

Median [Q1, Q3] ns/request; lower is faster. Quartiles describe trials, not confidence intervals. Every Rust mode runs the same rust_scheduler code.

## Complete FIFO simulation

`python_reference` and `rust_tuples` return a list of tuples; the buffer modes return a uint64 array. `prealloc` reuses one output array; `alloc` creates one per call; `from_list` also builds the input array from the Python tuples inside the timed call.

| Requests | Mode | Time | Python / mode |
| ---: | --- | ---: | ---: |
| 100 | python_reference | 191.38 [190.67, 192.82] | 1.00x |
| 100 | rust_tuples | 110.78 [106.88, 124.89] | 1.73x |
| 100 | rust_buffer_prealloc | 34.23 [29.08, 37.00] | 5.59x |
| 100 | rust_buffer_alloc | 26.87 [26.70, 27.08] | 7.12x |
| 100 | rust_buffer_from_list | 253.07 [252.06, 256.07] | 0.76x |
| 1000 | python_reference | 186.98 [186.57, 188.12] | 1.00x |
| 1000 | rust_tuples | 80.06 [79.24, 80.99] | 2.34x |
| 1000 | rust_buffer_prealloc | 12.70 [12.69, 12.71] | 14.73x |
| 1000 | rust_buffer_alloc | 13.07 [13.02, 13.08] | 14.31x |
| 1000 | rust_buffer_from_list | 230.70 [230.27, 232.27] | 0.81x |
| 10000 | python_reference | 202.18 [200.97, 204.52] | 1.00x |
| 10000 | rust_tuples | 96.70 [94.90, 99.12] | 2.09x |
| 10000 | rust_buffer_prealloc | 14.34 [14.26, 14.56] | 14.10x |
| 10000 | rust_buffer_alloc | 14.23 [14.14, 14.44] | 14.21x |
| 10000 | rust_buffer_from_list | 236.21 [231.60, 239.14] | 0.86x |
| 100000 | python_reference | 200.14 [198.94, 202.80] | 1.00x |
| 100000 | rust_tuples | 101.80 [101.68, 106.66] | 1.97x |
| 100000 | rust_buffer_prealloc | 17.99 [15.33, 19.09] | 11.12x |
| 100000 | rust_buffer_alloc | 16.14 [15.03, 17.07] | 12.40x |
| 100000 | rust_buffer_from_list | 235.08 [232.10, 237.19] | 0.85x |

## Queue fill/drain

`*_batch`: prepared batches (list slices or array views) and output views, built outside timing. `*_single`: one request per call (`append`/`popleft`, `enqueue(id, arrival, duration)`/`dequeue()`, or `enqueue_buffer(array[i])`/`dequeue_into(out[i])` with each one-row view made inside the timing). deque and tuple modes dequeue into Python lists of tuples; buffer modes write into a preallocated array.

| Requests | Batch | Mode | Enqueue | Dequeue |
| ---: | ---: | --- | ---: | ---: |
| 100 | 1 | deque_batch | 44.79 [44.64, 44.88] | 241.18 [240.71, 241.49] |
| 100 | 1 | rust_tuples_batch | 150.05 [149.32, 150.46] | 258.31 [258.10, 259.82] |
| 100 | 1 | rust_buffer_batch | 185.91 [183.35, 186.96] | 187.52 [187.39, 189.32] |
| 100 | 1 | deque_single | 20.08 [20.02, 20.10] | 28.13 [27.98, 28.18] |
| 100 | 1 | rust_tuples_single | 88.50 [87.33, 89.37] | 86.69 [85.75, 88.59] |
| 100 | 1 | rust_buffer_single | 281.24 [280.93, 282.81] | 276.50 [276.05, 277.16] |
| 100 | 8 | deque_batch | 11.26 [11.21, 11.41] | 58.93 [58.54, 59.02] |
| 100 | 8 | rust_tuples_batch | 50.93 [50.86, 51.10] | 71.12 [70.66, 72.41] |
| 100 | 8 | rust_buffer_batch | 33.15 [32.87, 33.20] | 28.00 [27.86, 28.24] |
| 100 | 64 | deque_batch | 6.87 [6.84, 6.92] | 33.83 [33.68, 33.95] |
| 100 | 64 | rust_tuples_batch | 35.75 [35.57, 35.99] | 42.83 [42.57, 43.21] |
| 100 | 64 | rust_buffer_batch | 12.93 [12.85, 13.00] | 8.79 [8.66, 8.89] |
| 100 | 100 | deque_batch | 6.51 [6.49, 6.54] | 32.84 [32.63, 33.04] |
| 100 | 100 | rust_tuples_batch | 34.20 [34.20, 34.36] | 40.55 [40.46, 40.75] |
| 100 | 100 | rust_buffer_batch | 10.87 [10.76, 10.95] | 6.66 [6.65, 6.67] |
| 1000 | 1 | deque_batch | 44.57 [44.40, 44.59] | 254.49 [254.07, 254.69] |
| 1000 | 1 | rust_tuples_batch | 145.10 [144.42, 147.61] | 277.11 [274.77, 281.55] |
| 1000 | 1 | rust_buffer_batch | 178.64 [178.33, 180.16] | 184.06 [182.85, 185.69] |
| 1000 | 1 | deque_single | 18.52 [18.48, 18.53] | 30.37 [30.06, 30.68] |
| 1000 | 1 | rust_tuples_single | 82.07 [81.15, 83.10] | 91.13 [90.10, 92.92] |
| 1000 | 1 | rust_buffer_single | 281.39 [281.37, 281.82] | 282.55 [282.13, 282.88] |
| 1000 | 8 | deque_batch | 10.12 [10.09, 10.17] | 55.87 [55.79, 56.14] |
| 1000 | 8 | rust_tuples_batch | 43.86 [43.73, 44.72] | 70.24 [69.66, 71.33] |
| 1000 | 8 | rust_buffer_batch | 26.71 [26.57, 26.78] | 25.35 [25.33, 25.49] |
| 1000 | 64 | deque_batch | 5.97 [5.96, 5.97] | 31.70 [31.58, 31.83] |
| 1000 | 64 | rust_tuples_batch | 30.76 [30.69, 31.47] | 42.25 [42.03, 43.27] |
| 1000 | 64 | rust_buffer_batch | 7.84 [7.79, 7.90] | 6.25 [6.21, 6.27] |
| 1000 | 256 | deque_batch | 5.51 [5.50, 5.53] | 27.98 [27.91, 28.32] |
| 1000 | 256 | rust_tuples_batch | 28.82 [28.68, 29.18] | 38.59 [38.40, 39.20] |
| 1000 | 256 | rust_buffer_batch | 5.60 [5.55, 5.63] | 4.06 [4.05, 4.16] |
| 1000 | 1000 | deque_batch | 5.37 [5.35, 5.38] | 32.72 [32.61, 32.81] |
| 1000 | 1000 | rust_tuples_batch | 27.98 [27.87, 28.03] | 37.45 [37.03, 37.74] |
| 1000 | 1000 | rust_buffer_batch | 4.93 [4.93, 4.97] | 3.59 [3.58, 3.60] |
| 10000 | 1 | deque_batch | 44.69 [44.42, 44.88] | 258.47 [258.18, 259.14] |
| 10000 | 1 | rust_tuples_batch | 144.77 [144.32, 144.96] | 294.10 [293.94, 294.83] |
| 10000 | 1 | rust_buffer_batch | 173.67 [173.25, 173.69] | 175.59 [175.41, 175.95] |
| 10000 | 1 | deque_single | 18.50 [18.47, 18.67] | 31.13 [31.06, 31.77] |
| 10000 | 1 | rust_tuples_single | 80.99 [79.68, 81.48] | 103.89 [102.83, 105.79] |
| 10000 | 1 | rust_buffer_single | 279.22 [278.53, 280.48] | 277.40 [277.33, 277.54] |
| 10000 | 8 | deque_batch | 10.59 [10.48, 10.63] | 56.95 [56.73, 58.09] |
| 10000 | 8 | rust_tuples_batch | 44.25 [44.04, 44.28] | 81.41 [79.92, 82.22] |
| 10000 | 8 | rust_buffer_batch | 27.21 [27.16, 27.42] | 25.51 [25.50, 25.63] |
| 10000 | 64 | deque_batch | 6.46 [6.41, 6.53] | 33.53 [32.65, 33.81] |
| 10000 | 64 | rust_tuples_batch | 31.13 [30.92, 31.73] | 54.73 [53.74, 55.13] |
| 10000 | 64 | rust_buffer_batch | 7.65 [7.61, 7.67] | 6.11 [6.06, 6.13] |
| 10000 | 256 | deque_batch | 5.97 [5.93, 5.99] | 30.91 [30.72, 31.17] |
| 10000 | 256 | rust_tuples_batch | 29.79 [29.46, 29.88] | 52.10 [51.20, 52.80] |
| 10000 | 256 | rust_buffer_batch | 5.34 [5.31, 5.35] | 3.96 [3.95, 3.98] |
| 10000 | 10000 | deque_batch | 5.70 [5.66, 5.86] | 36.25 [36.12, 37.00] |
| 10000 | 10000 | rust_tuples_batch | 28.79 [28.64, 28.86] | 49.30 [48.19, 50.20] |
| 10000 | 10000 | rust_buffer_batch | 4.54 [4.53, 4.56] | 3.25 [3.24, 3.25] |
| 100000 | 1 | deque_batch | 45.08 [45.06, 45.67] | 258.95 [258.67, 259.69] |
| 100000 | 1 | rust_tuples_batch | 145.22 [145.17, 146.04] | 331.01 [301.01, 343.79] |
| 100000 | 1 | rust_buffer_batch | 174.30 [158.62, 185.49] | 209.11 [200.60, 210.37] |
| 100000 | 1 | deque_single | 18.96 [18.91, 19.07] | 31.81 [30.99, 31.94] |
| 100000 | 1 | rust_tuples_single | 83.49 [82.99, 83.67] | 136.17 [121.29, 153.95] |
| 100000 | 1 | rust_buffer_single | 275.57 [275.51, 276.34] | 278.30 [278.28, 278.51] |
| 100000 | 8 | deque_batch | 10.36 [10.34, 10.43] | 54.90 [54.85, 54.95] |
| 100000 | 8 | rust_tuples_batch | 44.04 [43.96, 45.08] | 81.92 [81.32, 82.46] |
| 100000 | 8 | rust_buffer_batch | 25.07 [25.05, 25.77] | 24.43 [24.39, 24.51] |
| 100000 | 64 | deque_batch | 6.33 [6.33, 6.34] | 32.27 [32.10, 32.41] |
| 100000 | 64 | rust_tuples_batch | 32.68 [32.56, 32.99] | 54.88 [54.38, 55.70] |
| 100000 | 64 | rust_buffer_batch | 7.57 [7.55, 7.72] | 6.23 [6.20, 6.23] |
| 100000 | 256 | deque_batch | 5.99 [5.96, 6.14] | 29.99 [29.93, 30.23] |
| 100000 | 256 | rust_tuples_batch | 30.66 [30.40, 31.08] | 53.42 [52.40, 54.61] |
| 100000 | 256 | rust_buffer_batch | 5.44 [5.41, 5.45] | 4.25 [4.23, 4.25] |
| 100000 | 100000 | deque_batch | 5.74 [5.68, 5.98] | 36.47 [36.41, 36.78] |
| 100000 | 100000 | rust_tuples_batch | 30.48 [30.32, 30.75] | 56.43 [56.22, 57.85] |
| 100000 | 100000 | rust_buffer_batch | 4.68 [4.62, 4.75] | 3.52 [3.48, 3.54] |
