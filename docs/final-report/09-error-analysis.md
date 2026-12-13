# 9. Error analysis and segment audit

**Task:** T65 · **Owner:** Ali · **Partner:** Aliaa · **Status:** DRAFT

> Rule from the working agreement: every number here comes from a script or file in the
> repository. Cells marked `TODO(pytest)` are filled from the test run, and cells marked
> `TODO(script)` from `reports/t65/<model>/`. Nothing is typed by hand. Nothing in this
> section uses the locked test split.

## 9.1 Scope and data

- **Real data:** Criteo, target `conversion`, **validation split only**. Numbers are
  preliminary until T70 (ADR 0008, item 9). The locked split is not read here, and
  `scripts/t65_error_analysis.py` fails if it was opened.
- **Known-truth data:** the synthetic campaign (`netlift.data.synthetic_campaign`). It is
  used to test the audit method, because only there the true uplift of each customer is
  known. Nothing from it is a result about customers.
- **Models audited:** the champion (uplift forest), the T-learner (K1's uplift model) and
  the tuned response model (K1's baseline). Each has its own folder under `reports/t65/`.
- **Metrics:** Qini, AUUC and uplift@k from scikit-uplift (ADR 0001, ADR 0007). Intervals
  are percentile bootstrap, resampled within arms. No accuracy, F1 or ROC-AUC.

## 9.2 Behavioural and invariance tests

The tests are in `tests/test_t65_invariance.py`. Thresholds were fixed in the file
before the first run. A failed check is reported here as a finding, not tuned away.

| Check | Test | Threshold | Result |
|---|---|---|---|
| Scores and allocation do not depend on the outcome column (FR-04) | `test_shuffling_the_outcome_...` | exact equality | TODO(pytest) |
| Scoring refuses outcome, treatment and exposure columns | `test_scoring_refuses_...` | `ContractError` | TODO(pytest) |
| A pure-noise column barely moves the ranking | `test_permuting_a_pure_noise_column_...` | Spearman ≥ 0.80, and above a real driver | TODO(pytest) |
| Top-decile stability under reseeding | `test_top_decile_overlaps_...` | overlap ≥ 0.30 (random: 0.10) | TODO(pytest) |
| Repeated run, same seed | `test_same_seed_gives_identical_scores` | exact equality | TODO(pytest) |
| Permuted treatment gives zero uplift | `test_permuted_treatment_...` | 95% interval contains 0 | TODO(pytest) |
| Uplift ranking is not the response ranking | `test_uplift_ranking_is_not_...` | Spearman < 0.95; visits tie to response, not uplift | TODO(pytest) |
| Persuadables score above sleeping dogs (known truth) | `test_persuadables_score_...` | mean score ordering | TODO(pytest) |
| Bad input fails loudly (NFR-07) | `test_scoring_fails_loudly_...` | `ContractError`, `KeyError` | TODO(pytest) |

**A correction to the specification (section 30, item 4).** The specification says
cumulative incremental conversions must never decrease as the targeted fraction grows.
That holds only when no customer has a negative effect. With sleeping dogs the Qini curve
must be able to fall, which is the reason the suppression rule exists. The test suite
checks both cases (`test_qini_curve_never_falls_...`, `test_qini_curve_falls_when_...`).
A curve that falls in the tail is therefore not a bug by itself; a curve that falls
where no negative effect exists is.

## 9.3 Decile audit (Criteo, validation)

Source: `reports/t65/<model>/deciles.json` and, for the champion, ADR 0009 and
`artifacts/champion/decile_table.json` (authoritative for the champion's verdicts).

Control-arm conversions per champion validation decile, decile 1 (highest score) first:
**686, 52, 9, 7, 12, 6, 11, 18, 7, 4**. With the threshold of 10 (ADR 0009), deciles
3, 4, 6, 9 and 10 return `insufficient_control_data`.

What this shows:

1. **The control evidence is concentrated in decile 1.** Section 17 of the specification
   expects about 81 control conversions per decile if they spread evenly. They do not:
   decile 1 holds 686 and five deciles hold fewer than 10. The even-spread figure should
   not be quoted for the champion's deciles.
2. **Most deciles are not directional.** This follows from thin control data, which the
   specification warns about. It is reported, not tuned away (ADR 0009).
3. **The abstention rule is working as designed.** A decile with 4 control conversions
   gets no verdict, even when its point estimate looks large.

**Tied scores.** Deciles are cut at score quantiles, and a score equal to an edge goes to
the higher decile (ADR 0009). A model with many tied scores repeats edges, so some deciles
can hold no rows at all (ADR 0007 measured tie blocks of tens of thousands of rows for the
T-learner and X-learner). The script reports empty deciles and deciles with one arm only
as `Undefined`, with the interval `N/A`, and does not bootstrap them. Ties are not broken
at random, because ADR 0007 rejected an arbitrary order. A model's decile table is
therefore comparable with the champion's only where both have the same non-empty deciles.

Full decile tables (rows, arms, rates, uplift with interval, verdict) for each model:
`TODO(script)`.

## 9.4 Calibration (K5)

Predicted against measured incremental conversions per decile, in the validation replay,
for the uplift models: `TODO(script)` from `reports/t65/<model>/calibration.json`.

The response model is not calibrated against uplift. Its score is P(Y=1 | X, T=1), so it
predicts no incremental effect (Specification, replay step 7). For it, the decile table
shows the measured uplift of the customers a response ranking selects in each decile.

Reading rule, fixed in `config/kpis.yaml`: differences should straddle zero without a
systematic direction. Wide intervals are not evidence of calibration. For each decile we
state one of: *straddles zero*, *over-predicts*, *under-predicts*, or *not assessable*
(insufficient control data, or an empty arm). A decile is never called calibrated because
its interval is wide.

## 9.5 Segment audit

- **Criteo.** Features are anonymised, so segments are feature quartiles and can only be
  described structurally. For each of `f0` to `f11` and each quartile, the script reports
  the targeting rate at k = 0.2 (ties at the cut share the places, ADR 0007), its ratio to
  the overall rate, and the measured uplift with a within-arm interval:
  `TODO(script)` from `reports/t65/<model>/segment_audit.json`. No claim is made about who
  the customers are.
- **Hillstrom (sensitivity).** The negative-uplift profile uses the dataset's own feature
  names. Control has about 120 conversions in total (ADR 0003), so every interval is wide
  and the profile is descriptive only. `TODO(script)`.
- **Synthetic campaign (method check).** The audit is run on a campaign where the true
  segment of each customer is known, to show that it can recover persuadables and
  sleeping dogs when they exist (`test_persuadables_score_above_sleeping_dogs`).

`segment_label` is an inference for presentation, never ground truth (interface 3).

## 9.6 Where the model fails

`TODO(script)`: the three deciles or segments where predicted and measured uplift
disagree most, each with a stated hypothesis and what would test it.

Context from the K1 run (validation, `reports/k1-result.json`, ADR 0008): the
T-learner policy minus the response-model policy at k = 0.2 is −46.5 incremental
conversions, 95% interval [−150.1, 71.2]. The interval contains zero, so the models are
not distinguishable on this split. This is the finding. The error analysis reads this
record and does not re-run or re-tune K1.

K4 (validation, #119): Qini coefficient −0.0127, 95% interval [−0.0419, 0.0156]. The
interval contains zero, as it should for a permuted treatment.

## 9.7 Limitations

- Bootstrap intervals treat rows as independent. Criteo has no user id
  (`docs/unit-of-observation.md`), so clustered rows would make every interval too narrow.
- Decile intervals are conditional on the decile's row counts (ADR 0009), not a bootstrap
  of the whole validation split.
- The synthetic campaign has chosen effect sizes. It tests methods, not conclusions.
- Behavioural thresholds are team choices. They were fixed before the first run and are
  listed in section 9.2.
- All real-data numbers are validation numbers and are preliminary until T70 is recorded.

## 9.8 Reproducing this section

```powershell
.venv\Scripts\python -m pytest tests\test_t65_invariance.py -q
.venv\Scripts\python scripts\t65_error_analysis.py --scores <champion scores> --score-column <column> --model-name champion
.venv\Scripts\python scripts\t65_error_analysis.py --scores <T-learner scores> --score-column <column>
.venv\Scripts\python scripts\t65_error_analysis.py --scores <response scores> --score-column <column> --score-kind response
```

Each run writes `reports/t65/<model>/` with `deciles.json`, `calibration.json`,
`k1.json`, `segment_audit.json`, `manifest.json` (git commit, SHA-256 of the scores and
of the configuration, and `test_split_opened: false`) and `t65-error-analysis.md`.