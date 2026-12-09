# FIFO simulation measurements

Median [Q1, Q3] ns per request; lower is faster. Quartiles describe trials, not confidence intervals.
Times are for the complete call: input loading, simulation, and complete Python output records.

| Requests | Batch | Mode | Simulate | python_reference time / mode time |
| ---: | ---: | --- | ---: | ---: |
| 17 | 1 | python_reference | 233.21 [230.55, 252.28] | 1.00x |
| 17 | 1 | rust_queue_python_simulation | 457.35 [451.47, 522.43] | 0.51x |
| 17 | 17 | rust_bulk_simulation | 156.76 [153.68, 160.88] | 1.49x |
| 103 | 1 | python_reference | 223.06 [221.91, 310.25] | 1.00x |
| 103 | 1 | rust_queue_python_simulation | 385.24 [375.24, 393.01] | 0.58x |
| 103 | 103 | rust_bulk_simulation | 98.25 [96.80, 99.48] | 2.27x |
