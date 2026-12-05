# 3. Related work

Owner: Mahmoud Nadeem (assembles). Drafted by Mahmoud, reviewed by the owner.

Four literature pieces (T25 to T28), each written by its owner with what the source changed in
NetLift's code. The full texts are in `docs/literature-review/`.

| Task | Owner | Sources | What it changed in NetLift |
|---|---|---|---|
| T25, experiments and data (`01-experiments-and-data.md`) | Aliaa | Diemert et al. (2021); Hillstrom (2008); Angrist, Imbens and Rubin (1996) | Fixes the Criteo release (v2.1, 13,979,592 rows). Criteo's non-compliance is one-sided, and Hillstrom supports intention-to-treat only. So the MVP reports ITT, and the Wald/complier estimate is an Advanced-tier item. |
| T26, meta-learners (`02-meta-learners.md`) | Mohammed | Künzel, Sekhon, Bickel and Yu (2019); Jaśkowski and Jaroszewicz (2012); Nie and Wager (2021); Kennedy (2023) | The T- and X-learner are the MVP estimators, with the X-learner favoured for Criteo's thin control arm (85% treated). Class transformation is allowed only in its weighted form (section 5.3). The R- and DR-learner are Advanced tier. |
| T27, uplift trees and honest estimation (`03-trees-and-neural.md`, approved, not merged at 19:30 on 5 Dec, #124) | Mahmoud | Rzepakowski and Jaroszewicz (2012); Athey and Imbens (2016) | ADR 0006 searches the forest's split criterion over the paper's three (KL, ED, Chi), with normalization on. Honesty is not searched, so every forest trial is non-honest, and every interval comes from the T39 bootstrap on data the forest never saw. |
| T28, evaluation (`04-evaluation.md`) | Ali | Radcliffe (2007); Efron and Tibshirani (1993) | Defines the Qini coefficient, computed by scikit-uplift only (ADR 0001). The bootstrap resamples each arm separately (Efron and Tibshirani's two-sample scheme) and reads percentile intervals. |

Two further decisions came from the evaluation literature: uplift@k shares tied scores at the cut
by fractional weight (ADR 0007), and scikit-uplift is the single source of reported Qini, AUUC
and uplift@k (ADR 0001, `docs/decisions/0001-uplift-library.md`).
