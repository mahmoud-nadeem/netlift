# 1. Summary

Owner: Mahmoud Nadeem. Drafted by Mahmoud, reviewed by the owner.

**The question.** A marketing contact costs money, and a usual response model spends it on
customers who would have converted anyway. NetLift asks instead *whose* conversion the contact
changes. It estimates each customer's uplift, the conditional average treatment effect of being
assigned to contact, from two public randomized experiments. It then contacts the customers the
evidence says the contact persuades, suppresses the ones it would push away, and abstains when
the evidence is too weak.

**The primary result (K1), on the validation split.** At the same budget, the top 20% of the
2,795,918 Criteo validation rows, targeting by the uplift model gave an estimated 46.5 fewer
incremental conversions than targeting by a tuned response model: **uplift minus response =
−46.5, 95% CI [−150.1, +71.2]**. The interval contains zero, so the two policies are not
distinguishable on validation, and K1's success condition is not met. *Validation* (#135,
merged 5 Dec; `reports/k1-result.json`, section 7). The locked test split is still unopened, so
no locked-test result exists; T70 is planned for Sun 6 Dec 2026 (section 7.5).

**Other measured results, validation.** The champion uplift forest's Qini is 0.158352
[0.127605, 0.189846], above zero. On validation it ranks below the T-learner, the X-learner and
the response model on all five metrics, with paired intervals that exclude zero
(`reports/t57-champion-challenger.json`). The champion rule, fixed before these numbers, stays
(section 6). Contacting pays off at the primary budget when the cost-to-margin ratio is below
q = 0.004802 [0.004093, 0.005497] incremental conversions per contact (K3, section 7).

**What was built.**
- A data pipeline with schema checks, a joint stratified split and a locked test split
  (section 4).
- An evaluation harness: scikit-uplift metrics, within-arm bootstrap intervals, paired
  differences and a tie-aware uplift@k (section 7).
- Baselines, S-, T- and X-learners and a tuned uplift forest, searched on out-of-fold Qini with an
  equal budget of 30 trials per family (sections 5 and 6).
- A decision layer with two abstention verdicts (section 8).
- A FastAPI scoring service against the exported champion, a Streamlit dashboard, a website and a
  Docker Compose deployment (sections 10 and 11).
- MLflow tracking throughout (section 13).

**What is not claimed.** Every number is an estimate on historical experimental data under
intention-to-treat assignment. None is realised money, and none comes from a live campaign
(section 14).
