# Central comparison: uplift versus response model (K1) and negative control (K4)

Task T44 (K1) and T43 (K4) · Owner: Ali · Partner: Mohammed · K1 protocol: `docs/decisions/0007-k1-comparison-protocol.md`

**Status: preliminary (M4, validation split). The locked test split has not been opened; the champion is confirmed once at T70.**

## 1. Question

At the same budget, does targeting by the uplift model produce more incremental conversions than targeting by the response model? KPI K1 succeeds only if the 95% bootstrap interval of the difference lies entirely above zero. An interval containing zero is a reportable finding, not a failed project.

## 2. Method (K1)

| Item | Value |
| --- | --- |
| Dataset / target / split | Criteo-UPLIFT · `conversion` · validation (2,795,918 rows) |
| Budget | k = 0.2, top 20% of rows (559,184 contacts); equal-k mode, no suppression, no abstention |
| Uplift policy | Tuned T-learner, MLflow run `b2a649d9dc764345813be16ef7276dfb` |
| Response policy | Tuned response model, Log Loss objective, MLflow run `63e214a596574d16a67b467d8b272ebd` |
| Incremental conversions | (treated rate − control rate) within the selected rows × contacts, by recorded arm |
| Interval | Percentile bootstrap within treatment arms, 1000 resamples, seed 42, 95% level, same resamples for both policies |
| Comparison | `paired_difference(uplift, response)` on the per-resample differences |
| Library cross-check | Rate difference agrees with `sklift.metrics.uplift_at_k` (overall) within 1e-4 |
| Resample fingerprint | `94902b4f35d75acfcf22b07bda04fff28f9352ff5955aa1bd7f3bda0b0b907ee` |
| Evaluation fingerprint | `b34c2af09f718c1b826b5ac5a33248a35139532e254cbb6b82fbe43631a8dddf` |

Input files (SHA-256 verified before use):

| File | SHA-256 |
| --- | --- |
| uplift `validation_scores.parquet` | `cd71ea42fde9dd193f694e889895415840384c54c153bcacc91dbe03e0f4d24a` |
| uplift `validation_outcomes.parquet` | `acc1fb171ad5d180845a63bedb187be17e74b6e0f5a40a154705e5ee4ff043c0` |
| response `validation_scores.parquet` | `6B794BC3C1F98B3DE6F91E251164ABD21B4A1379601A3B1A3036C103745306CA` |
| response `validation_outcomes.parquet` | `CC17E2033E619D07BE653DCD7010C4DD34A62A80075013B4A3EF210CC354EF7C` |

## 3. Result (K1)

| Policy | Incremental conversions | 95% CI |
| --- | ---: | --- |
| Uplift (T-learner) | 2,682.3 | [2,288.3, 3,074.1] |
| Response model | 2,732.0 | [2,337.7, 3,136.4] |
| **Difference (uplift − response)** | **−49.7** | **[−151.6, 70.9]** |

Interval excludes zero: **no**. Direction: **inconclusive**.

## 4. Conclusion (K1)

The difference is −49.7 incremental conversions (95% CI [−151.6, 70.9]), and the interval contains zero. On this split the two policies are not distinguishable at k = 0.2. K1's success condition is not met. Per the specification, an interval containing zero is a reportable finding, not a failed project. This is preliminary until T70.

## 5. Limitations (K1)

- Preliminary: validation split only; confirmation on the locked test split happens once, at T70.
- One `k` (0.2) is primary. Sensitivity to other `k`, to the X-learner (run `2bd8bff3202f4d31aa33c98855f8acd5`), to `visit` and to Hillstrom is reported separately and does not replace this result.
- The intervals treat rows as independent; Criteo has no user identifier, so clustering cannot be checked and the intervals may be too narrow (`docs/unit-of-observation.md`).
- The numbers are estimated incremental conversions on historical experimental data under ITT assignment. They are not realised outcomes of a live campaign, and no margin or cost is applied here (K3 is reported separately).
- The uplift forest (T57's champion) is compared with the response model only as an exploratory entry in the champion-challenger table, not as K1.

## 6. Reproduce (K1)

```bash
python scripts/run_k1_comparison.py \
  --uplift-dir data/processed/t57-k1/t_learner \
  --k1-input data/processed/t57-k1/k1-input.json \
  --response-dir data/k1_inputs/response \
  --response-scores-sha256 6B794BC3C1F98B3DE6F91E251164ABD21B4A1379601A3B1A3036C103745306CA \
  --response-outcomes-sha256 CC17E2033E619D07BE653DCD7010C4DD34A62A80075013B4A3EF210CC354EF7C \
  --response-manifest-sha256 F10F9F07AAAA52938315F6FA2D503578D7FA069CD8999C91389B47E53FD8F221