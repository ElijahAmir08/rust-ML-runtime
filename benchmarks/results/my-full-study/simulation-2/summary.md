# FIFO simulation measurements

Median [Q1, Q3] ns/request for the complete call; lower is faster.
Includes input loading, simulation, and complete Python output records.
Quartiles describe trials, not confidence intervals.

| Requests | Mode | Median [Q1, Q3] | CV (%) |
| ---: | --- | ---: | ---: |
| 100 | python_reference | 175.48 [169.78, 177.22] | 23.60 |
| 100 | rust_bulk_simulation | 92.14 [85.05, 98.99] | 16.52 |
| 100 | rust_queue_python_simulation | 322.06 [315.96, 378.05] | 22.13 |
| 1000 | python_reference | 179.88 [169.65, 200.72] | 13.49 |
| 1000 | rust_bulk_simulation | 81.15 [80.15, 93.13] | 34.50 |
| 1000 | rust_queue_python_simulation | 319.03 [315.10, 330.15] | 47.66 |
| 10000 | python_reference | 182.98 [180.93, 186.07] | 23.32 |
| 10000 | rust_bulk_simulation | 136.84 [134.93, 142.46] | 8.50 |
| 10000 | rust_queue_python_simulation | 335.69 [334.48, 353.54] | 3.11 |
| 100000 | python_reference | 187.92 [187.47, 195.68] | 5.28 |
| 100000 | rust_bulk_simulation | 138.19 [128.58, 146.40] | 17.69 |
| 100000 | rust_queue_python_simulation | 347.57 [342.64, 368.57] | 7.12 |
