# 2. Problem statement and objectives

Owner: Mahmoud Nadeem. Drafted by Mahmoud, reviewed by the owner.

From `docs/design/behaviour.md`, sections 1 and 2 (T50, #108).

## 2.1 Problem statement

A response model ranks customers by how likely they are to convert. It "cannot tell a customer who
converts *because* of the contact (a persuadable) from one who would have converted anyway (a sure
thing)", and it cannot see the customers the contact pushes away (sleeping dogs). NetLift
estimates the effect of being assigned to contact, τ(x) = E[Y(1) − Y(0) | X = x], where the
treatment is the randomized assignment. Criteo's `exposure` column is post-treatment and is never
the treatment. The output is a contact decision under a budget, a cost per contact and a margin,
measured in a simulated replay over held-out experimental data. It is not a live campaign.

## 2.2 Objectives and the KPIs that measure them

The KPIs are defined in `config/kpis.yaml` (specification §46). Their results are in section 7.

| # | Objective | KPI |
|---|---|---|
| 1 | More incremental conversions than response-model targeting at the same contact count, with a 95% interval; validation until T70, the locked test split at T70 | K1 (primary) |
| 2 | Rank customers better than random: Qini and AUUC, bootstrapped within arms | K2 |
| 3 | Incremental profit per unit of spend, with cost and margin stated on the same line | K3 |
| 4 | A permuted-treatment negative control whose effect vanishes | K4 |
| 5 | Predicted against measured effect per decile | K5 |
| 6 | The data behaves as a randomized experiment | K6 |
| 7 | Post-treatment columns kept out of every model matrix, enforced in CI | K7 |
| 8 | Every headline number reproducible from configuration plus a commit | K8 |
| 9 | Single and batch scoring within the latency targets | K9 |
| 10 | CI green on every merge, and every DEPI artefact current | K10, K11 |

K1's success condition is structural: the 95% interval of the difference (uplift minus response)
lies entirely above zero. An interval containing zero is "a reportable finding, not a failed
project" (`config/kpis.yaml`).
