# 0007 – K1 comparison protocol (T44)

Status: accepted
Date: 2026-11-23
Deciders: Ali (owner), Mohammed (partner)

## Context

K1 is the project's primary KPI: incremental conversions of the uplift policy
versus the response-model policy at the same budget, with a 95% bootstrap
interval of the difference (`config/kpis.yaml`, Specification Sections 9, 14).
Issue #56 (T44) requires the primary `k` to be recorded before the first run. The
T57 K1 input (issue #56, 23 Nov) and the tuned response baseline (#107, #115)
supply the scores. This record fixes the protocol before any K1 number exists.

## Decision

1. **Data.** Criteo-UPLIFT, target `conversion`, **validation split only**. The
   test split stays locked until T70 and is not read here.
2. **Primary k = 0.2.** Each policy contacts the top 20% of validation rows,
   `ceil(0.2 * N)` rows, ranked by its own score. No suppression, no abstention
   (equal-k mode, Specification Section 13). Other values of k are sensitivity
   analyses, reported separately and never promoted to primary after the fact.
3. **Uplift policy.** The tuned T-learner, MLflow run
   `b2a649d9dc764345813be16ef7276dfb` (`T57-t-learner-refit`), chosen by the
   ADR 0006 rule (better of T- and X-learner on out-of-fold Qini) before results
   existed. Its out-of-fold Qini is 0.182547 on the training split. The uplift
   forest is T57's champion but is **not** K1's model; its comparison with the
   response model is exploratory and goes in the champion-challenger table.
4. **Response policy.** The tuned response model scored with the Log Loss
   objective, MLflow run "63e214a596574d16a67b467d8b272ebd" (full run id to be pasted from MLflow before
   merge). This supersedes ADR 0005 for the primary comparison. It ranks by
   `P(Y=1 | X, T=1)`, as in Specification Section 9.
5. **Input integrity.** Every file is verified by SHA-256 before use (uplift
   hashes as published in #56; response hashes passed on the command line and
   recorded in the report). Scores and outcomes are merged strictly on `row_id`
   (one-to-one, no unmatched rows). Both policies must carry identical `row_id`,
   `y` and `t`. Both manifests must state Criteo, `conversion`, `validation`,
   `tuned: true`, `test_split_opened: false`; the response manifest must state
   `score_kind: response`, so an uplift bundle can never stand in for the
   baseline.
6. **Metric.** Within the selected rows,
   `incremental conversions = (treated rate − control rate) × contacts`, using
   each row's recorded arm. This is scikit-uplift's `uplift_at_k` (strategy
   `overall`) multiplied by the number of contacts; the script cross-checks its
   rate against `sklift.metrics.uplift_at_k` and stops if they differ by more than
   1e-4 (ADR 0001, decision 3).
7. **Interval.** Percentile bootstrap resampled within treatment arms, 1,000
   resamples, 95% level, seed 42, using `within_arm_bootstrap_indices`. Each
   resample re-ranks its own rows. Both policies run on the same resamples, and
   `paired_difference(uplift, response)` takes the interval of the per-resample
   differences. It raises if the resample or evaluation fingerprints differ.
8. **Success condition (structural, no numeric target).** The 95% interval of
   the difference lies entirely above zero. An interval containing zero, or one
   entirely below zero, is reported as the finding it is, not re-run or re-tuned.
   The run happens once with these settings. If it must be repeated for a
   technical fault, this record is amended first and the fault is stated.
9. **Status of the result.** Preliminary M4 result on the validation split. The
   champion is confirmed once on the locked test split at T70. Out-of-fold Qini
   values from #115 (5 folds) and from T57 (3 folds) are not comparable and are
   not compared here.

## Limitations stated in advance

- Bootstrap intervals treat the 13,979,592 rows as independent. Criteo has no
  user identifier (`docs/unit-of-observation.md`); if rows cluster by user, the
  intervals are too narrow. Point estimates are unaffected.
- The result describes ITT-scale uplift for one offer, one `k`, one split.
- A policy's measured incremental conversions come from its selected rows'
  recorded arms. The control rows inside a selection are the holdout
  (Specification Section 14); no random holdout is drawn.
- Tie handling at the selection boundary uses `numpy.argpartition`, which is
  deterministic for a given input but not a stable sort. The effect is at most a
  handful of boundary rows out of about 559,000 contacts.

## Consequences

K1 can be reproduced from the two bundles plus `scripts/run_k1_comparison.py`
with no manual step. The script writes `reports/k1-result.json`, and
`reports/central-comparison.md` is filled from its output.

## What would change this decision

- A wrong bundle or hash discovered after the run (the run is repeated and the
  repeat is documented here).
- The response baseline being re-tuned or replaced before T70 (a new record
  supersedes item 4).
