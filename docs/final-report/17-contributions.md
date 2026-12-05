# 17. Individual contributions

Owner: each member, for their own paragraph. Drafted by Mahmoud from the merged pull requests
(`gh pr list --state merged`, as of 4 Dec 2026), reviewed by each member. Mohammed and Mazen confirmed
their paragraphs on 4 Dec 2026; the other paragraphs await their owners.

**Aliaa Gomaa (data engineering and experiment validity).**
- Merged work:
  - the data download with checksum verification (#12, #34);
  - the verification of the dataset figures against the downloaded files (T16, #24);
  - the unit-of-observation analysis (T17, #25);
  - the experiments-and-data literature piece (T25, #96);
  - the non-functional requirements (T34, #99);
  - the data pipeline with schema checks and the joint stratified split (T37, #103);
  - the ERD and schema (T48, #109);
  - the randomization integrity check (T40, #105);
  - the configuration validation, logging setup and CI leakage audit (T58, #132);
  - the score-logging models (T60, #142);
  - the data validation tests, dataset cards and data dictionaries (T66, #144).
- **A technical decision:** the split is stratified jointly on (treatment, conversion), 60/20/20
  with seed 42, so the split never depends on the target being modelled (#103).

**Mohammed Sherif (uplift modelling core and the dashboard).**
- Merged work:
  - the causal glossary (#10) and the uplift-library decision (#28);
  - the stakeholder analysis (#97);
  - the meta-learner literature piece (T26, #91);
  - the T38 baselines (#106);
  - the tuned response-model baselines (#115);
  - the S-, T- and X-learners and the class-transformation comparison (T56, #117);
  - the data flow diagrams and wireframes (#116);
  - the Streamlit dashboard (T62, #127);
  - the tie-aware uplift@k at the remaining call sites (#137);
  - the architecture clarification (#141);
  - the methods and dashboard sections of this report (#128, #129).
- His reviews found the stale cache in #122, the stale-score and stale-report gaps in #131, and
  the strategy check and the ADR 0007 wording in #130 (section 19). His #140 brings K1 to the
  tie-aware result.
- **A technical decision:** the response baseline for K1 was tuned on out-of-fold log loss over
  treated training rows only, so the baseline is a fair, tuned competitor (#115, ADR 0005).

**Ali Alaa (evaluation, statistics and the decision layer).**
- Merged work:
  - the KPI definitions (T7, #7);
  - the data exploration (T20, #33);
  - the user stories (T32, #93);
  - the evaluation literature piece (T28, #110);
  - the evaluation harness with bootstrap intervals and hand-computed tests (T39, #111);
  - the use cases (T46, #118);
  - the K1 comparison and its protocol, ADR 0008 (T44, #135).
- The T70 opening procedure (#136) is folded into ADR 0010, merged with #146 on 5 Dec.
- Not merged at 20:15 on 5 Dec: the negative control (T43, #119, changes requested). His reviews of #27 corrected the specification's
  Section 6 (section 19).
- **A technical decision:** every metric comes from scikit-uplift and is bootstrapped within
  treatment arms through the frozen `within_arm_bootstrap_indices`, with the library's settings
  recorded on each result (#111).

**Mazen Mahmoud (MLOps, backend and deployment).**
- Merged work:
  - the repository skeleton (#6);
  - the CI workflow (T15, #30, #31);
  - the risk register (T8, #11, #90);
  - the functional requirements (#100);
  - the mocked FastAPI service and API contract (T45, #112);
  - the architecture document (T47, #114);
  - the PSI input-feature drift monitor (T64, #143).
- His reviews of #127, #131 and #139 asked for input validation, a deployment test record and
  parameter checks.
- **A technical decision:** CI runs the same five checks on every pull request (lint, format,
  types, tests and the environment check), on Python 3.12, and `main` accepts nothing without them
  (#30).

**Mahmoud Nadeem (team leader; advanced models and experiment tracking).**
- Merged work:
  - the development environment and plan (#9, #89, #94, #102, #121);
  - the MLflow tracking wrapper and server (#26, T41 #104);
  - the frozen interfaces (T36, #92);
  - the replay-as-offline-jobs decision (ADR 0002, #95);
  - the specification's Section 6 correction (#27);
  - the test plan (T51, #120);
  - the problem statement and behaviour diagrams (T50, #108);
  - the report outline (T69, #126);
  - the tie-aware uplift@k (ADR 0007, #130);
  - the uplift forest and the Optuna search with the champion–challenger table (T57, #122);
  - the M4 index (T53, #125);
  - the scoring service, the decision layer and Docker Compose (T55/T59, #131);
  - the README (T67, #133);
  - the website, its input checks and the planner's cost accounting (T77, #139);
  - the T70 record and opening script, ADR 0010 (#146);
  - the trees literature piece (T27, #124).
- Not merged at 20:15 on 5 Dec: the notebook fix (#148, awaiting review).
- **A technical decision:** every model family is tuned on out-of-fold Qini inside the training
  split with the same budget of 30 trials, and the search refuses any split but `train`, so the
  validation numbers stay honest (ADR 0006, #122).
