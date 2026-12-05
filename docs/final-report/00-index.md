# NetLift: final report (M6)

**A Causal Decision System for Incremental Profit Optimization.** DEPI graduation project,
Microsoft Machine Learning Engineer track, team NHA-5-174.

**Status: draft of 4 Dec 2026, under review by the section owners.** At the 4 Dec 16:00 deadline,
Mohammed had confirmed sections 5 and 11 and his paragraph in 17; Aliaa, Ali and Mazen had not
reviewed yet. Every result is on the
validation split and preliminary. The locked test split has not been opened; T70 is planned for
Sun 6 Dec 2026 (section 7.5).

Rules for every section (`docs/final-report-outline.md`):
- every number is named next to the `reports/` file and script that produced it;
- every metric has its 95% interval, from a bootstrap resampled within treatment arms;
- validation numbers are labelled validation;
- the claims are in the measured form.

## Sections

| # | Section | Owner |
|---|---|---|
| 1 | [Summary](01-summary.md) | Mahmoud |
| 2 | [Problem statement and objectives](02-problem-and-objectives.md) | Mahmoud |
| 3 | [Related work](03-related-work.md) | Mahmoud (assembles) |
| 4 | [Data](04-data.md) | Aliaa |
| 5 | [Methods: baselines and meta-learners](05-methods-baselines-and-meta-learners.md) | Mohammed |
| 6 | [Methods: uplift forest and tuning](06-methods-uplift-forest-and-tuning.md) | Mahmoud |
| 7 | [Evaluation and results](07-evaluation-and-results.md) | Ali |
| 8 | [Decision layer and simulated replay](08-decision-layer.md) | Ali |
| 9 | [Error analysis and behavioural tests](09-error-analysis.md) | Ali |
| 10 | [System](10-system.md), including the technical documentation | Mazen |
| 11 | [Dashboard](11-dashboard.md) | Mohammed |
| 12 | [Testing and CI](12-testing-and-ci.md) | Mazen; Aliaa (data validation tests) |
| 13 | [Reproducibility](13-reproducibility.md) | Mahmoud |
| 14 | [Limitations](14-limitations.md) | Mahmoud |
| 15 | [Ethics and privacy](15-ethics-and-privacy.md) | Aliaa |
| 16 | [Future work](16-future-work.md) | Mahmoud |
| 17 | [Individual contributions](17-contributions.md) | each member |
| 18 | [Testing: test plan, test cases, automated tests](18-testing.md), with the generated [test inventory](test-inventory.md) | Mazen |
| 19 | [Bug reports](19-bug-reports.md) | Mahmoud, with each fix's author |
| 20 | [User manual](20-user-manual.md) | Mahmoud |

## Where each DEPI M6 requirement is

| DEPI asks for | Where |
|---|---|
| Test plan and test cases | Section 18; `docs/design/test-plan.md` |
| Automated tests | Section 18 and [`test-inventory.md`](test-inventory.md); the five CI gates (section 12) |
| Bug reports (issues found and their resolutions) | Section 19 |
| User manual | Section 20 |
| Technical documentation: architecture, database schema, API documentation | Section 10.1: `docs/design/architecture.md`, `docs/design/data-model.md`, `docs/design/api-contract.md` |
| Presentation and infographic | Separate deliverables (T74; the infographic of 1 Dec) |
