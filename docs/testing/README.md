# NetLift testing records

**Task:** T71 · **Issue:** [#83](https://github.com/mahmoud-nadeem/netlift/issues/83) · **Owner:** Mazen · **Partners:** all · **Milestone:** M6

This folder is the execution record for the M6 testing deliverable.

- [Test-case register](test-cases.md) — 53 functional requirements and 8 non-functional requirements, each with a scenario, input, expected result, actual result, status and evidence.
- [Bug log](bug-log.md) — defects, reproduction information, expected/actual behavior, proposed fixes, verified resolutions and accepted scope limitations.

The [design test plan](../design/test-plan.md) remains the test strategy and coverage-ownership document. This folder is the execution record; it does not replace the design plan.

## Baseline and evidence rules

The requirement-level assessment below uses `main` commit `a95603f7ff34124b16769f40a4b70736d0946b48` (5 December 2026) as its immutable evidence baseline. GitHub Actions [run #335](https://github.com/mahmoud-nadeem/netlift/actions/runs/47522274101) passed the CI workflow on that commit.

**Post-baseline update (5 December 2026):** [PR #147](https://github.com/mahmoud-nadeem/netlift/pull/147) merged as `1250ec7ff6e352bef4a89dc2310d0b5aba45c1ea`. It fixes the Campaign Planner demo's champion-feature schema and adds a schema regression test. The PR description reports a local live-champion run for all four demo rows and a downloaded CSV with `is_mock=false` on each row. Post-merge [CI run #339](https://github.com/mahmoud-nadeem/netlift/actions/runs/47548084762) passed on the merge commit: Ruff lint, Ruff format and Mypy passed; Pytest reported 754 passed and 5,277 warnings in 59.61 seconds; environment verification passed all 29 checks. BUG-001 is therefore resolved on `main`. The 61 requirement statuses remain a snapshot of `a95603f`; do not interpret them as a complete retest of the newer merge commit. See the update in `test-cases.md` and `bug-log.md`.

A green CI run does not mean every requirement is accepted. Tests in CI use synthetic fixtures; they do not read `data/raw/` and they do not open the locked test split. Requirements that depend on a live champion, a visual review, full recorded replay, real-data evaluation or a performance measurement remain partial, mocked, blocked or not run until their own evidence is recorded.

When updating a result, record all of the following:

1. Commit SHA and branch.
2. Exact command, workflow URL or manual procedure.
3. Input fixture/data version, split and seed where relevant.
4. Expected and actual result, including numerical output and confidence interval where relevant.
5. Test name, issue/PR and artifact or screenshot reference.
6. Tester and execution date.

Do not mark a requirement `PASS` from a local run alone when the repository's Definition of Done requires a merged change and green CI. Do not open the locked test split to fill gaps in this document. T70's one-time opening procedure and persistent marker must be completed first.

## Status vocabulary

| Status | Meaning |
|---|---|
| `PASS` | Requirement-level automated verification is present on the recorded baseline and passed. This does not imply unrelated manual acceptance. |
| `PARTIAL` | Some components or invariants are tested, but at least one requirement sub-condition or acceptance step is missing. |
| `MOCK ONLY` | The user-facing/API path exists but its result is synthetic, illustrative or mock-backed rather than a measured system result. |
| `NOT RUN` | No implementation or execution evidence for the requirement was found in the recorded snapshot. |
| `DEFERRED` | The project plan explicitly cut or moved the behavior out of this semester's scope. |
| `BLOCKED` | Verification depends on an unresolved precondition or safety gate. |

`PARTIAL`, `MOCK ONLY`, `NOT RUN`, `DEFERRED` and `BLOCKED` are not passing acceptance results. A defect stays open until its fix is merged to `main` and the regression check passes on a commit containing that fix.
