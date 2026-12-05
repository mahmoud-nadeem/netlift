# 7. Evaluation and results

Owner: Ali Alaa. Drafted by Mahmoud, reviewed by the owner.

**Every number in this section is on the validation split and is preliminary.** The locked test
split has not been opened: T70 (the one opening; its procedure is ADR 0010, #146, merged on 5 Dec, `70054b8`; the freeze and the `t70-freeze` tag follow on Sunday morning) has not run, so no
locked-test confirmation is reported here.

## 7.1 How every metric is computed

- **Library:** scikit-uplift 0.5.1 is the single source of every Qini, AUUC and uplift@k
  (ADR 0001). causalml supplies an estimator only; the two libraries' Qini values are different
  quantities and never share a label.
- **uplift@k** is the treated conversion rate minus the control conversion rate among the top k%
  of customers, strategy `overall`. When scores tie at the cut, the tied block shares the
  remaining places by fractional weight (ADR 0007, #130). Each arm's rate is then a ratio of
  expected counts. It does not depend on the row order, and it equals scikit-uplift's value when no
  tie crosses the cut. On the K1 scores, its gap to the mean of 200 random tie orders is at most
  0.000000663 (`reports/uplift-at-k-random-ties.json`, `scripts/uplift_at_k_random_ties.py`).
- **Intervals:** 95% percentile bootstrap, 1,000 resamples, seed 42, **resampled within treatment
  arms** (`within_arm_bootstrap_indices`, T39). Every model is evaluated on the same resamples, so
  differences between models have their own paired interval (`paired_difference`).
- **Not reported:** accuracy, F1, precision, recall and ROC-AUC. They measure predicting
  conversion, not the effect of the contact.

## 7.2 The champion–challenger table (validation, Criteo conversion)

From `reports/t57-champion-challenger.md` and `.json`, produced by
`scripts/champion_challenger_table.py` (run on `afd4739`, 29 Nov; rerun on `72bfba5`, 1 Dec,
identical in all 455 fields). Point value, then the 95% interval.

| Model | Qini | AUUC | uplift@10% | uplift@20% | uplift@30% |
|---|---|---|---|---|---|
| Uplift forest (champion) | 0.158352 [0.127605, 0.189846] | 0.005110 [0.004186, 0.006051] | 0.007238 [0.005762, 0.008712] | 0.004372 [0.003647, 0.005095] | 0.003135 [0.002665, 0.003607] |
| T-learner | 0.174857 [0.144557, 0.205446] | 0.005667 [0.004759, 0.006560] | 0.007829 [0.006375, 0.009244] | 0.004802 [0.004093, 0.005497] | 0.003389 [0.002942, 0.003863] |
| X-learner | 0.193254 [0.162823, 0.223754] | 0.006249 [0.005323, 0.007133] | 0.008374 [0.006939, 0.009751] | 0.004991 [0.004285, 0.005679] | 0.003538 [0.003091, 0.003998] |
| Response model | 0.182912 [0.154422, 0.214914] | 0.005924 [0.005083, 0.006815] | 0.007986 [0.006496, 0.009450] | 0.004886 [0.004181, 0.005609] | 0.003482 [0.003035, 0.003957] |

Paired difference, challenger minus forest, same resamples:

| Model | Qini | AUUC | uplift@10% | uplift@20% | uplift@30% |
|---|---|---|---|---|---|
| T-learner | 0.016505 [0.003624, 0.029453] | 0.000557 [0.000138, 0.000984] | 0.000590 [0.000099, 0.001077] | 0.000430 [0.000175, 0.000666] | 0.000254 [0.000099, 0.000407] |
| X-learner | 0.034903 [0.018372, 0.051682] | 0.001139 [0.000593, 0.001674] | 0.001136 [0.000576, 0.001697] | 0.000619 [0.000372, 0.000869] | 0.000403 [0.000224, 0.000575] |
| Response model | 0.024560 [0.015100, 0.033501] | 0.000814 [0.000506, 0.001103] | 0.000748 [0.000271, 0.001183] | 0.000513 [0.000281, 0.000699] | 0.000347 [0.000202, 0.000490] |

**On validation, the forest ranks below every challenger, the response model included, on all
five metrics, and all fifteen paired intervals exclude zero.** The champion stays the forest
(section 6.4). It was chosen by ADR 0006's rule on out-of-fold Qini inside the training split
before these numbers existed. Switching to the best model on validation would turn validation
into a selection set and make every number in this table optimistic. The locked test split (T70)
gives every model's unbiased number. The most likely cause of the reversal is the search protocol
(a 10% subsample, three folds), not the model family; that is a hypothesis, and re-running the
selection with full-data cross-validation is the first future-work item (section 16). The
response model's strong showing is reported as a finding.

## 7.3 The KPIs

| KPI | Result | Source |
|---|---|---|
| **K1** incremental conversions against the response model at equal budget | **Inconclusive on validation:** uplift minus response = **−46.5 incremental conversions, 95% CI [−150.1, +71.2]** at k = 0.2 (559,183 contacts). The interval contains zero, so K1's success condition (interval entirely above zero) is not met. *Validation (#135, merged 5 Dec).* | `reports/k1-result.json` and `reports/central-comparison.md`, `scripts/run_k1_comparison.py` |
| **K2** Qini and AUUC | The champion's validation Qini is 0.158352 [0.127605, 0.189846] and AUUC 0.005110 [0.004186, 0.006051]; both intervals lie above zero. *Validation; the success condition is judged on the locked test split, which is unopened.* | `reports/t57-champion-challenger.json` |
| **K3** incremental profit per unit of spend | Reported as a break-even value, with no cost or margin assumed (below), and beside it a profit example with stated assumptions. | `reports/t57-champion-challenger.json`; `reports/validation-comparisons.json` (#146) |
| **K4** negative control | **Pending #119.** #119 is open with changes requested at 20:15 on 5 Dec, so its validation run is not reported here. | — |
| **K5** calibration | **Not measured.** K5 needs the replay simulator (T61), which was cut from this semester. | — |
| **K6** randomization integrity | See section 4. | `reports/randomization-integrity.md` |
| **K7** leakage control | See sections 4 and 12. | `src/netlift/data/contracts.py` |
| **K8** reproducibility | The champion–challenger table was regenerated from a clean tree on a second commit (`72bfba5`) and matched the first run (`afd4739`) in all 455 fields. A run from a clean checkout on another machine (T68, #80) is still open. | `reports/t57-champion-challenger.json` on `main` and on #131 |
| **K9** serving performance | **Not measured:** no load test was run. | — |
| **K10** engineering quality | The five CI checks run on every pull request and must pass before a merge (section 12). | `.github/workflows/ci.yml` |
| **K11** documentation completeness | This report and the documents it links. | — |

### K1 in the measured form

On the Criteo validation split, at the same budget (the top 20% of 2,795,918 rows), targeting by
the uplift model (the T-learner chosen under ADR 0006) gave an estimated 2,685.5 incremental
conversions [2,288.8, 3,073.7], and targeting by the tuned response model gave 2,732.0
[2,337.8, 3,136.4]. The difference, uplift minus response, is −46.5 [−150.1, +71.2]. **The two
policies are not distinguishable on validation.** This agrees with the table above: at 20%, the
T-learner's uplift@k is 0.004802 and the response model's 0.004886. The result file records
`ties = fractional`. The pre-registration caveat stated in #135 applies: `k = 0.2` is in ADR 0008,
but that record was committed together with the first result, so the history does not show
independently that k came first.

### K3 as a break-even value

The specification makes cost and margin business inputs, so this report assumes neither. K3 is
reported as **q, the incremental conversions per contact at the primary k**, for K1's uplift
policy: **q = 0.004802 [0.004093, 0.005497]** (the T-learner's uplift@20%, validation). Contacting
pays off when the cost-to-margin ratio c/m is below q, that is, when the margin per conversion is
more than about 208 times the cost per contact (1/q; 182 to 244 across the interval). For any
ratio a user picks, the expected profit per unit spent is q·(m/c) − 1. The website's planner takes
c and m as inputs (section 11 and the user manual).

### Uplift against response: the X-learner

K1's uplift model is the T-learner (ADR 0006). The X-learner, the best uplift model on validation,
was also compared with the response model, on the table's same 1,000 within-arm resamples
(`reports/validation-comparisons.json` and `.md`, `scripts/validation_comparisons.py`, #146).
Validation, preliminary.

| Metric | X-learner | Response model | X-learner minus response |
|---|---|---|---|
| Qini | 0.193254 [0.162823, 0.223754] | 0.182912 [0.154422, 0.214914] | 0.010342 [−0.004032, 0.025619] |
| AUUC | 0.006249 [0.005323, 0.007133] | 0.005924 [0.005083, 0.006815] | 0.000325 [−0.000141, 0.000838] |
| uplift@10% | 0.008374 [0.006939, 0.009751] | 0.007986 [0.006496, 0.009450] | 0.000388 [−0.000069, 0.000903] |
| uplift@20% | 0.004991 [0.004285, 0.005679] | 0.004886 [0.004181, 0.005609] | 0.000106 [−0.000125, 0.000351] |
| uplift@30% | 0.003538 [0.003091, 0.003998] | 0.003482 [0.003035, 0.003957] | 0.000056 [−0.000092, 0.000206] |

At k = 0.2 (559,183 contacts), the X-learner gave 2,791.1 incremental conversions
[2,395.8, 3,175.5] and the response model 2,732.0 [2,337.8, 3,136.4]; the difference is 59.1
[−70.0, 196.4]. **All six paired intervals contain zero: on validation, the best uplift model
and the tuned response model are not distinguishable.** Spearman's rank correlation between the
two models' validation scores is 0.7092 (2,795,918 rows), so they rank customers similarly but
not identically. T70 reports the same comparison on the locked test split (ADR 0010).

### A profit example under stated assumptions

K3's break-even value assumes nothing. To show what the decision layer does with money, this
example fixes a cost and a margin in `config/t70.yaml` before T70's freeze. They are assumptions
from published benchmarks, not measurements of any real campaign:

- **Margin per conversion** m = $61.22 × 40% = **$24.49**. $61.22 is the median average order
  value across paid advertising channels, August 2025 to July 2026, in Triple Whale's
  [Ecommerce Benchmarks](https://www.triplewhale.com/blog/ecommerce-benchmarks). The 40% gross
  margin is our choice. Flowium's
  [Ecommerce Profitability Benchmarks](https://flowium.com/blog/ecommerce-profitability-benchmarks/)
  (published 20 Apr 2026, no data period stated) gives typical DTC gross margins by category,
  from 15–30% (Electronics and Tech) to 50–70% (Beauty & Cosmetics); 40% lies within the ranges
  for Apparel & Fashion (40–60%), Pet Products (35–45%) and Food & Beverage (25–45%).
- **Cost per contact** c = 10 impressions × $11.66 CPM / 1,000 = **$0.117**. $11.66 is the
  lowest CPM in the same Triple Whale page's table of benchmarks by industry sector (Automotive;
  next is Apparel & Accessories at $11.72). 10 impressions per contacted customer is our
  assumption, with 5 ($0.058) and 20 ($0.233) as sensitivity.

The Triple Whale page shows "Published: 2026-02-03" but labels its data August 2025 to July 2026;
we cite the page as published, with that date.

Incremental profit is m × incremental conversions − c × contacts, for three policies on the same
resamples (`reports/validation-comparisons.json`):

| Policy (validation, 10 impressions) | Contacts | Incremental conversions | Incremental profit |
|---|---|---|---|
| Champion with the decision layer, profit-maximising | 43,663 | 1,076.7 [752.7, 1,415.6] | $21,275 [$13,352, $29,575] |
| Top 20% by response score | 559,183 | 2,732.0 [2,337.8, 3,136.4] | $1,701 [−$7,954, $11,603] |
| Top 20% by the champion's score | 559,183 | 2,445.0 [2,039.2, 2,848.9] | −$5,329 [−$15,264, $4,562] |

Paired differences in incremental profit:

| Impressions per contact (c) | Decision layer minus response top 20% | Decision layer minus champion top 20% | Champion top 20% minus response top 20% |
|---|---|---|---|
| 5 ($0.058) | −$6,225 [−$11,030, −$1,076] | $804 [−$3,641, $5,570] | −$7,029 [−$9,578, −$3,843] |
| 10 ($0.117) | $19,575 [$12,543, $26,340] | $26,604 [$20,299, $33,154] | −$7,029 [−$9,578, −$3,843] |
| 20 ($0.233) | $76,269 [$68,906, $83,801] | $83,299 [$76,077, $90,423] | −$7,029 [−$9,578, −$3,843] |

In the measured form: at 10 impressions, the decision layer contacts 43,663 customers (7.8% of
the 20% budget's contacts) and earns $19,575 [$12,543, $26,340] more than contacting the top 20%
by response score. At 20 impressions both 20% policies lose money and the decision layer does
not. At 5 impressions contact is cheap enough that the wider response-ranked list earns more,
by $6,225 [$1,076, $11,030]. The result depends on c/m, which is why K3 is reported as a
break-even value and this table as an example.

Two cautions. First, the decision layer contacts customers whose score is above c/m in deciles
recommended `contact`; at every cost here c/m is above decile 1's lower edge, so every contacted
customer is in decile 1. Decile 1's verdict was set on these same validation rows, although its
interval [0.0058, 0.0087] is far from zero (section 8). The test split (T70) gives the number
without that overlap. Second, at k = 0.2 the champion's ranking loses to the response model's
by 7,029 [3,843, 9,578], consistent with section 7.2: the decision layer's gain comes from
contacting fewer, higher-uplift customers, not from a better ranking at 20%.

## 7.4 The negative control (K4)

The negative control re-runs the pipeline with the treatment indicator permuted; the measured
uplift must then vanish, and its interval must contain zero. Ali's implementation is in #119
(`scripts/run_negative_control.py`), and Mohammed asked on #119 for the run on the full validation
split (seed 42, 1,000 resamples). At 20:15 on 5 Dec #119 is open with changes requested (a stray
file to remove, and a conflict with `main`), so **its result is not reported here.** T70 takes K4 from #119's validation
result once it merges, and does not open the split unless that interval contains zero
(ADR 0010, P7).

## 7.5 The locked-test confirmation (T70)

**The locked test split is still unopened.** The procedure is ADR 0010 (#146, merged on 5 Dec, `70054b8`; the freeze and the `t70-freeze` tag follow on Sunday morning): Ali's record from
#136 with the corrections of the 1 Dec review, and the script that opens the split once, writes
the persistent marker before any row is released, and evaluates everything in one pass. The pass
scores all four models and reports K1 as pre-registered (the T-learner against the response
model), the X-learner against the response model, K3's break-even q, the profit example, and the
champion's decile intervals on test next to validation's. K4 is not re-run in the pass: it comes
from #119's validation result, and the split is not opened unless that interval contains zero.

It moved from Sat 5 Dec to **Sun 6 Dec 2026, 15:00 Cairo**, so that neither the final upload nor
the single opening is rushed. #146 merged on 5 Dec; the freeze record and the `t70-freeze` tag
are made on Sunday morning, by 11:00; a rehearsal on the frozen tag runs on Sunday morning; the opening starts as soon as
the rehearsal has passed, and no later than 18:00.
A dry-run rehearsal on validation on 4 Dec reproduced the T-learner's, the X-learner's and the
response model's saved validation scores exactly, the champion's Qini, and K1 to every printed
digit, in 82 minutes. The final pass, with every model's Qini, AUUC and uplift@k, takes about
2 h 50 min at 1,000 resamples (measured on validation on 5 Dec). **No locked-test number exists
yet, and this report claims none.** If the opening cannot start by 18:00 on 6 Dec, the split stays
locked this semester, every result stays labelled validation, and the presentation says so. If it
is opened, this report is updated from `reports/t70/locked-test-result.json` only.
