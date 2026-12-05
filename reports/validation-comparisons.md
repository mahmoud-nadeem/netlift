# X-learner against the response model, and the profit example (validation)

Produced by `scripts/validation_comparisons.py` from the champion–challenger table's saved resamples. Validation split, preliminary. 95% percentile intervals, 1,000 within-arm resamples, seed 42; every difference is paired.

## X-learner minus response model

| Metric | X-learner | Response model | Difference |
|---|---|---|---|
| qini | 0.193254 [0.162823, 0.223754] | 0.182912 [0.154422, 0.214914] | 0.010342 [-0.004032, 0.025619] |
| auuc | 0.006249 [0.005323, 0.007133] | 0.005924 [0.005083, 0.006815] | 0.000325 [-0.000141, 0.000838] |
| uplift_at_10 | 0.008374 [0.006939, 0.009751] | 0.007986 [0.006496, 0.009450] | 0.000388 [-0.000069, 0.000903] |
| uplift_at_20 | 0.004991 [0.004285, 0.005679] | 0.004886 [0.004181, 0.005609] | 0.000106 [-0.000125, 0.000351] |
| uplift_at_30 | 0.003538 [0.003091, 0.003998] | 0.003482 [0.003035, 0.003957] | 0.000056 [-0.000092, 0.000206] |

At k = 0.2 (559,183 contacts), incremental conversions: X-learner 2,791.1 [2,395.8, 3,175.5], response model 2,732.0 [2,337.8, 3,136.4], difference 59.1 [-70.0, 196.4].

Spearman's rank correlation between the two models' scores: 0.7092 (2,795,918 rows).

## Profit example

m = 61.22 x 0.4 = 24.488 per incremental conversion; c = impressions x 11.66 / 1000 per contact. Assumptions, not measurements.

### 10 impressions: c = 0.1166, c/m = 0.004762

| Policy | Contacts | Incremental conversions | Incremental profit |
|---|---|---|---|
| champion_profit_max | 43,663 | 1,076.7 [752.7, 1,415.6] | 21,275 [13,352, 29,575] |
| response_top_k | 559,183 | 2,732.0 [2,337.8, 3,136.4] | 1,701 [-7,954, 11,603] |
| champion_top_k | 559,183 | 2,445.0 [2,039.2, 2,848.9] | -5,329 [-15,264, 4,562] |

- champion_profit_max_minus_response_top_k: 19,575 [12,543, 26,340]
- champion_profit_max_minus_champion_top_k: 26,604 [20,299, 33,154]
- champion_top_k_minus_response_top_k: -7,029 [-9,578, -3,843]

### 5 impressions: c = 0.0583, c/m = 0.002381

| Policy | Contacts | Incremental conversions | Incremental profit |
|---|---|---|---|
| champion_profit_max | 92,694 | 1,367.2 [968.6, 1,730.5] | 28,076 [18,325, 36,958] |
| response_top_k | 559,183 | 2,732.0 [2,337.8, 3,136.4] | 34,301 [24,647, 44,203] |
| champion_top_k | 559,183 | 2,445.0 [2,039.2, 2,848.9] | 27,272 [17,337, 37,162] |

- champion_profit_max_minus_response_top_k: -6,225 [-11,030, -1,076]
- champion_profit_max_minus_champion_top_k: 804 [-3,641, 5,570]
- champion_top_k_minus_response_top_k: -7,029 [-9,578, -3,843]

### 20 impressions: c = 0.2332, c/m = 0.009523

| Policy | Contacts | Incremental conversions | Incremental profit |
|---|---|---|---|
| champion_profit_max | 27,811 | 786.3 [484.7, 1,099.3] | 12,769 [5,411, 20,457] |
| response_top_k | 559,183 | 2,732.0 [2,337.8, 3,136.4] | -63,500 [-73,154, -53,598] |
| champion_top_k | 559,183 | 2,445.0 [2,039.2, 2,848.9] | -70,529 [-80,465, -60,639] |

- champion_profit_max_minus_response_top_k: 76,269 [68,906, 83,801]
- champion_profit_max_minus_champion_top_k: 83,299 [76,077, 90,423]
- champion_top_k_minus_response_top_k: -7,029 [-9,578, -3,843]
