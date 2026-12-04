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
| Library cross-check | Rate difference agrees with `sklift.metrics.uplift_at_k` (overall), called directly, within 1e-4 |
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

Filled from `reports/k1-result.json` after the re-run with the tie-aware selection (ADR 0008, second amendment). Values from earlier runs are superseded and are not reported.

| Policy | Incremental conversions | 95% CI |
| --- | ---: | --- |
| Uplift (T-learner) | 2,676.0 | [2,261.6, 3,056.6] |
| Response model | 2,732.0 | [2,337.7, 3,136.4] |
| **Difference (uplift − response)** | **−56.1** | **[−174.9, +54.7]** |

Contacts per policy: 559,183 (`int(0.2 × 2,795,918)`). Interval excludes zero: **no**. Direction: **INCONCLUSIVE**.

## 4. Conclusion (K1)

The difference is −56.1 incremental conversions (95% CI [−174.9, +54.7]), and the interval contains zero. On this split the two policies are not distinguishable at k = 0.2. K1's success condition is not met. Per the specification, an interval containing zero is a reportable finding, not a failed project. This is preliminary until T70.

## 5. Limitations (K1)

- Preliminary: validation split only; confirmation on the locked test split happens once, at T70.
- One `k` (0.2) is primary. Sensitivity to other `k`, to the X-learner (run `2bd8bff3202f4d31aa33c98855f8acd5`), to `visit` and to Hillstrom is reported separately and does not replace this result.
- k = 0.2 was fixed in this record before the K1 run, but the record was committed to the repository together with the result (PR #135), so the git history alone cannot show that k preceded the result.
- K1 was run more than once. The first run used `numpy.argpartition` with `ceil(k × N)`; a second run used `point_uplift_at_k` that review found did not handle boundary ties as specified. The final run uses `point_uplift_at_k` with `ties="fractional"` and `int(k × N)` (ADR 0008, amendments). The repeats followed knowledge of earlier results; only the latest run is reported.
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
