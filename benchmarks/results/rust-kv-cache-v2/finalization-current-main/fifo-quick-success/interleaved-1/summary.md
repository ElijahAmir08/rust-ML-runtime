# Interleaved queue measurements

Median [Q1, Q3] ns per request; lower is faster. Quartiles describe trials, not confidence intervals.
Depth is the maintained queue depth. Burst is how many requests are removed, then added, per cycle.
Paired is the sum of timed enqueue and dequeue phases per remove/add pair; it is not full trace wall time.
Each burst has separate clocks. Timer overhead is included and can be substantial for burst size one.

| Depth | Burst | Mode | Enqueue | Dequeue | Paired |
| ---: | ---: | --- | ---: | ---: | ---: |
| 17 | 1 | deque_single | 145.00 [142.50, 152.50] | 225.00 [220.00, 230.00] | 375.00 [370.00, 377.50] |
| 17 | 1 | rust_single | 230.00 [215.00, 235.00] | 290.00 [282.50, 292.50] | 525.00 [500.00, 527.50] |
| 17 | 1 | deque_batch | 165.00 [155.00, 165.00] | 215.00 [215.00, 240.00] | 380.00 [370.00, 405.00] |
| 17 | 1 | rust_batch | 285.00 [272.50, 295.00] | 295.00 [280.00, 297.50] | 580.00 [552.50, 592.50] |
| 17 | 8 | deque_single | 39.38 [39.06, 40.00] | 54.38 [54.06, 55.31] | 95.00 [94.06, 95.00] |
| 17 | 8 | rust_single | 94.38 [93.12, 95.31] | 113.12 [112.50, 114.38] | 208.12 [206.56, 209.06] |
| 17 | 8 | deque_batch | 23.12 [23.12, 28.12] | 62.50 [59.69, 98.75] | 95.62 [87.81, 126.88] |
| 17 | 8 | rust_batch | 58.75 [58.75, 61.25] | 74.38 [73.75, 79.06] | 133.12 [132.50, 140.31] |
| 103 | 1 | deque_single | 165.00 [157.50, 167.50] | 230.00 [227.50, 230.00] | 390.00 [385.00, 395.00] |
| 103 | 1 | rust_single | 210.00 [207.50, 215.00] | 290.00 [290.00, 292.50] | 505.00 [500.00, 507.50] |
| 103 | 1 | deque_batch | 140.00 [137.50, 147.50] | 240.00 [232.50, 242.50] | 380.00 [372.50, 387.50] |
| 103 | 1 | rust_batch | 270.00 [260.00, 275.00] | 275.00 [270.00, 282.50] | 535.00 [530.00, 552.50] |
| 103 | 8 | deque_single | 45.00 [41.88, 46.88] | 63.75 [59.38, 64.06] | 109.38 [101.56, 110.94] |
| 103 | 8 | rust_single | 98.75 [96.25, 100.62] | 111.88 [111.25, 113.75] | 213.12 [209.38, 213.75] |
| 103 | 8 | deque_batch | 25.62 [24.38, 25.94] | 55.00 [54.69, 57.81] | 80.00 [79.06, 83.44] |
| 103 | 8 | rust_batch | 55.62 [55.31, 56.25] | 74.38 [73.44, 75.00] | 130.00 [128.75, 131.25] |
