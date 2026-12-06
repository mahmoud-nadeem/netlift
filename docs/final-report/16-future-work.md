# 16. Future work

Owner: Mahmoud Nadeem. Drafted by Mahmoud, reviewed by the owner.

**First: re-run the model selection with cross-validation on the full training split.** On
validation the champion ranks below every challenger (section 7.2); the most likely cause is the
search protocol, a 10% subsample with three folds (section 6.4). A selection on the full
8,387,755 training rows, with the same rule fixed in advance, would show whether the forest's
out-of-fold lead survives. It needs a larger compute budget than this semester's.

Items cut from this semester, each with where it was decided:

| Item | Why it is future work | Decided |
|---|---|---|
| Multi-treatment uplift on Hillstrom's two arms | Each comparison here has one treatment | Cut 13 Oct (specification §49) |
| Revenue (continuous-outcome) uplift on `spend` | The targets are visit and conversion | Cut 13 Oct (§49) |
| Causal forest with interval estimates | The forest here is causalml's uplift forest; intervals come from the bootstrap | Cut 13 Oct (§49) |
| Neural estimator (T63) | Cut in the M5 replan | 20 Nov (#121) |
| Azure deployment | M5 and the final presentation run on Docker Compose | 28 Nov |
| Scoring log (T60) | Cut from the M5 plan; Aliaa's #142 (merged 4 Dec) adds the models and the logging function, not yet wired into the API | 28 Nov |
| Replay simulator and SHAP (T61) | `/policy/simulate` stays a labelled mock, `top_drivers` stays empty, and K5 is not measured | 28 Nov |
| Choosing which offer each customer gets, and the cheapest offer that still converts | Needs several offers in one experiment | 28 Nov |
| Swapping the search's T- and X-learner copy for #117's classes | Every T57 number and the champion were produced with the copy | 29 Nov (ADR 0006) |
| A profile-grouped sensitivity check for Criteo's repeated profiles | Proposed in T17; no result yet | `docs/unit-of-observation.md` |
| The locked-test confirmation (T70), if it does not run this semester | The champion would remain confirmed on validation only | Section 7.5 |
