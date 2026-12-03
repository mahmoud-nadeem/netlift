# 6. Methods: uplift forest and tuning

Owner: Mahmoud Nadeem. Drafted by Mahmoud, reviewed by the owner.

## 6.1 The objective: out-of-fold Qini inside the training split

Every model family is tuned on the same objective: scikit-uplift's Qini coefficient
(`qini_auc_score`, `negative_effect=True`) on **out-of-fold predictions inside the training
split** (ADR 0006, `docs/decisions/0006-uplift-model-search.md`). The folds are three, stratified
on the joint (treatment, outcome) key and shuffled with seed 42. The validation and test splits
are never read during tuning: `search_families` takes `splits.train` only, and the objective
refuses any matrix whose split is not `train`. Validation is for reporting only.

On Criteo, the search runs on the stratified 10% subsample of the training split (838,775 rows),
as the specification allows; the refit and every reported number use the full splits. Hillstrom
uses its full training split (25,568 rows, Mens E-Mail against control).

## 6.2 The families and the trial budget

| Family | Implementation | Searched |
|---|---|---|
| T-learner | Two LightGBM classifiers, one per arm | ADR 0005's LightGBM space |
| X-learner | T-learner outcome models, then LightGBM regressors on the imputed effects | ADR 0005's LightGBM space, one parameter set |
| Uplift forest | causalml `UpliftRandomForestClassifier` | split criterion (KL, ED, Chi), `n_estimators`, `max_depth`, `min_samples_leaf`, `min_samples_treatment`, `n_reg`, `max_features` (`config/uplift_search.yaml`) |
| Response model (baseline) | One LightGBM classifier on treated rows | ADR 0005's space, out-of-fold log loss on treated training rows (ADR 0005) |

**Every family got 30 trials**, the response model included (ADR 0005 and ADR 0006). The budget
was set from a measured fit before the first trial: at the midpoint of the forest's space one
trial took about 363 s, so 30 trials take about 3 hours (ADR 0006, "Trial budget"). Optuna TPE
with seed 42, a 4-hour cap per family, and every trial logged to MLflow under the T41 naming
conventions. All 30 trials of every family completed (`reports/t57-criteo-conversion-search.json`).

## 6.3 Out-of-fold results and the champion rule

Out-of-fold Qini on the training split, Criteo conversion
(`reports/t57-criteo-conversion-search.json`, `scripts/run_uplift_search.py`):

| Family | Out-of-fold Qini (train) | Best trial |
|---|---|---|
| Uplift forest | 0.194275 | 7 |
| T-learner | 0.182547 | 24 |
| X-learner | 0.173389 | 17 |

These are point values of the tuning objective on training folds, not reported metrics; the
intervals of the reported metrics are in section 7.

**Champion rule:** the family with the best out-of-fold Qini on Criteo conversion. That is the
uplift forest (Chi criterion, 31 trees, depth 7). It was refitted on the full training split
(8,387,755 rows) and registered as `netlift-criteo-conversion-champion` version 1, run
`58df7c9d73614f0dab7f253d23543a7b` (`scripts/refit_champion.py`, PR #122).

**K1's uplift model** was fixed by a separate rule, added to ADR 0006 on 20 Nov before any Criteo
result was seen: the better of the T- and X-learner by out-of-fold Qini. That is the T-learner,
refitted on the full training split (run `b2a649d9dc764345813be16ef7276dfb`,
`scripts/refit_k1_models.py`). The X-learner is its sensitivity input.

**Hillstrom (sensitivity leg)**, out-of-fold Qini on the full training split
(`reports/t57-hillstrom-visit-search.json`, `reports/t57-hillstrom-conversion-search.json`):

| Target | T-learner | X-learner | Uplift forest |
|---|---|---|---|
| visit | 0.017028 | 0.020424 | 0.017428 |
| conversion | 0.062464 | 0.051618 | 0.029803 |

Hillstrom does not choose the champion.

## 6.4 What the validation split then showed

On validation the order reverses: the forest is below the T-learner, the X-learner and the
response model on every metric, and the paired intervals exclude zero (section 7,
`reports/t57-champion-challenger.json`). **The champion rule stays as written.** Changing the
champion after seeing validation would make the validation numbers optimistic, which is what the
rule exists to prevent; the locked test split (T70) is where the choice is confirmed. Two likely
reasons, which are hypotheses rather than findings: the search ran on a 10% subsample with three
folds, so each family's out-of-fold Qini is itself noisy; and the forest's parameters (for example
`min_samples_leaf` 124) were tuned on 838,775 rows and refitted on 8.4 million, where the same
values give a very different tree.

## 6.5 Engineering notes

- The forest refit ran out of memory with all 16 workers on a 15.6 GB machine, because each
  worker copies the 8.4-million-row split. `scripts/refit_champion.py --n-jobs` (default 6) limits
  the workers; each tree's seed is drawn before the parallel step, so the model does not depend
  on the worker count.
- `uplift_search.py` carries its own copy of the T56 T- and X-learner definitions. Swapping it for
  #117's classes is deferred to future work: every T57 number, the champion and the K1 inputs were
  produced with this copy (ADR 0006).
