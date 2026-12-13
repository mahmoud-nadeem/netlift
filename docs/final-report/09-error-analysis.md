# 9. Error analysis and segment audit

**Task:** T65 · **Owner:** Ali · **Partner:** Aliaa · **Status:** DRAFT

> Rule from the working agreement: every number here comes from a script or file in the
> repository. Nothing is typed by hand. Nothing in this section uses the locked test split.

## 9.1 Scope and data

- **Real data:** Criteo, target `conversion`, **validation split only**. T70 is
  complete, and `reports/t70/locked-test-result.json` is the only source of test
  numbers (ADR 0010, section 6). On the test split K1 was also inconclusive
  (T-learner minus response: −11 incremental conversions, 95% interval [−123, +106]),
  and the response model's Qini was higher than the champion's (response minus
  champion: +0.022, 95% interval [0.013, 0.031]), so validation and test agree.
  `scripts/t65_error_analysis.py` reads validation rows only and does not open the
  locked split.
- **Known-truth data:** the synthetic campaign (`netlift.data.synthetic_campaign`). It is
  used to test the audit method, because only there the true uplift of each customer is
  known. Nothing from it is a result about customers.
- **Models audited:** the T-learner (K1's uplift model) and the tuned response model
  (K1's baseline). Each has its own folder under `reports/t65/`.
- **Metrics:** Qini, AUUC and uplift@k from scikit-uplift (ADR 0001, ADR 0007). Intervals
  are percentile bootstrap, resampled within arms. No accuracy, F1 or ROC-AUC.

## 9.2 Behavioural and invariance tests

The tests are in `tests/test_t65_invariance.py`. Thresholds were fixed in the file
before the first run. A failed check is reported here as a finding, not tuned away.

| Check | Test | Threshold | Result |
|---|---|---|---|
| Scores and allocation do not depend on the outcome column (FR-04) | `test_shuffling_the_outcome_...` | exact equality | PASS |
| Scoring refuses outcome, treatment and exposure columns | `test_scoring_refuses_...` | `ContractError` | PASS |
| A pure-noise column barely moves the ranking | `test_permuting_a_pure_noise_column_...` | Spearman ≥ 0.80, and above a real driver | PASS |
| Top-decile stability under reseeding | `test_top_decile_overlaps_...` | overlap ≥ 0.30 (random: 0.10) | PASS |
| Repeated run, same seed | `test_same_seed_gives_identical_scores` | exact equality | PASS |
| Permuted treatment gives zero uplift | `test_permuted_treatment_...` | 95% interval contains 0 | PASS |
| Uplift ranking is not the response ranking | `test_uplift_ranking_is_not_...` | Spearman < 0.95; visits tie to response, not uplift | PASS |
| Persuadables score above sleeping dogs (known truth) | `test_persuadables_score_...` | mean score ordering | PASS |
| Bad input fails loudly (NFR-07) | `test_scoring_fails_loudly_...` | `ContractError`, `KeyError` | PASS |

**A correction to the specification (section 30, item 4).** The specification says
cumulative incremental conversions must never decrease as the targeted fraction grows.
That holds only when no customer has a negative effect. With sleeping dogs the Qini curve
must be able to fall, which is the reason the suppression rule exists. The test suite
checks both cases (`test_qini_curve_never_falls_...`, `test_qini_curve_falls_when_...`).
A curve that falls in the tail is therefore not a bug by itself; a curve that falls
where no negative effect exists is.

## 9.3 Decile audit (Criteo, validation)

Source: `reports/t65/t-learner/` and `reports/t65/response-model/`.

**T-Learner (Uplift Policy):**
The T-learner produces heavily tied scores, which results in 4 empty deciles (6, 7, 8, 9). 
In Decile 1 (the most persuadable), the T-Learner identifies a treated rate of 2.60% vs a control rate of 1.82%, yielding an uplift of +0.78 pp. Decile 5 falls below the threshold of 10 control conversions and abstains.

**Response Model:**
The Response Model has no empty deciles, as it predicts a continuous probability. 
In Decile 1, it identifies a treated rate of 2.70% vs a control rate of 1.91%, yielding an uplift of +0.79 pp. 
However, 7 out of 10 deciles fall below the 10 control-conversion threshold and abstain, because the response model ranks the bottom 80% of customers so low that almost no one converts in the control group.

**Reading the results:**
The concentration of control evidence in Decile 1 is consistent with the specification's warning (Section 17) that events are not spread evenly. The abstention rule is working as designed: a decile with very few control conversions gets no verdict, even when its point estimate looks large.

## 9.4 Calibration (K5)

Predicted against measured incremental conversions per decile, in the validation replay.
Source: `reports/t65/t-learner/calibration.json`.

Decile 1's difference straddles zero. Decile 5's interval lies above zero, but it has too few control conversions to assess calibration, so the table marks it not assessable.

| Decile | Predicted uplift | Measured uplift [95% CI] | Predicted − measured [95% CI] | Reading |
|---|---|---|---|---|
| 1 | +0.00855 | +0.00783 [+0.00638, +0.00938] | +0.00072 [-0.00084, +0.00217] | Straddles zero |
| 2 | +0.00066 | +0.00071 [+0.00039, +0.00107] | -0.00005 [-0.00041, +0.00027] | Straddles zero |
| 3 | +0.00044 | +0.00027 [+0.00005, +0.00047] | +0.00017 [-0.00004, +0.00038] | Straddles zero |
| 4 | +0.00032 | +0.00024 [+0.00012, +0.00035] | +0.00008 [-0.00003, +0.00021] | Straddles zero |
| 5 | +0.00031 | +0.00006 [+0.00003, +0.00008] | +0.00025 [+0.00022, +0.00027] | Not assessable |
| 6-9 | N/A | Undefined | N/A | Empty arm (tied scores) |
| 10 | +0.00009 | +0.00058 [-0.00027, +0.00145] | -0.00049 [-0.00136, +0.00036] | Straddles zero |

Reading rule, fixed in `config/kpis.yaml`: differences should straddle zero without a
systematic direction. Wide intervals are not evidence of calibration.

## 9.5 Segment audit

- **Criteo.** Features are anonymised, so segments are feature quartiles and can only be
  described structurally. Source: `reports/t65/`. Both the T-Learner and the Response Model heavily rely on features `f8` and `f6`.
  - For `f8` (top quartile): targeting rate is 69.9% for T-learner (ratio 3.50) and 70.3% for Response (ratio 3.52).
  - For `f6` (top third): targeting rate is 32.9% for T-learner (ratio 1.65) and 36.2% for Response (ratio 1.81).
  - No claim is made about who the customers are, only that the models prioritize these structural bins.

`segment_label` is an inference for presentation, never ground truth (interface 3).

## 9.6 Where the model fails

1. **Tied Scores in the T-Learner:** The T-learner produces 221,125 distinct score values across 2.8M rows. This causes empty deciles (6, 7, 8, 9) and makes it impossible to differentiate customers in the middle of the distribution. 
2. **Inconclusive K1 (Validation):** The primary hypothesis that Uplift beats the Response Model is not supported on validation. K1 is -46.5 incremental conversions, 95% interval [-150.1, 71.2]. The interval contains zero. The Response Model has a higher overall Qini on validation, a finding we report honestly.
3. **Thin Control Data:** The response model gives such low probabilities to the bottom 80% of customers that 7 out of 10 deciles have fewer than 10 control conversions, forcing abstention.

K4 (validation): Qini coefficient −0.0127, 95% interval [−0.0419, 0.0156]. The interval
contains zero, as it should for a permuted treatment. (Negative control passed).

## 9.7 Limitations

- Bootstrap intervals treat rows as independent. Criteo has no user id
  (`docs/unit-of-observation.md`), so clustered rows would make every interval too narrow.
- Decile intervals are conditional on the decile's row counts (ADR 0009), not a bootstrap
  of the whole validation split.
- The synthetic campaign has chosen effect sizes. It tests methods, not conclusions.
- Behavioural thresholds are team choices. They were fixed before the first run and are
  listed in section 9.2.
- The error-analysis numbers are validation numbers. T70 is complete, and on the test
  split K1 was also inconclusive (−11 [−123, +106], `reports/t70/locked-test-result.json`).
  The test rows were not used in this analysis.

## 9.8 Reproducing this section

```powershell
.venv\Scripts\python -m pytest tests\test_t65_invariance.py -q
.venv\Scripts\python scripts\t65_error_analysis.py --scores data\processed\t57-k1-input\t_learner\validation_scores.parquet --score-column score --model-name "T-Learner"
.venv\Scripts\python scripts\t65_error_analysis.py --scores data\external\criteo-conversion-log_loss\validation_scores.parquet --score-column score --score-kind response --model-name "Response Model"
