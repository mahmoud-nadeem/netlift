# T65 error analysis numbers: T-Learner

**Model:** T-Learner (uplift score)

Criteo, conversion, validation split (2,795,918 rows). Scores: `validation_scores.parquet` (column `score`, SHA-256 `cd71ea42fde9dd193f694e889895415840384c54c153bcacc91dbe03e0f4d24a`). Preliminary until T70.

## Decile table (validation, recomputed)

Method: 1000 within-arm binomial resamples per decile, seed 42, 95% percentile intervals (ADR 0009). Abstention threshold: 10 control conversions. Deciles with an empty arm are not bootstrapped: the point estimate is Undefined and the interval N/A. The verdicts in `artifacts/champion/decile_table.json` are authoritative for the champion; the verdict column here is a recomputation.

Score diagnostics: 221,125 distinct score values in 2,795,918 rows. Empty deciles: 6, 7, 8, 9. Deciles with one arm only: none. Empty deciles come from tied scores: repeated quantile edges send every tied row to the higher decile (ADR 0009 rule), so the lower deciles can hold no rows.

| Decile | Rows | Treated | Control | Control conv. | Treated rate | Control rate | Uplift [95% CI] | Verdict |
|---|---|---|---|---|---|---|---|---|
| 1 | 279,592 | 241,039 | 38,553 | 702 | 0.02604 | 0.01821 | +0.00783 [+0.00638, +0.00938] | confident: contact |
| 2 | 280,671 | 237,868 | 42,803 | 43 | 0.00171 | 0.00100 | +0.00071 [+0.00039, +0.00107] | confident: contact |
| 3 | 308,978 | 262,330 | 46,648 | 18 | 0.00065 | 0.00039 | +0.00027 [+0.00005, +0.00047] | confident: contact |
| 4 | 451,864 | 382,881 | 68,983 | 12 | 0.00042 | 0.00017 | +0.00024 [+0.00012, +0.00035] | confident: contact |
| 5 | 1,377,745 | 1,169,708 | 208,037 | 4 | 0.00008 | 0.00002 | +0.00006 [+0.00003, +0.00008] | insufficient_control_data |
| 6 | 0 | 0 | 0 | 0 | Undefined | Undefined | Undefined (CI N/A) | undefined (empty arm) |
| 7 | 0 | 0 | 0 | 0 | Undefined | Undefined | Undefined (CI N/A) | undefined (empty arm) |
| 8 | 0 | 0 | 0 | 0 | Undefined | Undefined | Undefined (CI N/A) | undefined (empty arm) |
| 9 | 0 | 0 | 0 | 0 | Undefined | Undefined | Undefined (CI N/A) | undefined (empty arm) |
| 10 | 97,068 | 82,705 | 14,363 | 33 | 0.00288 | 0.00230 | +0.00058 [-0.00027, +0.00145] | insufficient_evidence |

Control conversions per decile: **702, 43, 18, 12, 4, 0, 0, 0, 0, 33**.
ADR 0009 check (applies to the champion's scores only): differs from ADR 0009's champion counts (expected for any other model).
Deciles below the threshold: 5.

## Calibration, predicted against measured (K5)

| Decile | Predicted uplift | Measured uplift [95% CI] | Predicted − measured [95% CI] | Predicted incr. conv. | Measured incr. conv. [95% CI] | Reading |
|---|---|---|---|---|---|---|
| 1 | +0.00855 | +0.00783 [+0.00638, +0.00938] | +0.00072 [-0.00084, +0.00217] | +2390.1 | +2188.8 [1783.9, 2623.9] | straddles zero |
| 2 | +0.00066 | +0.00071 [+0.00039, +0.00107] | -0.00005 [-0.00041, +0.00027] | +185.2 | +198.3 [109.7, 300.0] | straddles zero |
| 3 | +0.00044 | +0.00027 [+0.00005, +0.00047] | +0.00017 [-0.00004, +0.00038] | +134.6 | +82.2 [16.1, 146.7] | straddles zero |
| 4 | +0.00032 | +0.00024 [+0.00012, +0.00035] | +0.00008 [-0.00003, +0.00021] | +146.0 | +109.0 [52.6, 159.6] | straddles zero |
| 5 | +0.00031 | +0.00006 [+0.00003, +0.00008] | +0.00025 [+0.00022, +0.00027] | +421.6 | +80.7 [42.8, 112.8] | not assessable (insufficient control data) |
| 6 | N/A | Undefined (CI N/A) | N/A | N/A | N/A | not assessable (empty arm) |
| 7 | N/A | Undefined (CI N/A) | N/A | N/A | N/A | not assessable (empty arm) |
| 8 | N/A | Undefined (CI N/A) | N/A | N/A | N/A | not assessable (empty arm) |
| 9 | N/A | Undefined (CI N/A) | N/A | N/A | N/A | not assessable (empty arm) |
| 10 | +0.00009 | +0.00058 [-0.00027, +0.00145] | -0.00049 [-0.00136, +0.00036] | +9.0 | +56.3 [−26.3, 141.2] | straddles zero |

Predicted = mean score in the decile (ITT-scale). Incremental conversions = uplift × rows in the decile. The predicted value is fixed, so its interval comes from the measured draws only. A wide interval is never read as calibrated.

## K1: T-learner against response model (validation)

_Model-independent: the same frozen record for every run of this script._

Source: reports/k1-result.json. Matches the frozen expectation in config/t70.yaml. Not recomputed here.

- Setting: Criteo, conversion, k = 0.2, 1,000 paired within-arm resamples, seed 42, 95% percentile intervals, tie-aware uplift@k (ADR 0007).
- T-learner policy: 2685.5 incremental conversions (95% CI [2288.8, 3073.7]).
- Response-model policy: 2732.0 incremental conversions (95% CI [2337.8, 3136.4]).
- **Difference (uplift minus response): −46.5 incremental conversions (95% CI [−150.1, 71.2]).**
- The interval contains zero: the policies are not distinguishable on this split.

## K4: negative control (validation, from #119)

- Qini coefficient −0.0127, 95% CI [−0.0419, 0.0156]; the interval contains zero.

## Segment audit: targeting rates at k = 0.2 (structural only)

Criteo's features are anonymised, so bins are feature quartiles and say nothing about who the customers are. Targeting rate = share of the bin in the top 20% by score (ties at the cut share the places). Ratio = targeting rate / overall rate (1.00 = no skew). Measured uplift is the treated minus control rate in the bin, with a within-arm binomial interval.

Largest skews:

- f8 Q1/2: ratio 3.50
- f8 Q2/2: ratio 0.16
- f0 Q3/3: ratio 0.29
- f0 Q1/3: ratio 1.67
- f6 Q1/3: ratio 1.65

| Feature | Bin | Rows | Targeting rate | Ratio | Measured uplift [95% CI] |
|---|---|---|---|---|---|
| f0 | Q1/3 | 1,397,959 | 0.3344 | 1.67 | +0.00216 [+0.00187, +0.00245] |
| f0 | Q2/3 | 698,979 | 0.0732 | 0.37 | +0.00017 [+0.00002, +0.00035] |
| f0 | Q3/3 | 698,980 | 0.0579 | 0.29 | +0.00006 [-0.00007, +0.00018] |
| f1 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |
| f2 | Q1/2 | 2,096,939 | 0.2038 | 1.02 | +0.00141 [+0.00122, +0.00161] |
| f2 | Q2/2 | 698,979 | 0.1886 | 0.94 | +0.00037 [+0.00022, +0.00050] |
| f3 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |
| f4 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |
| f5 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |
| f6 | Q1/3 | 724,542 | 0.3296 | 1.65 | +0.00328 [+0.00279, +0.00379] |
| f6 | Q2/3 | 884,170 | 0.1060 | 0.53 | +0.00032 [+0.00014, +0.00049] |
| f6 | Q3/3 | 1,187,206 | 0.1909 | 0.95 | +0.00035 [+0.00019, +0.00052] |
| f7 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |
| f8 | Q1/2 | 707,275 | 0.6990 | 3.50 | +0.00398 [+0.00337, +0.00459] |
| f8 | Q2/2 | 2,088,643 | 0.0310 | 0.16 | +0.00011 [+0.00007, +0.00015] |
| f9 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |
| f10 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |
| f11 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |

