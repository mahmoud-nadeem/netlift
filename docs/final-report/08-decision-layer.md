# 8. Decision layer and simulated replay

Owner: Ali Alaa. Drafted by Mahmoud, reviewed by the owner.

The decision layer turns an uplift score into a recommendation (T55, ADR 0009). It is in #131, in
review, together with the scoring service. Nothing in this section is on `main` yet.

## 8.1 From a score to a verdict

Every customer is placed in one of ten deciles of the champion's validation scores. For each
decile, the layer holds the ITT uplift (treated rate minus control rate) and a 95% interval from
1,000 within-arm resamples, seed 42, all on the validation split. It also holds the control
conversion count. The decile table refuses to be built on the test split
(`src/netlift/decision/deciles.py`). Interface 3's rules apply in this order
(`src/netlift/decision/verdict.py`):

1. fewer control conversions in the decile than the minimum, 10 → `insufficient_control_data`,
   recommendation `no_action`;
2. interval lower bound above zero → `confident`, `contact` (persuadable);
3. interval upper bound below zero → `confident`, `suppress` (sleeping dog);
4. anything else (the interval contains zero) → `insufficient_evidence`, `no_action`.

**The threshold of 10** comes from `config/data.yaml` and the normal-approximation rule. ADR 0009
records that the decile counts had already been seen when the threshold was set.

**Both abstentions** return `no_action` with their reason. They never become a directional
recommendation. On the website, every "No action" shows its reason, with the count and the
minimum for `insufficient_control_data`.

**The champion's decile table**, from the exported bundle (`decile_table.json` in the
`champion-v1` release, written by `scripts/export_champion.py`; validation):

- four deciles get `contact` (1, 2, 5 and 7);
- five abstain for too few control conversions (3, 4, 6, 9 and 10);
- decile 8 abstains because its interval contains zero;
- no decile is a sleeping dog on validation.

**The verdicts stay as validation set them.** The forest was not selected on validation (ADR 0006
reads out-of-fold Qini inside the training split), so its validation decile intervals carry no
selection bias from the choice of model. At T70, each test customer is placed in a decile by the
same frozen validation edges, and each decile's test uplift and interval are reported next to
validation's (ADR 0010, `measure_with_edges`). Nothing is re-set from the test numbers.

## 8.2 Policy modes

`src/netlift/decision/policy.py` (#131), and the planner's cost accounting
`src/netlift/decision/costs.py` (#139, in review):

- **Fixed budget:** customers recommended `contact`, in descending score order, until the next
  customer's expected cost would take the expected total cost over the budget. The planner
  counts offer costs against the budget.
- **Profit-maximising:** customers recommended `contact` whose expected incremental profit (margin
  × decile uplift − cost per contact − offer cost × the decile's treated conversion rate) is
  positive.
- **Suppression-only:** everyone except customers recommended `suppress`.
- **No mode ever contacts a `suppress`.** A fixed-target mode was cut (ADR 0009).

The cost per contact, the offer cost and the margin are the user's assumptions. Totals carry 95%
intervals from within-arm Binomial redraws of each decile's conversions, which is the same
bootstrap as the decile table.

## 8.3 The simulated replay and its holdout

The specification's simulated replay (§14) treats a held-out slice as "next month's campaign":
it scores it, selects targets, and measures their effect by recorded arm. **The holdout is the
control-arm customers among the selected targets.** No separate random holdout is drawn; a
permanent randomized holdout is a deployment requirement only.

This is how K1 is measured (#135, ADR 0008 in review). The general replay simulator with policy
curves and SHAP (T61) was cut on 28 Nov and is future work. `POST /policy/simulate` stays a
labelled mock (`docs/design/api-contract.md`), and K5 (calibration in the replay) is not measured.
