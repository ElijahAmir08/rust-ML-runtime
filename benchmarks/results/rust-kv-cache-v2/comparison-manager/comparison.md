# Saved V1 versus V2 CPU comparison

Saved CPU component/manager measurements only; no GPU inference improvement is established.

Each central time is the median of the labeled process-run medians. Individual measured trials are not pooled. Ratios use these central times.

Process-median min/max ranges and per-run Q1/Q3 trial ranges are descriptive variation, not confidence intervals or significance tests. Cross-version runs are not paired; their ratio envelope includes every pair of process medians.

Units: **ns per complete request workflow**.


## Central times and ratios

Ratios below 1 indicate more measured time for the denominator implementation.

| Operation | Size | Python V1 | Rust V1 | Python V2 | Rust V2 | Python V1 / Rust V1 | Python V2 / Rust V2 | Rust V1 / Rust V2 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| cold_request | 1 | 27073.00 | 25912.33 | 28727.33 | 24745.50 | 1.045 | 1.161 | 1.047 |
| cold_request | 4 | 32838.67 | 30795.33 | 31949.50 | 29440.33 | 1.066 | 1.085 | 1.046 |
| cold_request | 8 | 38943.00 | 35224.00 | 38182.00 | 33345.00 | 1.106 | 1.145 | 1.056 |
| cold_request | 32 | 71462.50 | 61506.17 | 69924.67 | 59870.33 | 1.162 | 1.168 | 1.027 |
| cold_request | 128 | 193739.83 | 163008.33 | 192420.83 | 160576.50 | 1.189 | 1.198 | 1.015 |
| warm_shared_prefix | 1 | 25928.17 | 25508.83 | 26493.00 | 24239.00 | 1.016 | 1.093 | 1.052 |
| warm_shared_prefix | 4 | 30777.67 | 29814.83 | 32591.33 | 26062.00 | 1.032 | 1.251 | 1.144 |
| warm_shared_prefix | 8 | 36724.67 | 34585.17 | 36833.50 | 29208.83 | 1.062 | 1.261 | 1.184 |
| warm_shared_prefix | 32 | 66409.00 | 56174.83 | 69358.17 | 45556.00 | 1.182 | 1.522 | 1.233 |
| warm_shared_prefix | 128 | 190919.00 | 144305.83 | 184558.67 | 103686.67 | 1.323 | 1.780 | 1.392 |

## Regressions visible in the central medians

No common case has a Rust V2 central median above Rust V1 or its matched Python V2 control. This is not a statistical significance claim.

## Separate process runs: median [Q1, Q3]

Quartiles stay with their original measured trials. They are not combined into a new quartile interval.

| Operation | Size | Run | Python | Rust |
| --- | ---: | --- | ---: | ---: |
| cold_request | 1 | v1-1 | 26852.00 [26735.67, 27078.67] | 25807.67 [25463.67, 26101.67] |
| cold_request | 4 | v1-1 | 33671.67 [33506.00, 34303.67] | 31666.67 [30662.33, 32415.00] |
| cold_request | 8 | v1-1 | 38524.00 [38213.00, 40505.00] | 35511.33 [34888.33, 36627.67] |
| cold_request | 32 | v1-1 | 72905.33 [69787.67, 77291.67] | 63028.33 [60547.33, 63916.00] |
| cold_request | 128 | v1-1 | 198634.00 [196825.67, 213505.67] | 163433.00 [159803.67, 175131.33] |
| warm_shared_prefix | 1 | v1-1 | 25549.33 [25385.00, 26135.33] | 25504.00 [25125.67, 25660.67] |
| warm_shared_prefix | 4 | v1-1 | 30570.00 [30531.67, 30601.33] | 29665.67 [29620.67, 29949.00] |
| warm_shared_prefix | 8 | v1-1 | 37135.00 [36782.33, 37986.33] | 34846.67 [34592.67, 35049.00] |
| warm_shared_prefix | 32 | v1-1 | 65911.00 [65309.67, 67485.33] | 55443.67 [55304.67, 56587.00] |
| warm_shared_prefix | 128 | v1-1 | 190772.33 [185890.00, 192414.33] | 145675.00 [143714.33, 148013.67] |
| cold_request | 1 | v1-2 | 27294.00 [26768.00, 28394.67] | 26017.00 [25073.33, 27031.00] |
| cold_request | 4 | v1-2 | 32005.67 [31876.00, 32508.67] | 29924.00 [29399.33, 29959.67] |
| cold_request | 8 | v1-2 | 39362.00 [37436.00, 40075.33] | 34936.67 [34412.67, 36816.00] |
| cold_request | 32 | v1-2 | 70019.67 [67790.67, 72330.67] | 59984.00 [59025.00, 61693.00] |
| cold_request | 128 | v1-2 | 188845.67 [186955.00, 192266.00] | 162583.67 [159980.33, 166288.67] |
| warm_shared_prefix | 1 | v1-2 | 26307.00 [26277.00, 27074.00] | 25513.67 [25428.67, 25858.33] |
| warm_shared_prefix | 4 | v1-2 | 30985.33 [30614.33, 31407.67] | 29964.00 [29918.67, 30258.33] |
| warm_shared_prefix | 8 | v1-2 | 36314.33 [35807.67, 36774.00] | 34323.67 [33895.00, 34785.67] |
| warm_shared_prefix | 32 | v1-2 | 66907.00 [66097.67, 68392.33] | 56906.00 [55760.67, 58071.67] |
| warm_shared_prefix | 128 | v1-2 | 191065.67 [187254.00, 192335.00] | 142936.67 [141286.00, 144077.67] |
| cold_request | 1 | v2-1 | 30125.00 [29182.67, 32473.33] | 25025.00 [23927.33, 25593.67] |
| cold_request | 4 | v2-1 | 31931.33 [31842.67, 32503.67] | 29713.67 [28591.33, 30475.33] |
| cold_request | 8 | v2-1 | 37762.33 [37390.33, 38287.67] | 33631.00 [33335.33, 33762.67] |
| cold_request | 32 | v2-1 | 68427.00 [67621.67, 69638.33] | 57528.33 [56644.00, 59601.33] |
| cold_request | 128 | v2-1 | 196683.00 [191074.67, 204483.00] | 167821.00 [165504.00, 170854.67] |
| warm_shared_prefix | 1 | v2-1 | 26762.00 [26497.33, 27286.33] | 25244.67 [24510.00, 25998.33] |
| warm_shared_prefix | 4 | v2-1 | 33280.33 [31076.00, 33445.67] | 26324.33 [26241.33, 26758.67] |
| warm_shared_prefix | 8 | v2-1 | 37148.67 [36965.33, 38643.67] | 29423.33 [28940.33, 31297.00] |
| warm_shared_prefix | 32 | v2-1 | 69287.00 [66111.67, 70597.33] | 45507.00 [45016.67, 47004.67] |
| warm_shared_prefix | 128 | v2-1 | 181684.33 [180992.33, 183219.00] | 104911.33 [102013.33, 107129.33] |
| cold_request | 1 | v2-2 | 27329.67 [27053.67, 30212.67] | 24466.00 [23883.67, 25997.67] |
| cold_request | 4 | v2-2 | 31967.67 [31888.33, 33722.67] | 29167.00 [28298.33, 30171.33] |
| cold_request | 8 | v2-2 | 38601.67 [37522.67, 39153.00] | 33059.00 [32889.00, 33621.33] |
| cold_request | 32 | v2-2 | 71422.33 [71333.00, 74495.33] | 62212.33 [59534.00, 65422.33] |
| cold_request | 128 | v2-2 | 188158.67 [186608.67, 193372.33] | 153332.00 [151174.33, 154820.67] |
| warm_shared_prefix | 1 | v2-2 | 26224.00 [26062.67, 26308.00] | 23233.33 [22829.00, 23265.67] |
| warm_shared_prefix | 4 | v2-2 | 31902.33 [31237.33, 33520.33] | 25799.67 [25763.33, 26511.33] |
| warm_shared_prefix | 8 | v2-2 | 36518.33 [36381.33, 36863.33] | 28994.33 [28779.67, 29172.67] |
| warm_shared_prefix | 32 | v2-2 | 69429.33 [67025.33, 71387.00] | 45605.00 [44212.33, 46794.33] |
| warm_shared_prefix | 128 | v2-2 | 187433.00 [182648.00, 191247.33] | 102462.00 [102091.00, 105987.00] |

## Missing cases

Every supplied run contains the same cases.

## Input runs

- v1-1: `C:\Users\mitch\Documents\ChatGPT\Rust-ML-Project\rust-kv-cache-v2-2026-12-08\benchmarks\results\rust-kv-cache-v2\final-v1-manager-1`
- v1-2: `C:\Users\mitch\Documents\ChatGPT\Rust-ML-Project\rust-kv-cache-v2-2026-12-08\benchmarks\results\rust-kv-cache-v2\final-v1-manager-2`
- v2-1: `C:\Users\mitch\Documents\ChatGPT\Rust-ML-Project\rust-kv-cache-v2-2026-12-08\benchmarks\results\rust-kv-cache-v2\final-v2-manager-1`
- v2-2: `C:\Users\mitch\Documents\ChatGPT\Rust-ML-Project\rust-kv-cache-v2-2026-12-08\benchmarks\results\rust-kv-cache-v2\final-v2-manager-2`

`comparison.csv` includes process-median ranges and ratio ranges. `summary.json` retains the input manifests, file hashes, all labeled trial quartiles, and missing-case details.
