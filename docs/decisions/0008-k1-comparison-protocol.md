# 0008 – K1 comparison protocol (T44)

Status: accepted
Date: 2026-11-30
Deciders: Ali (owner), Mohammed (partner)

## Context

K1 is the project's primary KPI: incremental conversions of the uplift policy
versus the response-model policy at the same budget, with a 95% bootstrap
interval of the difference (`config/kpis.yaml`, Specification Sections 9, 14).
Issue #56 (T44) requires the primary `k` to be recorded before the first run. The
T57 K1 input (issue #56, 23 Nov) and the tuned response baseline (#107, #115)
supply the scores. This record fixes the protocol for the K1 run.

It is numbered 0008 because PR #130 took 0007.

**Timing of k.** `k = 0.2` was fixed in this record before the K1 run, but the
record was committed to the repository together with the result (PR #135), so
the git history alone cannot show that `k` preceded the result.

## Decision

1. **Data.** Criteo-UPLIFT, target `conversion`, **validation split only**. The
   test split stays locked until T70 and is not read here.
2. **Primary k = 0.2.** Each policy contacts the top 20% of validation rows,
   `int(0.2 * N)` rows (559,183 of 2,795,918), ranked by its own score. No
   suppression, no abstention (equal-k mode, Specification Section 13). Other
   values of k are sensitivity analyses, reported separately and never promoted
   to primary after the fact.
3. **Uplift policy.** The tuned T-learner, MLflow run
   `b2a649d9dc764345813be16ef7276dfb` (`T57-t-learner-refit`), chosen by the
   ADR 0006 rule (better of T- and X-learner on out-of-fold Qini) before results
   existed. Its out-of-fold Qini is 0.182547 on the training split. The uplift
   forest is T57's champion but is **not** K1's model; its comparison with the
   response model is exploratory and goes in the champion-challenger table.
4. **Response policy.** The tuned response model scored with the Log Loss
   objective, MLflow run `63e214a596574d16a67b467d8b272ebd`. This supersedes
   ADR 0005 for the primary comparison. It ranks by `P(Y=1 | X, T=1)`, as in
   Specification Section 9.
5. **Input integrity.** Every file is verified by SHA-256 before use (uplift
   hashes as published in #56; response hashes passed on the command line and
   recorded in the report). The response bundle is Mohammed's
   `criteo-conversion-log_loss.zip`
   (SHA-256 `2b41f120a4e7c6dbd899a4e9e87241ff276c0bdf188460fd639e078710ae3363`);
   bundles are kept outside Git. Scores and outcomes are merged strictly on
   `row_id` (one-to-one, no unmatched rows). Both policies must carry identical
   `row_id`, `y` and `t`. Both manifests must state Criteo, `conversion`,
   `validation`, `tuned: true`, `test_split_opened: false`; the response manifest
   must state `score_kind: response`, so an uplift bundle can never stand in for
   the baseline.
6. **Metric.** Incremental conversions =
   `point_uplift_at_k(y, score, t, k=k, strategy="overall") × contacts`, with
   `point_uplift_at_k` from `netlift.evaluation.metrics` (tie-aware, PR #130;
   ties at the selection boundary are handled fractionally, `ties="fractional"`)
   and `contacts = int(k × N)`. The script cross-checks the rate against
   `sklift.metrics.uplift_at_k` (strategy `overall`) called directly and stops
   if they differ by more than 1e-4 (ADR 0001, decision 3).
7. **Interval.** Percentile bootstrap resampled within treatment arms, 1,000
   resamples, 95% level, seed 42, using `within_arm_bootstrap_indices`. Each
   resample re-ranks its own rows with the same tie-aware function. Both
   policies run on the same resamples, and `paired_difference(uplift, response)`
   takes the interval of the per-resample differences. It raises if the resample
   or evaluation fingerprints differ.
8. **Success condition (structural, no numeric target).** The 95% interval of
   the difference lies entirely above zero. An interval containing zero, or one
   entirely below zero, is reported as the finding it is, not re-run or re-tuned.
   The run happens once with these settings. If it must be repeated for a
   technical fault, this record is amended first and the fault is stated.
9. **Status of the result.** Preliminary M4 result on the validation split. The
   champion is confirmed once on the locked test split at T70. Out-of-fold Qini
   values from #115 (5 folds) and from T57 (3 folds) are not comparable and are
   not compared here.

## Amendments

### First amendment, 2026-11-30 (review of PR #135)

Reviewers (Mahmoud, Mohammed) asked that the selection use the tie-aware
`point_uplift_at_k` from PR #130 instead of `numpy.argpartition`, and
`int(k × N)` instead of `ceil(k × N)`. The first run used `argpartition` and
`ceil`; that result is superseded and is not reported as the K1 result. K1 was
re-run with the corrected selection. Nothing else changed: same `k`, models,
bundles, resamples (same `resample_fingerprint`), seed and success condition.
The change applies identically to both policies and to every resample.

### Second amendment, 2026-12-04 (review of PR #135, tie handling)

Mahmoud's review found that the result of the re-run above (difference -56.1,
95% CI [-174.9, 54.7]) did not handle ties at the selection boundary as
specified: [The -56.1 run called point_uplift_at_k before fractional tie handling was fully implemented in PR #130.].
K1 was re-run with `point_uplift_at_k` from `netlift.evaluation.metrics` and
`ties="fractional"` for both policies and every resample. The -56.1 result is
superseded and is not reported.

This repeat was made after the earlier results were known. Only the selection
method changed. Same `k`, models, bundles, seed, resamples and success
condition. The verdict is unchanged: INCONCLUSIVE (interval contains zero).

## Limitations stated in advance

- Bootstrap intervals treat the 13,979,592 rows as independent. Criteo has no
  user identifier (`docs/unit-of-observation.md`); if rows cluster by user, the
  intervals are too narrow. Point estimates are unaffected.
- The result describes ITT-scale uplift for one offer, one `k`, one split.
- A policy's measured incremental conversions come from its selected rows'
  recorded arms. The control rows inside a selection are the holdout
  (Specification Section 14); no random holdout is drawn.
- Boundary ties are handled by the tie-aware `point_uplift_at_k` (PR #130),
  identically for both policies. `int(k × N)` can select one row fewer than
  `ceil(k × N)`.
- `k = 0.2` was fixed in this record, which was committed together with the
  result (see Context); the history does not independently prove the order.
- K1 was run more than once, and the repeats followed knowledge of earlier
  results (see Amendments). Only the latest run is reported; the earlier ones
  are listed above so the repetition is visible.

## Consequences

K1 can be reproduced from the two bundles plus `scripts/run_k1_comparison.py`
with no manual step. The script writes `reports/k1-result.json`, and
`reports/central-comparison.md` is filled from its output.

## What would change this decision

- A wrong bundle or hash discovered after the run (the run is repeated and the
  repeat is documented here).
- The response baseline being re-tuned or replaced before T70 (a new record
  supersedes item 4).
