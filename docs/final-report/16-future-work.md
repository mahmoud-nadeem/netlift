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

### Campaign policy simulator (T61)

A campaign policy simulator was specified (Specification, Section 13) but cut from
the M5 scope on 28 November 2026 to protect the feature freeze. It was therefore not
integrated into the product: `POST /policy/simulate` still returns a labelled mock,
and the dashboard shows no measured policy comparison. After the freeze, a standalone
prototype was written outside the package (`scripts/t61_policy_simulator.py`). On the
Criteo validation split it replays four policy modes (fixed budget, profit-maximising,
fixed target, suppression-only) with the K1 T-learner scores. For each mode it reports
incremental conversions and incremental profit, `m × incremental conversions − c ×
contacts`, with 95% percentile intervals from 1,000 within-arm bootstrap resamples,
and paired differences between modes on the same resamples.

**Result, under stated assumptions.** With a cost per contact of c = 0.1166 and a
margin per conversion of m = 24.488 (assumptions from `config/t70.yaml`, not
measurements), the profit-maximising mode contacted 104,292 customers, about 3.7% of
the validation split: those whose estimated uplift exceeded c/m. Its estimated incremental
profit was $22,448 (95% CI [13,161, 32,092]), an interval entirely above zero. The fixed-budget
mode at k = 20% estimated $709 (95% CI [-9,006, 10,197]), an interval that contains zero, so
this run cannot distinguish it from no profit. The suppression-only mode, which
contacts nearly everyone, estimated a loss of about $247,733 (95% CI [-256,952, -238,271]). The
paired difference between profit-maximising and fixed-budget profit was $21,739
(95% CI [17,229, 26,470]); it excludes zero.

**What this does and does not show.** It shows that, at these assumed costs, restricting
contact to customers whose estimated uplift exceeds the break-even ratio c/m produced a
positive profit estimate, while contacting a larger or near-universal share did not.
It is one split, one seed and one cost scenario, and the interval describes sampling
uncertainty only. It does not show that uplift targeting beats the response-model
policy: K1's interval for that difference contains zero (difference −46.5 incremental
conversions, 95% CI [−150.1, 71.2]). Blanket contact was not simulated, so
suppression-only is only a rough proxy for it. The result is sensitive to c and m;
the cost scenarios in `config/t70.yaml` should be varied before drawing conclusions.

**Caveats (from the result file).**
- The intervals are computed on the validation split only; the locked test split was
  never opened and these numbers are not part of the reported KPIs (K1–K3).
- Cost and margin are user assumptions, not estimates.
- The decile table could not be built because tied scores left deciles empty, so
  recommendations are sign-of-score only, with no interval behind them, no abstention
  and no sleeping-dog guarantee.
- The intervals treat rows as independent; Criteo has no user identifier, so if rows
  cluster by user the intervals are too narrow.
- The prototype is not wired into the API or the dashboard. Integrating it behind
  `POST /policy/simulate`, sharing the replay code with the offline job (ADR 0002),
  is future work.