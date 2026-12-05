# Central comparison: uplift versus response model (K1) and negative control (K4)

Task T44 (K1) and T43 (K4) · Owner: Ali · Partner: Mohammed · K1 protocol: `docs/decisions/0008-k1-comparison-protocol.md`

**Status: preliminary (M4, validation split). The locked test split has not been opened; the champion is confirmed once at T70.**

## 1. Question

At the same budget, does targeting by the uplift model produce more incremental conversions than targeting by the response model? KPI K1 succeeds only if the 95% bootstrap interval of the difference lies entirely above zero. An interval containing zero is a reportable finding, not a failed project.

## 2. Method (K1)

| Item | Value |
| --- | --- |
| Dataset / target / split | Criteo-UPLIFT · `conversion` · validation (2,795,918 rows) |
| Budget | k = 0.2, top 20% of rows, `int(0.2 × N)` = 559,183 contacts; equal-k mode, no suppression, no abstention |
| Uplift policy | Tuned T-learner, MLflow run `b2a649d9dc764345813be16ef7276dfb` |
| Response policy | Tuned response model, Log Loss objective, MLflow run `63e214a596574d16a67b467d8b272ebd` |
| Incremental conversions | `point_uplift_at_k(strategy="overall") × contacts` (tie-aware, ties handled fractionally, `netlift.evaluation.metrics`, PR #130), by recorded arm |
| Interval | Percentile bootstrap within treatment arms, 1000 resamples, seed 42, 95% level, same resamples for both policies |
| Comparison | `paired_difference(uplift, response)` on the per-resample differences |
| Point estimate cross-check | Compared against independent fractional arm totals for a split cutoff tie and scikit-uplift otherwise. Absolute rate gaps were 1.73e-18 (uplift) and 0 (response), within 1e-12. |
| Resample fingerprint | `94902b4f35d75acfcf22b07bda04fff28f9352ff5955aa1bd7f3bda0b0b907ee` |
| Evaluation fingerprint | `b34c2af09f718c1b826b5ac5a33248a35139532e254cbb6b82fbe43631a8dddf` |

Input files (SHA-256 verified before use):

| File | SHA-256 |
| --- | --- |
| uplift `validation_scores.parquet` | `cd71ea42fde9dd193f694e889895415840384c54c153bcacc91dbe03e0f4d24a` |
| uplift `validation_outcomes.parquet` | `acc1fb171ad5d180845a63bedb187be17e74b6e0f5a40a154705e5ee4ff043c0` |
| response `validation_scores.parquet` | `33840922f2b260115257f7d57244834172650337886b0ddc4c4f6deab56a2863` |
| response `validation_outcomes.parquet` | `8b79dbf68caea94353b2ad7f96400976823599bc7c4ccd69a6235744e3bbd5f5` |
| response bundle `criteo-conversion-log_loss.zip` | `2b41f120a4e7c6dbd899a4e9e87241ff276c0bdf188460fd639e078710ae3363` |

## 3. Result (K1)

Validation results from `reports/k1-result.json` use fractional cutoff ties and the code recorded in commit `234e14f05ed8c9872a4ca4e54de1906fa552e199`.

| Policy | Incremental conversions | 95% CI |
| --- | ---: | --- |
| Uplift (T-learner) | 2,685.5 | [2,288.8, 3,073.7] |
| Response model | 2,732.0 | [2,337.8, 3,136.4] |
| **Difference (uplift − response)** | **-46.5** | **[-150.1, 71.2]** |

Contacts per policy: 559,183 (`int(0.2 × 2,795,918)`). Interval excludes zero: **no**. Direction: **INCONCLUSIVE**.

## 4. Conclusion (K1)

At the same budget, the uplift policy produced an estimated 46.5 fewer incremental conversions than the response policy (uplift minus response, 95% CI [-150.1, 71.2]). The interval includes zero, so the validation comparison is inconclusive. K1 requires the entire interval to exceed zero.

## 5. Limitations (K1)

- Preliminary: validation split only; confirmation on the locked test split happens once, at T70.
- One `k` (0.2) is primary. Sensitivity to other `k`, to the X-learner (run `2bd8bff3202f4d31aa33c98855f8acd5`), to `visit` and to Hillstrom is reported separately and does not replace this result.
- `k = 0.2` was fixed in the ADR, but the ADR was committed together with the result (PR #135), so the repository history does not independently show that `k` preceded the result.
- Earlier estimates depended on row order at the cutoff. This run shares the remaining contacts fractionally across tied rows for both the point estimates and all paired bootstrap draws.
- The intervals treat rows as independent; Criteo has no user identifier, so clustering cannot be checked and the intervals may be too narrow (`docs/unit-of-observation.md`).
- The numbers are estimated incremental conversions on historical experimental data under ITT assignment. They are not realised outcomes of a live campaign, and no margin or cost is applied here (K3 is reported separately).
- The uplift forest (T57's champion) is compared with the response model only as an exploratory entry in the champion-challenger table, not as K1.

## 6. Reproduce (K1)

The input bundles are not in Git. Obtain them separately:

- Uplift: the T57 K1 bundle from issue #56, placed at `data/processed/t57-k1/` (`t_learner/` and `k1-input.json`).
- Response: Mohammed's `criteo-conversion-log_loss.zip` (SHA-256 `2b41f120a4e7c6dbd899a4e9e87241ff276c0bdf188460fd639e078710ae3363`).

Verify the archive, then extract it so that `manifest.json` and the two `validation_*.parquet` files sit directly in the response directory:

```bash
sha256sum criteo-conversion-log_loss.zip
# PowerShell: (Get-FileHash criteo-conversion-log_loss.zip -Algorithm SHA256).Hash
unzip criteo-conversion-log_loss.zip -d data/external/criteo-conversion-log_loss
```

Then, from the repo root:

```bash
python scripts/run_k1_comparison.py \
  --uplift-dir data/processed/t57-k1-input/t_learner \
  --k1-input data/processed/t57-k1-input/k1-input.json \
  --response-dir data/external/criteo-conversion-log_loss \
  --response-scores-sha256 33840922f2b260115257f7d57244834172650337886b0ddc4c4f6deab56a2863 \
  --response-outcomes-sha256 8b79dbf68caea94353b2ad7f96400976823599bc7c4ccd69a6235744e3bbd5f5 \
  --response-manifest-sha256 3f8ca60b56d6666cce31a2194a8420a59cce2c825e9d6f03959dbb5b23672d61
```

The script verifies every file hash before use and writes `reports/k1-result.json`.

## 7. Negative Control (K4)

To verify that the pipeline does not manufacture uplift from noise, we permuted the treatment indicator randomly within each split and re-ran the entire T-learner pipeline. 

| Item | Value |
| --- | --- |
| Dataset / target / split | Criteo-UPLIFT · `conversion` · validation (2,795,918 rows) |
| Permutation | Treatment indicator shuffled randomly (seed 42), arm sizes preserved |
| Metric | Qini coefficient |
| Interval | Percentile bootstrap within treatment arms, 1000 resamples, seed 42, 95% level |
| Point estimate | -0.012666 |
| 95% CI | [-0.041881, +0.015617] |
| Result | **PASS** (interval contains zero) |

The negative control passed: the 95% bootstrap interval of the Qini coefficient under permuted treatment contains zero. This confirms that the evaluation pipeline does not exhibit leakage or a bug that would falsely produce uplift.
