# Local queue measurements

Times are median [Q1, Q3] ns/request; lower is faster.
Quartiles describe retained trials in this process, not confidence intervals.

## Queue size 17

| Mode | Batch | Input | Enqueue | Dequeue |
| --- | ---: | --- | ---: | ---: |
| deque_batch | 1 | prepared | 58.96 [58.12, 91.11] | 244.05 [242.54, 384.59] |
| deque_batch | 1 | sliced | 164.93 [163.37, 179.91] | 252.61 [244.28, 261.27] |
| deque_batch | 8 | prepared | 23.08 [22.91, 38.67] | 87.20 [86.69, 145.02] |
| deque_batch | 8 | sliced | 53.56 [50.53, 56.81] | 89.80 [88.17, 98.25] |
| deque_batch | 17 | prepared | 19.06 [18.62, 32.28] | 67.05 [66.68, 112.20] |
| deque_batch | 17 | sliced | 32.26 [32.12, 33.14] | 67.90 [66.34, 68.03] |
| deque_copy_batch | 1 | prepared | 164.25 [161.88, 164.71] | 274.21 [272.96, 282.58] |
| deque_copy_batch | 1 | sliced | 270.44 [267.06, 360.29] | 277.65 [276.40, 368.75] |
| deque_copy_batch | 8 | prepared | 74.05 [72.85, 74.47] | 123.11 [122.87, 124.76] |
| deque_copy_batch | 8 | sliced | 112.61 [107.76, 128.38] | 136.46 [132.55, 159.21] |
| deque_copy_batch | 17 | prepared | 59.28 [59.26, 61.19] | 100.21 [99.53, 100.37] |
| deque_copy_batch | 17 | sliced | 90.18 [84.65, 133.37] | 110.47 [107.33, 169.42] |
| deque_copy_single | 1 | individual | 259.29 [157.88, 268.00] | 88.94 [88.55, 172.67] |
| deque_single | 1 | individual | 34.07 [33.58, 34.13] | 52.45 [51.69, 52.45] |
| rust_batch | 1 | prepared | 216.36 [208.46, 218.47] | 269.85 [265.17, 279.60] |
| rust_batch | 1 | sliced | 348.18 [327.24, 521.78] | 289.50 [275.28, 437.39] |
| rust_batch | 8 | prepared | 82.89 [82.24, 83.16] | 90.15 [89.19, 90.45] |
| rust_batch | 8 | sliced | 115.76 [112.93, 119.84] | 91.07 [90.43, 97.03] |
| rust_batch | 17 | prepared | 63.65 [63.56, 65.17] | 61.94 [61.30, 62.31] |
| rust_batch | 17 | sliced | 82.18 [81.47, 113.86] | 62.59 [61.89, 74.96] |
| rust_single | 1 | individual | 122.09 [117.95, 127.31] | 113.69 [107.44, 117.71] |

## Queue size 103

| Mode | Batch | Input | Enqueue | Dequeue |
| --- | ---: | --- | ---: | ---: |
| deque_batch | 1 | prepared | 48.10 [47.53, 49.27] | 217.08 [216.57, 218.50] |
| deque_batch | 1 | sliced | 231.14 [187.38, 263.35] | 357.35 [290.01, 435.78] |
| deque_batch | 8 | prepared | 13.50 [12.88, 17.76] | 74.08 [69.66, 86.53] |
| deque_batch | 8 | sliced | 27.33 [27.06, 29.05] | 64.70 [64.07, 67.49] |
| deque_batch | 103 | prepared | 7.39 [7.25, 9.55] | 42.53 [42.26, 63.40] |
| deque_batch | 103 | sliced | 12.50 [12.05, 12.71] | 41.87 [41.43, 42.88] |
| deque_copy_batch | 1 | prepared | 176.77 [168.52, 194.62] | 270.50 [267.81, 298.32] |
| deque_copy_batch | 1 | sliced | 253.03 [249.82, 255.70] | 265.53 [262.99, 266.32] |
| deque_copy_batch | 8 | prepared | 64.56 [63.51, 66.40] | 108.29 [106.45, 112.05] |
| deque_copy_batch | 8 | sliced | 78.60 [76.83, 79.96] | 109.20 [108.16, 109.30] |
| deque_copy_batch | 103 | prepared | 53.60 [50.73, 53.78] | 80.51 [79.71, 81.75] |
| deque_copy_batch | 103 | sliced | 59.56 [57.37, 66.11] | 86.92 [84.01, 91.76] |
| deque_copy_single | 1 | individual | 55.38 [53.04, 57.13] | 80.54 [79.23, 89.93] |
| deque_single | 1 | individual | 24.50 [24.07, 24.80] | 38.31 [37.94, 38.57] |
| rust_batch | 1 | prepared | 237.07 [208.65, 348.10] | 390.20 [327.58, 528.42] |
| rust_batch | 1 | sliced | 289.81 [282.95, 290.29] | 264.20 [260.38, 279.49] |
| rust_batch | 8 | prepared | 55.09 [53.74, 65.80] | 74.41 [74.29, 94.10] |
| rust_batch | 8 | sliced | 85.10 [82.34, 114.28] | 90.66 [83.94, 116.50] |
| rust_batch | 103 | prepared | 47.12 [41.54, 109.87] | 52.05 [47.82, 86.89] |
| rust_batch | 103 | sliced | 46.01 [44.85, 47.75] | 48.46 [46.48, 49.86] |
| rust_single | 1 | individual | 97.62 [95.44, 103.37] | 105.78 [101.00, 107.35] |
