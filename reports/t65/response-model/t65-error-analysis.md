# T65 error analysis numbers: Response Model

**Model:** Response Model (response score)

Criteo, conversion, validation split (2,795,918 rows). Scores: `validation_scores.parquet` (column `score`, SHA-256 `33840922f2b260115257f7d57244834172650337886b0ddc4c4f6deab56a2863`). Preliminary until T70.

## Decile table (validation, recomputed)

Method: 1000 within-arm binomial resamples per decile, seed 42, 95% percentile intervals (ADR 0009). Abstention threshold: 10 control conversions. Deciles with an empty arm are not bootstrapped: the point estimate is Undefined and the interval N/A. The verdicts in `artifacts/champion/decile_table.json` are authoritative for the champion; the verdict column here is a recomputation.

Score diagnostics: 364,258 distinct score values in 2,795,918 rows. Empty deciles: none. Deciles with one arm only: none.

| Decile | Rows | Treated | Control | Control conv. | Treated rate | Control rate | Uplift [95% CI] | Verdict |
|---|---|---|---|---|---|---|---|---|
| 1 | 279,631 | 240,955 | 38,676 | 738 | 0.02707 | 0.01908 | +0.00799 [+0.00649, +0.00951] | confident: contact |
| 2 | 279,553 | 237,951 | 41,602 | 41 | 0.00195 | 0.00099 | +0.00097 [+0.00059, +0.00130] | confident: contact |
| 3 | 279,607 | 237,236 | 42,371 | 18 | 0.00067 | 0.00042 | +0.00025 [+0.00002, +0.00045] | confident: contact |
| 4 | 279,959 | 237,133 | 42,826 | 9 | 0.00026 | 0.00021 | +0.00005 [-0.00013, +0.00019] | insufficient_control_data |
| 5 | 279,757 | 237,136 | 42,621 | 2 | 0.00019 | 0.00005 | +0.00015 [+0.00006, +0.00023] | insufficient_control_data |
| 6 | 283,455 | 240,587 | 42,868 | 2 | 0.00016 | 0.00005 | +0.00011 [+0.00003, +0.00019] | insufficient_control_data |
| 7 | 491,329 | 417,288 | 74,041 | 1 | 0.00004 | 0.00001 | +0.00003 [-0.00001, +0.00006] | insufficient_control_data |
| 8 | 75,567 | 64,124 | 11,443 | 0 | 0.00005 | 0.00000 | +0.00005 [+0.00000, +0.00011] | insufficient_control_data |
| 9 | 289,304 | 245,642 | 43,662 | 0 | 0.00005 | 0.00000 | +0.00005 [+0.00003, +0.00009] | insufficient_control_data |
| 10 | 257,756 | 218,479 | 39,277 | 1 | 0.00008 | 0.00003 | +0.00005 [-0.00002, +0.00011] | insufficient_control_data |

Control conversions per decile: **738, 41, 18, 9, 2, 2, 1, 0, 0, 1**.
ADR 0009 check (applies to the champion's scores only): differs from ADR 0009's champion counts (expected for any other model).
Deciles below the threshold: 4, 5, 6, 7, 8, 9, 10.

## Calibration (K5)

Skipped: this is a response model. Its score is P(Y=1 | X, T=1), not an uplift, so it predicts no incremental effect to compare with the measured one (Specification, replay step 7). The decile table above is still valid: it shows the measured uplift of the customers a response ranking puts in each decile.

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

- f8 Q1/2: ratio 3.52
- f8 Q2/2: ratio 0.15
- f6 Q1/3: ratio 1.81
- f0 Q3/3: ratio 0.27
- f0 Q1/3: ratio 1.65

| Feature | Bin | Rows | Targeting rate | Ratio | Measured uplift [95% CI] |
|---|---|---|---|---|---|
| f0 | Q1/3 | 1,397,959 | 0.3292 | 1.65 | +0.00216 [+0.00187, +0.00245] |
| f0 | Q2/3 | 698,979 | 0.0881 | 0.44 | +0.00017 [+0.00002, +0.00035] |
| f0 | Q3/3 | 698,980 | 0.0535 | 0.27 | +0.00006 [-0.00007, +0.00018] |
| f1 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |
| f2 | Q1/2 | 2,096,939 | 0.2166 | 1.08 | +0.00141 [+0.00122, +0.00161] |
| f2 | Q2/2 | 698,979 | 0.1501 | 0.75 | +0.00037 [+0.00022, +0.00050] |
| f3 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |
| f4 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |
| f5 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |
| f6 | Q1/3 | 724,542 | 0.3624 | 1.81 | +0.00328 [+0.00279, +0.00379] |
| f6 | Q2/3 | 884,170 | 0.1183 | 0.59 | +0.00032 [+0.00014, +0.00049] |
| f6 | Q3/3 | 1,187,206 | 0.1617 | 0.81 | +0.00035 [+0.00019, +0.00052] |
| f7 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |
| f8 | Q1/2 | 707,275 | 0.7038 | 3.52 | +0.00398 [+0.00337, +0.00459] |
| f8 | Q2/2 | 2,088,643 | 0.0294 | 0.15 | +0.00011 [+0.00007, +0.00015] |
| f9 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |
| f10 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |
| f11 | Q1/1 | 2,795,918 | 0.2000 | 1.00 | +0.00115 [+0.00100, +0.00131] |

