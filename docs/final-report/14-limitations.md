# 14. Limitations

Owner: Mahmoud Nadeem. Drafted by Mahmoud, reviewed by the owner.

The specification's list (§52) first, then what this project's own work adds.

## 14.1 From the specification

1. **Public benchmark data, not Egyptian market data.** Criteo is display advertising; Hillstrom is
   a 2008 US e-mail campaign. Nothing here is measured on an Egyptian market.
2. **Anonymised features on the primary dataset.** Criteo's f0–f11 have no names, so no segment
   can be described in business terms.
3. **One intervention, one context.** Each dataset has a single treatment, and the result does not
   transfer to other offers or channels.
4. **Small effects, wide intervals.** Criteo's conversion uplift is a fraction of a percentage
   point. K1's interval spans about 220 incremental conversions on 559,183 contacts.
5. **Short outcome windows.** Hillstrom's outcomes cover two weeks.
6. **SUTVA is assumed, not tested.** One customer's contact is assumed not to affect another's
   outcome.
7. **The replay is not a campaign.** Every number is an estimate on historical experimental data.
   None is realised money.
8. **ITT is the headline estimand.** The complier (treatment-on-the-treated) effect describes a
   small, self-selected group, and it is not compared with population means. The specification's
   example: 3.20 percentage points among compliers, on a 2.18% complier baseline (+146%), where
   compliers are 3.60% of treated users (`scripts/criteo_complier_baseline.py`, #27).
9. **Never validated against a live campaign.**
10. **No computer vision or NLP.**

## 14.2 From this project

- **The locked test split is unopened.** Every result is on validation and preliminary (section
  7.5).
- **The champion ranks below its challengers on validation** (section 7.2). The champion rule
  holds until the locked test split confirms or contradicts it.
- **The search ran on a 10% subsample with three folds.** Each family's out-of-fold Qini is a noisy
  estimate, and this is the most likely cause of the reversal on validation (section 6.4). Re-running
  the selection with full-data cross-validation is the first future-work item (section 16).
- **Rows are treated as independent.** Criteo has no user ID, and 20.11% of its rows are in repeated
  profiles (`docs/unit-of-observation.md`). If rows cluster by user, the intervals are too narrow.
- **Half of the champion's deciles abstain for too few control conversions** (section 8.1).
  Criteo's control arm is 15%, and conversions are rare.
- **K4, K5 and K9 are not reported:** the negative control is not merged (#119, changes requested), the replay was cut,
  and no load test was run.
- **K1's pre-registration cannot be shown from the history.** The primary k is in ADR 0008, but
  that record was committed together with the first result (#135).
