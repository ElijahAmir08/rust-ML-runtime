# Local queue measurements

Times are median [Q1, Q3] ns/request; lower is faster.
Quartiles describe retained trials in this process, not confidence intervals.

## Queue size 17

| Mode | Batch | Input | Enqueue | Dequeue |
| --- | ---: | --- | ---: | ---: |
| deque_batch | 1 | prepared | 58.44 [57.91, 58.91] | 287.68 [283.07, 293.87] |
| deque_batch | 1 | sliced | 145.38 [144.22, 145.96] | 282.77 [280.88, 283.93] |
| deque_batch | 8 | prepared | 23.55 [23.38, 23.72] | 93.15 [92.45, 93.19] |
| deque_batch | 8 | sliced | 46.79 [46.47, 47.46] | 96.52 [96.14, 96.54] |
| deque_batch | 17 | prepared | 18.03 [17.94, 18.08] | 66.63 [66.53, 67.07] |
| deque_batch | 17 | sliced | 31.57 [31.19, 31.64] | 64.97 [64.61, 65.13] |
| deque_copy_batch | 1 | prepared | 148.63 [145.43, 149.84] | 317.65 [313.50, 320.80] |
| deque_copy_batch | 1 | sliced | 241.76 [241.03, 251.99] | 313.97 [311.91, 322.21] |
| deque_copy_batch | 8 | prepared | 68.96 [67.54, 70.27] | 127.52 [126.47, 127.55] |
| deque_copy_batch | 8 | sliced | 95.06 [94.96, 100.27] | 128.67 [128.23, 128.74] |
| deque_copy_batch | 17 | prepared | 56.72 [55.77, 61.29] | 101.18 [98.97, 106.25] |
| deque_copy_batch | 17 | sliced | 71.49 [70.14, 77.82] | 100.10 [98.63, 106.08] |
| deque_copy_single | 1 | individual | 52.76 [52.54, 80.73] | 83.88 [83.03, 124.94] |
| deque_single | 1 | individual | 34.24 [34.13, 59.13] | 50.11 [49.58, 75.80] |
| rust_batch | 1 | prepared | 202.23 [197.16, 208.01] | 308.72 [303.75, 312.17] |
| rust_batch | 1 | sliced | 294.61 [290.03, 298.94] | 304.41 [302.45, 305.72] |
| rust_batch | 8 | prepared | 82.66 [82.08, 87.81] | 101.47 [99.23, 103.49] |
| rust_batch | 8 | sliced | 112.99 [111.80, 113.20] | 101.72 [100.18, 102.88] |
| rust_batch | 17 | prepared | 68.22 [66.65, 87.70] | 65.09 [64.90, 84.61] |
| rust_batch | 17 | sliced | 84.57 [81.72, 85.13] | 69.15 [67.69, 70.42] |
| rust_single | 1 | individual | 107.75 [106.58, 109.01] | 97.57 [96.36, 98.74] |

## Queue size 103

| Mode | Batch | Input | Enqueue | Dequeue |
| --- | ---: | --- | ---: | ---: |
| deque_batch | 1 | prepared | 50.04 [48.63, 50.73] | 260.84 [260.74, 266.27] |
| deque_batch | 1 | sliced | 128.67 [128.48, 129.16] | 268.67 [265.83, 275.15] |
| deque_batch | 8 | prepared | 11.73 [11.62, 14.45] | 69.68 [68.28, 92.32] |
| deque_batch | 8 | sliced | 25.02 [24.94, 25.61] | 69.56 [68.84, 70.07] |
| deque_batch | 103 | prepared | 6.40 [6.36, 6.66] | 38.50 [38.35, 43.36] |
| deque_batch | 103 | sliced | 11.12 [10.80, 13.91] | 38.91 [38.79, 54.09] |
| deque_copy_batch | 1 | prepared | 147.18 [143.20, 174.30] | 302.52 [301.46, 334.17] |
| deque_copy_batch | 1 | sliced | 230.64 [225.03, 231.82] | 296.87 [295.04, 300.92] |
| deque_copy_batch | 8 | prepared | 53.71 [53.55, 53.88] | 104.57 [104.24, 104.84] |
| deque_copy_batch | 8 | sliced | 69.97 [69.22, 73.00] | 104.85 [104.69, 108.85] |
| deque_copy_batch | 103 | prepared | 41.87 [41.60, 42.37] | 73.35 [72.44, 73.79] |
| deque_copy_batch | 103 | sliced | 48.62 [48.49, 48.76] | 73.73 [73.49, 74.04] |
| deque_copy_single | 1 | individual | 42.45 [42.23, 42.63] | 70.24 [69.14, 70.71] |
| deque_single | 1 | individual | 24.03 [24.01, 24.11] | 33.48 [33.39, 34.05] |
| rust_batch | 1 | prepared | 171.49 [168.45, 177.05] | 299.91 [296.65, 320.26] |
| rust_batch | 1 | sliced | 264.08 [260.25, 274.76] | 304.25 [301.27, 306.07] |
| rust_batch | 8 | prepared | 52.58 [52.10, 53.23] | 80.99 [80.08, 81.11] |
| rust_batch | 8 | sliced | 69.15 [67.76, 70.19] | 82.02 [81.36, 82.63] |
| rust_batch | 103 | prepared | 36.42 [34.92, 36.75] | 46.04 [46.00, 46.28] |
| rust_batch | 103 | sliced | 39.68 [38.79, 50.24] | 46.92 [46.60, 50.33] |
| rust_single | 1 | individual | 84.71 [83.69, 86.75] | 91.26 [90.61, 92.23] |
