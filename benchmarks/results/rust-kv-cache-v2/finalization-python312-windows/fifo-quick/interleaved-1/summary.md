# Interleaved queue measurements

Median [Q1, Q3] ns/request; lower is faster.
Queue size means maintained depth. Batch size means the remove/add burst size.
Paired is the sum of timed enqueue and dequeue phases per remove/add pair; it is not full trace wall time.
Each burst has separate clocks. Timer overhead is included and can be substantial for burst size one.
Quartiles describe trial variability, not confidence intervals.

| Depth | Mode | Burst | Enqueue | Dequeue | Paired |
| ---: | --- | ---: | ---: | ---: | ---: |
| 17 | deque_batch | 1 | 150.00 [145.00, 167.50] | 230.00 [220.00, 237.50] | 385.00 [372.50, 400.00] |
| 17 | deque_batch | 8 | 27.50 [25.00, 34.38] | 55.00 [53.44, 59.06] | 82.50 [78.44, 93.44] |
| 17 | deque_single | 1 | 145.00 [135.00, 192.50] | 240.00 [225.00, 242.50] | 365.00 [360.00, 425.00] |
| 17 | deque_single | 8 | 38.12 [38.12, 39.06] | 53.12 [53.12, 53.75] | 92.50 [91.88, 92.81] |
| 17 | rust_batch | 1 | 295.00 [277.50, 345.00] | 320.00 [297.50, 360.00] | 615.00 [575.00, 705.00] |
| 17 | rust_batch | 8 | 78.75 [66.56, 84.38] | 78.12 [74.06, 83.44] | 156.88 [140.62, 167.81] |
| 17 | rust_single | 1 | 225.00 [220.00, 235.00] | 270.00 [270.00, 280.00] | 505.00 [500.00, 510.00] |
| 17 | rust_single | 8 | 100.00 [97.50, 105.00] | 113.12 [111.56, 114.38] | 210.00 [209.06, 217.81] |
| 103 | deque_batch | 1 | 150.00 [147.50, 157.50] | 215.00 [212.50, 222.50] | 375.00 [367.50, 377.50] |
| 103 | deque_batch | 8 | 24.38 [24.06, 24.69] | 60.00 [56.88, 60.00] | 84.38 [80.94, 84.69] |
| 103 | deque_single | 1 | 165.00 [162.50, 167.50] | 220.00 [215.00, 222.50] | 385.00 [382.50, 385.00] |
| 103 | deque_single | 8 | 63.12 [52.50, 63.44] | 65.00 [59.69, 65.62] | 128.12 [112.19, 129.06] |
| 103 | rust_batch | 1 | 255.00 [252.50, 257.50] | 255.00 [252.50, 265.00] | 510.00 [505.00, 522.50] |
| 103 | rust_batch | 8 | 57.50 [56.56, 57.81] | 73.75 [71.88, 75.00] | 131.25 [128.44, 132.81] |
| 103 | rust_single | 1 | 210.00 [205.00, 220.00] | 280.00 [270.00, 280.00] | 490.00 [475.00, 500.00] |
| 103 | rust_single | 8 | 98.75 [98.12, 99.69] | 113.12 [111.88, 118.12] | 213.75 [210.94, 217.81] |
