# 9. Error analysis and behavioural tests

Owner: Ali Alaa. Drafted by Mahmoud, reviewed by the owner.

The specification asks for a segment audit (§29) and behavioural tests that check the model
behaves like an effect estimator (§30). T65 owns both. It moved to M6 on 28 Nov with a due date of
Thu 3 Dec and **has no merged work yet**. This section states what exists and what does not.

## 9.1 Segment audit (§29)

| Item the specification asks for | Status |
|---|---|
| Decile table of predicted against measured uplift | The measured side exists: the champion's validation decile table, with uplift, interval and control counts per decile (section 8.1, #131). The predicted-against-measured comparison is not computed. |
| Uplift calibration plot | Not produced. |
| Negative-uplift segment profile | No decile has an interval below zero on validation (section 8.1), so there is no sleeping-dog segment to profile. Criteo's features are anonymised, so any profile could only name f0–f11. |
| "Where the model fails", with a hypothesis per segment | Section 6.4 states the one failure measured: the forest ranks below every challenger on validation, with two hypotheses. |

## 9.2 Behavioural and invariance tests (§30)

| Test | Status |
|---|---|
| Permuted treatment gives zero uplift ("the primary invariant") | The K4 negative control, #119, open with changes requested at 20:15 on 5 Dec; its result is not reported (section 7.4). |
| Rank stability under reseeding | Not tested. |
| Uplift ordering differs from response ordering | Not tested as such. The K1 comparison (#135) and the class-transformation demonstration (section 5.3) measure the two policies side by side. |
| Monotone budget response | Not tested on the models. The planner's tests check that the budget limits the expected total cost (`tests/test_decision_costs.py`, #139). |
| Subgroup sanity on Hillstrom (Mens arm, mens-purchase history) | Not tested. |

The specification treats these as checks that the model is an effect estimator. Until T65 lands,
that rests on the out-of-fold objective, the within-arm bootstrap, and the negative control once
#119 merges.
