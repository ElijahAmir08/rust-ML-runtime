# Local queue measurements

Median [Q1, Q3] ns per request; lower is faster. Quartiles describe trials, not confidence intervals.
Input: individual calls, prepared batch lists, or batches sliced inside the timer.

| Requests | Batch | Input | Mode | Enqueue | Dequeue |
| ---: | ---: | --- | --- | ---: | ---: |
| 17 | 1 | individual | deque_single | 35.29 [35.13, 35.74] | 50.50 [50.22, 54.11] |
| 17 | 1 | individual | deque_copy_single | 55.15 [54.78, 56.03] | 86.62 [85.77, 87.17] |
| 17 | 1 | individual | rust_single | 112.71 [112.24, 116.65] | 100.74 [99.95, 100.79] |
| 17 | 1 | prepared | deque_batch | 62.57 [60.26, 78.53] | 285.81 [282.68, 341.25] |
| 17 | 1 | prepared | deque_copy_batch | 148.21 [148.11, 148.48] | 320.48 [317.38, 325.00] |
| 17 | 1 | prepared | rust_batch | 222.66 [209.04, 223.53] | 312.42 [307.30, 314.81] |
| 17 | 1 | sliced | deque_batch | 146.61 [146.28, 226.08] | 282.69 [282.63, 353.11] |
| 17 | 1 | sliced | deque_copy_batch | 252.38 [247.48, 257.07] | 325.35 [320.59, 328.85] |
| 17 | 1 | sliced | rust_batch | 313.61 [309.33, 314.12] | 309.24 [308.49, 310.76] |
| 17 | 8 | prepared | deque_batch | 24.92 [24.84, 25.59] | 96.24 [95.22, 101.07] |
| 17 | 8 | prepared | deque_copy_batch | 71.74 [71.14, 85.03] | 132.62 [131.28, 152.47] |
| 17 | 8 | prepared | rust_batch | 87.01 [85.84, 89.33] | 102.39 [100.94, 104.46] |
| 17 | 8 | sliced | deque_batch | 50.06 [48.87, 51.09] | 95.89 [95.33, 97.57] |
| 17 | 8 | sliced | deque_copy_batch | 100.61 [97.12, 109.47] | 130.21 [129.96, 143.87] |
| 17 | 8 | sliced | rust_batch | 118.14 [117.00, 136.73] | 104.11 [104.07, 125.37] |
| 17 | 17 | prepared | deque_batch | 18.84 [18.64, 19.52] | 67.36 [67.09, 67.41] |
| 17 | 17 | prepared | deque_copy_batch | 58.43 [58.12, 62.84] | 104.48 [102.94, 111.41] |
| 17 | 17 | prepared | rust_batch | 68.52 [67.88, 68.85] | 68.24 [68.02, 68.42] |
| 17 | 17 | sliced | deque_batch | 36.91 [35.12, 37.06] | 67.45 [67.39, 71.61] |
| 17 | 17 | sliced | deque_copy_batch | 72.04 [71.53, 72.17] | 103.03 [102.17, 104.61] |
| 17 | 17 | sliced | rust_batch | 85.69 [83.78, 91.02] | 68.48 [68.48, 71.55] |
| 103 | 1 | individual | deque_single | 25.98 [25.03, 31.78] | 34.03 [33.74, 38.36] |
| 103 | 1 | individual | deque_copy_single | 43.88 [43.88, 45.13] | 70.13 [69.92, 70.47] |
| 103 | 1 | individual | rust_single | 82.63 [82.24, 84.01] | 95.71 [94.02, 97.34] |
| 103 | 1 | prepared | deque_batch | 46.63 [46.53, 48.18] | 263.17 [262.87, 276.95] |
| 103 | 1 | prepared | deque_copy_batch | 195.42 [169.14, 238.90] | 391.12 [345.91, 409.54] |
| 103 | 1 | prepared | rust_batch | 185.36 [176.05, 187.22] | 298.38 [296.32, 299.43] |
| 103 | 1 | sliced | deque_batch | 128.43 [128.29, 129.23] | 269.14 [268.13, 271.32] |
| 103 | 1 | sliced | deque_copy_batch | 227.72 [226.16, 330.74] | 301.08 [300.54, 399.46] |
| 103 | 1 | sliced | rust_batch | 262.62 [260.07, 263.23] | 294.42 [294.11, 298.24] |
| 103 | 8 | prepared | deque_batch | 11.48 [11.47, 11.59] | 67.31 [67.20, 68.61] |
| 103 | 8 | prepared | deque_copy_batch | 54.71 [54.33, 56.61] | 105.99 [105.26, 106.48] |
| 103 | 8 | prepared | rust_batch | 52.68 [52.58, 52.73] | 79.71 [79.18, 79.84] |
| 103 | 8 | sliced | deque_batch | 25.21 [24.90, 25.30] | 70.96 [68.78, 73.28] |
| 103 | 8 | sliced | deque_copy_batch | 69.94 [69.26, 84.12] | 105.79 [105.40, 151.17] |
| 103 | 8 | sliced | rust_batch | 71.40 [68.81, 72.39] | 81.11 [80.40, 81.86] |
| 103 | 103 | prepared | deque_batch | 6.57 [6.53, 6.74] | 38.07 [37.84, 38.27] |
| 103 | 103 | prepared | deque_copy_batch | 43.75 [43.53, 44.16] | 76.07 [74.86, 76.16] |
| 103 | 103 | prepared | rust_batch | 34.14 [34.13, 34.91] | 45.71 [45.63, 45.90] |
| 103 | 103 | sliced | deque_batch | 11.15 [11.06, 13.01] | 39.13 [38.80, 46.35] |
| 103 | 103 | sliced | deque_copy_batch | 51.65 [50.34, 55.29] | 76.43 [75.77, 83.16] |
| 103 | 103 | sliced | rust_batch | 41.01 [40.50, 41.58] | 45.96 [45.54, 46.65] |
