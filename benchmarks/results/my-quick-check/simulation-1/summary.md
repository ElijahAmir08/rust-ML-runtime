# FIFO simulation measurements

Median [Q1, Q3] ns/request for the complete call; lower is faster.
Includes input loading, simulation, and complete Python output records.
Quartiles describe trials, not confidence intervals.

| Requests | Mode | Median [Q1, Q3] | CV (%) |
| ---: | --- | ---: | ---: |
| 17 | python_reference | 273.22 [247.99, 336.22] | 30.46 |
| 17 | rust_bulk_simulation | 144.50 [141.18, 178.01] | 24.75 |
| 17 | rust_queue_python_simulation | 874.79 [624.37, 924.37] | 43.41 |
| 103 | python_reference | 181.98 [179.61, 304.64] | 54.55 |
| 103 | rust_bulk_simulation | 95.21 [93.38, 96.08] | 2.92 |
| 103 | rust_queue_python_simulation | 358.09 [343.12, 475.65] | 34.04 |
