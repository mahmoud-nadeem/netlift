# T71 — Bug log and resolution record

**Issue:** [#83](https://github.com/mahmoud-nadeem/netlift/issues/83) · **Owner:** Mazen · **Partners:** all · **Milestone:** M6

## 1. Scope and baseline

This log records defects and verification blockers found from repository code, automated-test evidence and linked GitHub discussions. A scope cut or an unimplemented requirement is not automatically classified as a software bug; accepted limitations are listed separately.

Baseline: `main` commit `a95603f7ff34124b16769f40a4b70736d0946b48`, dated 5 December 2026. CI [run #335](https://github.com/mahmoud-nadeem/netlift/actions/runs/47522274101) passed Ruff, formatting, Mypy, 753 pytest tests and all 29 environment checks. Pytest reported 5,277 warnings; the run did not fail. Warning sources have not been triaged in this log.

## 2. Open defects and verification blockers

| ID | Severity | Area | Reproduction / evidence | Expected behavior | Actual behavior | Status / resolution |
|---|---|---|---|---|---|---|
| BUG-002 | Critical for T70 | Locked test split can be reopened by a new process | `LockedTestSplit.open(reason)` tracks `_opened_for` in memory. A new process constructs a fresh object without knowledge of the previous process's open. This is explicitly raised in [issue #82 comment](https://github.com/mahmoud-nadeem/netlift/issues/82#issuecomment-6271972035). | The locked split can be opened only once across processes, using an immutable dataset/split identity and a persistent guard. | The existing guard prevents a second open on the same in-memory object but does not persist the opened state across process restarts. | **Open; blocks T70 acceptance.** Add an atomic durable marker (for example, a file or MLflow tag keyed by dataset fingerprint and seed), check it before reading test rows, and write it so competing processes cannot both claim the split. Document marker location, responsible operator and witness preflight. Do not open the test split until the procedure and guard are merged. |

## 3. Resolved defects

| ID | Area | Defect / observed edge case | Fix and regression evidence | Resolution status |
|---|---|---|---|---|
| BUG-001 | Streamlit Campaign Planner demo → live champion | On baseline `a95603f`, `DEMO_CSV` supplied only `f0` and `f3`, while the champion manifest required `f0`–`f11`; the live champion rejected the demo input. | [PR #147](https://github.com/mahmoud-nadeem/netlift/pull/147) merged as `1250ec7ff6e352bef4a89dc2310d0b5aba45c1ea`. It adds all twelve feature columns and `test_demo_batch_contains_all_champion_features`. The PR description reports all four demo rows scored locally with the exported champion and a downloaded CSV with `is_mock=false` for all four rows. Post-merge [CI #339](https://github.com/mahmoud-nadeem/netlift/actions/runs/47548084762) passed: 754 tests, Ruff, formatting, Mypy and 29/29 environment checks. | **Resolved on main.** Keep demo profiles labelled synthetic; all-zero defaults are not evidence of representative customer profiles. |
| BUG-003 | T64 input-feature PSI reference profile | Reference-profile serialization needed to preserve bin assignments at extreme quantile boundaries, highly skewed low-value profiles and float32 CSV round trips. | Merged [PR #143](https://github.com/mahmoud-nadeem/netlift/pull/143) hardens reference-profile serialization. Regression tests include `test_saved_reference_round_trips_when_quantile_edge_equals_extreme`, `test_eleven_value_skewed_feature_profile_round_trips_and_detects_shift`, `test_float32_reference_csv_round_trip_preserves_bin_assignments`, and rejection of an old profile schema with rebuild guidance. The merged commit is contained in baseline `a95603f`; CI #335 passed. | **Resolved on main.** Keep these regressions in CI. |

A defect is resolved only when the fix is present on `main` and a regression check passes on a commit containing that fix. An open PR or a locally successful run is not a resolution.

## 4. Accepted limitations and deferred work (not bugs)

| Item | Current behavior / evidence | Treatment |
|---|---|---|
| Recorded replay and SHAP (T61) | Cut from M5 on 28 November in `docs/project-plan.md`. `/policy/simulate` returns deterministic synthetic policy results; dashboard labels them as mock. | Deferred to future work. Never present mock results as measured campaign effects. |
| Fixed-target allocation | Policy contract/ADR 0009 says fixed-target mode is not part of M5. Current decision modes are fixed budget, profit maximising and suppression only. | Deferred; not an accidental runtime failure. |
| Score drift and live data-quality API integration | T64 implements on-demand input-feature PSI from saved training reference profiles. Merged PR #143 explicitly excludes score drift, API/dashboard integration and automated retraining. | Partial requirement coverage; record only input-feature PSI as delivered for this semester. |
| Detailed model evidence / SHAP | Model Evidence shows available model version/metrics and explicitly reports Qini curves, calibration, decile evidence, SHAP, negative-control results and model comparisons as unavailable. | Incomplete deliverable; do not mark FR-20 complete. |
| Performance/load testing (NFR-02) | No p95 single-score or one-million-row batch measurement with named hardware was found in the inspected baseline evidence. | Verification gap; collect and record measurements. |
| T70 persistent marker | In-memory locked-split guard is insufficient across processes. | **Not accepted as a harmless limitation.** Remains BUG-002 and blocks the locked-test acceptance. |
| Demo feature representativeness | Merged PR #147 fills otherwise-unavailable demo feature columns with zeros. This satisfies the champion's input-column contract, but does not prove the synthetic profiles are representative of Criteo training data. The PR author acknowledges that more realistic synthetic profiles would make targeting decisions easier to explain. | Follow-up quality risk, not a remaining schema defect. Keep the records and export clearly labelled as synthetic/demo; consider named representative profiles for a future demo-quality improvement. |

## 5. Resolution and maintenance procedure

1. **BUG-001:** resolved on `main` by PR #147 / merge commit `1250ec7ff6e352bef4a89dc2310d0b5aba45c1ea`; the PR records the live-champion smoke test and CSV check, and CI #339 passed. Keep demo records clearly labelled as synthetic; the all-zero feature fill is not evidence of representative customer profiles.
2. **BUG-002:** do not open the locked test split until the persistent marker and written T70 procedure are merged. The procedure must identify marker storage/key, dataset fingerprint, split seed, preflight operator, witness and exact commit/config identity.
3. **BUG-003:** preserve the regression tests. Any future PSI binning/profile-format change must keep extreme-edge and float32 round-trip regressions green.
4. When a defect is fixed, update its row with the fixing PR, merge commit, named regression test and passing workflow run. Keep resolved rows in the log for audit history; do not delete them.
5. If a finding is a deliberate scope cut rather than a code defect, add it to the accepted-limitations table and link the project-plan decision instead of assigning it a bug ID.

## 6. Bug-log entry template

| ID | Severity | Area | Reproduction steps / input | Expected | Actual | Evidence | Owner | Fix PR / commit | Regression test | Status |
|---|---|---|---|---|---|---|---|---|---|---|
| BUG-NNN | `<Critical/High/Medium/Low>` | `<module>` | `<steps>` | `<expected>` | `<actual>` | `<link>` | `<owner>` | `<PR/sha>` | `<test name>` | `<Open/Fixed/Verified/Deferred>` |
