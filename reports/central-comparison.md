# Central comparison: uplift versus response model (K1)

Task T44 · Owner: Ali · Partner: Mohammed · Protocol: `docs/decisions/0007-k1-comparison-protocol.md`

**Status: preliminary (M4, validation split). The locked test split has not been opened; the champion is confirmed once at T70.**

> Fill every `‹…›` from the output of `scripts/run_k1_comparison.py` (also saved in `reports/k1-result.json`). Do not edit the settings after seeing the numbers.

## 1. Question

At the same budget, does targeting by the uplift model produce more incremental conversions than targeting by the response model? KPI K1 succeeds only if the 95% bootstrap interval of the difference lies entirely above zero. An interval containing zero is a reportable finding, not a failed project.

## 2. Method

| Item | Value |
| --- | --- |
| Dataset / target / split | Criteo-UPLIFT · `conversion` · validation (‹2,795,918› rows) |
| Budget | k = 0.2, top 20% of rows (‹559,184› contacts); equal-k mode, no suppression, no abstention |
| Uplift policy | Tuned T-learner, MLflow run `b2a649d9dc764345813be16ef7276dfb` |
| Response policy | Tuned response model, Log Loss objective, MLflow run `‹full run id, prefix 63e214a5›` |
| Incremental conversions | (treated rate − control rate) within the selected rows × contacts, by recorded arm |
| Interval | Percentile bootstrap within treatment arms, ‹1000› resamples, seed ‹42›, 95% level, same resamples for both policies |
| Comparison | `paired_difference(uplift, response)` on the per-resample differences |
| Library cross-check | Rate difference agrees with `sklift.metrics.uplift_at_k` (overall) to ‹gap› |
| Resample fingerprint | `‹sha256›` |
| Evaluation fingerprint | `‹sha256›` |

Input files (SHA-256 verified before use):

| File | SHA-256 |
| --- | --- |
| uplift `validation_scores.parquet` | `cd71ea42fde9dd193f694e889895415840384c54c153bcacc91dbe03e0f4d24a` |
| uplift `validation_outcomes.parquet` | `acc1fb171ad5d180845a63bedb187be17e74b6e0f5a40a154705e5ee4ff043c0` |
| response `validation_scores.parquet` | `‹sha256›` |
| response `validation_outcomes.parquet` | `‹sha256›` |

## 3. Result

| Policy | Incremental conversions | 95% CI |
| --- | ---: | --- |
| Uplift (T-learner) | ‹value› | [‹low›, ‹high›] |
| Response model | ‹value› | [‹low›, ‹high›] |
| **Difference (uplift − response)** | **‹value›** | **[‹low›, ‹high›]** |

Interval excludes zero: ‹yes / no›. Direction: ‹uplift better / response better / inconclusive›.

## 4. Conclusion

Keep exactly one paragraph and delete the others.

- **Uplift better.** At k = 0.2 on the validation split, the uplift policy produced ‹value› more incremental conversions than the response model (95% CI [‹low›, ‹high›], paired bootstrap, 1,000 resamples). The interval excludes zero, so K1's success condition is met on validation. This is preliminary until T70.
- **Inconclusive.** The difference is ‹value› incremental conversions (95% CI [‹low›, ‹high›]), and the interval contains zero. On this split the two policies are not distinguishable at k = 0.2. K1's success condition is not met. Next step: ‹investigation planned, agreed with Mohammed›.
- **Response better.** The response model produced ‹value› more incremental conversions than the uplift policy (95% CI [‹low›, ‹high›] for uplift − response, entirely below zero). K1's success condition is not met, and the report investigates why before T70.

## 5. Limitations

- Preliminary: validation split only; confirmation on the locked test split happens once, at T70.
- One `k` (0.2) is primary. Sensitivity to other `k`, to the X-learner (run `2bd8bff3202f4d31aa33c98855f8acd5`), to `visit` and to Hillstrom is reported separately and does not replace this result.
- The intervals treat rows as independent; Criteo has no user identifier, so clustering cannot be checked and the intervals may be too narrow (`docs/unit-of-observation.md`).
- The numbers are estimated incremental conversions on historical experimental data under ITT assignment. They are not realised outcomes of a live campaign, and no margin or cost is applied here (K3 is reported separately).
- The uplift forest (T57's champion) is compared with the response model only as an exploratory entry in the champion-challenger table, not as K1.

## 6. Reproduce

```bash
python scripts/run_k1_comparison.py \
  --uplift-dir data/processed/t57-k1/t_learner \
  --k1-input data/processed/t57-k1/k1-input.json \
  --response-dir ‹response bundle directory› \
  --response-scores-sha256 ‹sha256› \
  --response-outcomes-sha256 ‹sha256› \
  --response-manifest-sha256 ‹sha256›
```
