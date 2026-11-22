# Interleaved queue measurements

Median [Q1, Q3] ns/request; lower is faster.
Queue size means maintained depth. Batch size means the remove/add burst size.
Paired is the sum of timed enqueue and dequeue phases per remove/add pair; it is not full trace wall time.
Each burst has separate clocks. Timer overhead is included and can be substantial for burst size one.
Quartiles describe trial variability, not confidence intervals.

| Depth | Mode | Burst | Enqueue | Dequeue | Paired |
| ---: | --- | ---: | ---: | ---: | ---: |
| 17 | deque_batch | 1 | 135.00 [127.50, 147.50] | 210.00 [207.50, 292.50] | 345.00 [335.00, 440.00] |
| 17 | deque_batch | 8 | 22.50 [20.31, 25.62] | 55.62 [55.00, 58.12] | 76.88 [75.31, 83.12] |
| 17 | deque_single | 1 | 135.00 [130.00, 180.00] | 240.00 [222.50, 305.00] | 365.00 [352.50, 480.00] |
| 17 | deque_single | 8 | 35.62 [35.31, 35.62] | 53.75 [53.44, 54.69] | 89.38 [88.75, 90.31] |
| 17 | rust_batch | 1 | 350.00 [310.00, 352.50] | 310.00 [285.00, 317.50] | 660.00 [595.00, 670.00] |
| 17 | rust_batch | 8 | 60.00 [56.56, 67.81] | 68.12 [66.25, 72.50] | 128.12 [122.81, 140.31] |
| 17 | rust_single | 1 | 240.00 [237.50, 362.50] | 275.00 [267.50, 445.00] | 515.00 [505.00, 807.50] |
| 17 | rust_single | 8 | 104.38 [100.62, 135.00] | 108.12 [105.94, 142.19] | 212.50 [206.56, 277.19] |
| 103 | deque_batch | 1 | 115.00 [110.00, 115.00] | 210.00 [210.00, 212.50] | 325.00 [320.00, 327.50] |
| 103 | deque_batch | 8 | 21.25 [20.00, 21.88] | 54.38 [54.06, 55.31] | 76.25 [74.69, 76.88] |
| 103 | deque_single | 1 | 140.00 [137.50, 152.50] | 220.00 [215.00, 220.00] | 360.00 [357.50, 367.50] |
| 103 | deque_single | 8 | 38.12 [37.81, 74.06] | 58.12 [56.88, 103.75] | 96.25 [94.69, 177.81] |
| 103 | rust_batch | 1 | 255.00 [250.00, 302.50] | 280.00 [260.00, 305.00] | 535.00 [510.00, 607.50] |
| 103 | rust_batch | 8 | 99.38 [76.25, 110.62] | 105.62 [87.81, 117.81] | 205.00 [164.06, 228.44] |
| 103 | rust_single | 1 | 180.00 [165.00, 192.50] | 250.00 [250.00, 262.50] | 455.00 [427.50, 455.00] |
| 103 | rust_single | 8 | 100.62 [99.06, 180.94] | 109.38 [107.50, 194.38] | 210.00 [206.56, 375.31] |
