# 0009 – T70 locked test split: opening procedure

Status: proposed. Becomes accepted when Mahmoud (witness) approves the pull request. It must be
accepted **and merged to `main`** before the split is opened.
Date: 2026-11-30
Deciders: Ali (owner, T70), Mahmoud (witness, partner)
Task: T70, issue #82. Planned execution: Tue 2026-12-01.

## Context

The specification (Leakage and Validity Audit, Milestone 6) says the test split is locked and
touched exactly once, at champion confirmation, and that the rule is written down **before** it is
opened. This record is that rule.

`LockedTestSplit.open()` (`src/netlift/data/contracts.py`, interface 1) refuses a second call, but
its `_opened_for` state lives in memory. A second process, a restart after a crash, or another
member's script starts with a fresh object and can open the split again. `docs/design/interfaces.md`
leaves the persistent marker to T70. This record defines it.

K1, K2 and K3 are confirmed here on the locked split. Their definitions are not changed by this
record: they are those of `config/kpis.yaml` and of the code at the freeze tag (below).

## Decision

### 1. Scope of "once"

- **One opening per (dataset, seed).** The split does not depend on the target, so the conversion
  view and the visit view of the Criteo test split are the same rows. Both views are released in
  the **same act**, under **one marker**. Opening the visit view later would be a second opening.
- **Criteo only.** The Hillstrom test split stays locked at T70. Hillstrom K1 sensitivity is
  reported from the validation split (T44). Opening Hillstrom's split would be a separate act with
  its own marker and its own record; nothing here authorises it.
- **Synthetic data is exempt.** The marker applies to `criteo` and `hillstrom`. The synthetic
  fixture is opened freely by tests.

### 2. The persistent marker

| Item | Rule |
|---|---|
| File | `reports/t70/test-split-opened.json`. Must not be git-ignored (checked in pre-flight with `git check-ignore`). |
| Creation | `os.open(path, os.O_CREAT \| os.O_EXCL \| os.O_WRONLY)`: atomic, fails if the file exists, behaves the same on Windows and Linux. Not `fcntl` (advisory, not persistent, not on Windows). |
| Order | **The marker is written and fsynced before any row is released.** If `open()` then fails, the split counts as opened. This fails in the safe direction. |
| Second attempt | `FileExistsError` becomes `ContractError` naming the existing marker and its time. Nothing is released. |
| Content | schema version, dataset, seed, split `test`, target views, `row_ids` SHA-256 and row count (from `LockedTestSplit.row_ids`, readable without opening), reason, issue #82, operator, witness, freeze tag, git commit, hostname, pid, UTC time. |
| Remote check | Before acquiring, the script runs `git fetch origin` and refuses if the marker exists on `origin/main`. After the result is recorded, the marker is committed and pushed, so every clone sees it. |
| Audit mirror | The T70 MLflow run carries the tags `t70_split_opened=true` and `t70_marker_sha256=<hash>`. MLflow is local SQLite and deletable, so it is a mirror, never the lock. |
| Module | `src/netlift/evaluation/lock_marker.py`. The frozen interface is **not** changed: `LockedTestSplit` is untouched, so no interface-1 change record is needed. |

```python
fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)  # atomic
with os.fdopen(fd, "w", encoding="utf-8") as handle:
    json.dump(payload, handle, indent=2, sort_keys=True)
    handle.flush()
    os.fsync(handle.fileno())
```

The only caller of `LockedTestSplit.open()` on real data is `scripts/t70_open_and_confirm.py`. A test
enforces this (pre-condition P3).

### 3. Pre-conditions

All must hold. The pre-flight script checks the programmatic ones and prints a pass/fail list.

| # | Pre-condition |
|---|---|
| P1 | This record is merged to `main` with Mahmoud's approval. It is not edited afterwards except by a new record. |
| P2 | CI green on the `main` commit to be tagged: `ruff check .`, `ruff format --check .`, `mypy src scripts`, `pytest -q`, `scripts/verify_environment.py`. |
| P3 | These tests exist and pass: marker atomicity and a two-process race where exactly one wins; the marker refuses `synthetic`; a source scan shows only the T70 script calls `.open(` on a real-data locked split; scoring and allocation receive a frame without the outcome column; Qini against the hand-computed fixture; `paired_difference` refusals; behavioural and invariance tests (T65). |
| P4 | **K1 code frozen.** Tag `t70-freeze` on a clean `main` commit. After the tag, no change to `src/netlift/evaluation/`, `src/netlift/decision/`, `src/netlift/models/`, `config/` or `scripts/t70_*`. Any change means a new tag and a restart of P2–P11. |
| P5 | The champion is registered in MLflow (T57) and was selected by out-of-fold Qini inside the training split's cross-validation. The validation split was never used for selection. The champion–challenger table is final. |
| P6 | The primary `k`, the cost `c`, the margin `m`, `n_resamples` (at least 1,000), the confidence level and the bootstrap seed are in `config/`. The primary `k` is also in the T44 decision record, dated before T44's first run. None is chosen or changed after this point. |
| P7 | **K4 negative control re-run** on the training and validation splits (full pipeline, permuted treatment, same seed rules). The 95% interval of the measured uplift contains zero. If not, **do not open**: there is a bug or a leak, and the one opening must not be spent on it. |
| P8 | **Rehearsal.** `scripts/t70_open_and_confirm.py --rehearsal` runs end to end on the **validation** split with the same code, the same `n_resamples` and the same models. It records wall time and peak memory. Its output supports no claim and is not used to change anything. |
| P9 | Single machine, single process, logs to a file, enough disk for `reports/t70/`, a time window that covers the rehearsal's wall time with margin. |
| P10 | Mahmoud is present live (Discord screen share) for the whole act. Ali and Mahmoud read the freeze record aloud and confirm the marker is absent. |
| P11 | Marker absent locally and on `origin/main`. No MLflow run holds a Criteo result with `split_name == "test"`. |

**Freeze record.** `reports/t70/freeze.json`, committed with the tag, holds: git commit and tag; the
champion's MLflow URI, version and run id; the URI of every challenger and baseline (random,
blanket, response model, T-, X-learner, uplift forest, neural estimator if built); dataset, seed and
target views; the `row_ids` SHA-256 and row count of the test split; primary `k` and the uplift@k
strategy; `c`, `m`; `n_resamples`, confidence level, bootstrap seed; the list of sensitivity `k`
values from T44; the SHA-256 of `requirements.txt` and of every file in `config/`; library versions
(scikit-uplift as pinned).

### 4. Steps to open the split once

Run by Ali, with Mahmoud watching. The script performs steps 1–9 in this order and stops at the
first failure.

1. **Read-only checks.** `HEAD == t70-freeze`, working tree clean, freeze-record hashes match,
   `git fetch origin`, marker absent locally and on `origin/main`, no test-split MLflow runs for Criteo.
2. **Load everything that can fail, before burning anything.** Every frozen model by URI, with
   version and hash checked. Train and validation matrices. The `LockedTestSplit` wrapper (rows still
   locked). Its `row_ids` hash must equal the freeze record. A failure here leaves the split unopened.
3. **Acquire the marker** (section 2). This is the burn point.
4. **Open.** `.open("T70 champion confirmation, #82, freeze <sha>")` for the conversion view and the
   visit view, in the same process, immediately after step 3.
5. **Score outcome-blind.** Every frozen model scores `X` only. **Before any metric is computed**,
   write `reports/t70/test-inputs.npz` (row ids, `t`, `y`, every model's score) and its SHA-256.
6. **Evaluate** from that file (section 5).
7. **Write the result files**, write-once (`O_EXCL`): `reports/t70/locked-test-result.json` and
   `.md`. Log the MLflow run with `split_name="test"` and the audit tags.
8. **Commit and push** `reports/t70/` (marker, inputs manifest, results) on branch `t70-result`.
   Open a pull request. CI must pass.
9. **Witness sign-off.** Mahmoud confirms on #82: marker commit, SHA-256 of the marker, inputs and
   result, and the MLflow run id. Mahmoud checks that the record is complete. He does not re-derive the numbers.

### 5. Evaluation steps (K1, K2, K3)

Primary target is `conversion`, the headline outcome. Every number carries a 95% bootstrap
percentile interval resampled **within treatment arms**, at least 1,000 resamples, on the **same
resamples for every model** (`within_arm_bootstrap_indices`; fingerprints checked by
`paired_difference`). Library: scikit-uplift, the source of truth per ADR 0001. Library, version and
settings are named beside every figure. No accuracy, F1, precision, recall or ROC–AUC is reported
for an uplift model.

- **K2: Qini coefficient and AUUC.** Computed for the champion, then for every other frozen model.
  Success condition: the champion's interval lies **entirely above zero**. An interval that contains
  zero, or lies below it, is reported as it is.
- **K1: incremental conversions versus the response model.** Uplift policy (champion scores) against
  the response-model policy at the **same primary `k`**, each ranked by its own score, no
  suppression, no abstention. Incremental effect is the treated rate minus the control rate within
  each policy's selected customers, by recorded arm. Reported: the paired difference (uplift minus
  response) with its interval, plus random contact at the same `k` and blanket contact at `k = N`
  as references. Success condition: the interval of the difference excludes zero in favour of the
  uplift policy. An interval containing zero is a reportable finding.
- **K3: incremental profit per unit of spend.** From the K1 replay with `c` and `m` from the freeze
  record, with an interval, and with `c` and `m` stated on the same line as the figure. It is an
  estimate under assumed inputs on held-out experimental data, not realised money.
- **Sensitivity (reported, never promoted to headline).** The `visit` target; the other `k` values
  frozen from T44.
- **Champion versus every challenger.** Paired Qini differences with intervals. **The champion
  stays the champion whatever this shows.** A challenger scoring higher on test is reported, not
  adopted: selecting on the test split is exactly what the lock exists to prevent.

No numeric target is set for any of these. The success conditions are structural.

### 6. The result is recorded once and never revisited

After step 7:

- `reports/t70/locked-test-result.*` is the **only** source for these numbers in the final report
  (T69), the presentation (T74) and the README. Figures are copied by script, not by hand.
- **Not allowed, ever:** scoring or evaluating the test rows a second time; changing `k`, models,
  seeds, `n_resamples`, metric or library; "re-running to check"; adding or dropping rows; using
  the test result to choose, tune, re-rank or re-select anything; softening a result because it is
  unfavourable. A null or negative result is reported as a finding.
- **Allowed:** reading and presenting the record; fixing prose and formatting; **errata**, appended
  below the record, dated and signed, which never alter a number.
- If a defect is later found in the evaluation code, it is disclosed as an erratum and in the final
  report. The number is **not** recomputed, because the split is spent.

### 7. Failure handling

| When it fails | What happens |
|---|---|
| Before step 3 (checks, loading) | Nothing is burnt. Fix and re-run. A code change means a new tag and a restart of P2–P11. |
| After step 3, before `test-inputs.npz` exists | The split counts as opened. It is **not** reopened. The incident is written up on #82. The final report states that T70 confirmation was not completed and presents the T44 validation result as the final K1–K3, labelled as validation. |
| After `test-inputs.npz` exists, before the result file | Recompute **from that file only**: same tag, same seed, no code change, Mahmoud present, logged. This is not a second opening. |
| After the result file exists | No re-run of any kind (section 6). |

## Consequences

**Benefits.** The "opened once" rule survives a restart, a second process and a second clone that has
fetched. The act is witnessed, and the evaluation inputs are persisted before any metric, so a late
crash does not cost the result.

**What this does not protect against.** A person who deletes the marker file, or who edits code
after the tag. Git history, the marker's recorded commit and the freeze hashes make either
detectable, but not impossible. A direct `.open()` call elsewhere is caught by the source-scan test
and by review, not by the type system. The final report states these limits.

**Alternatives rejected.**
- *An MLflow tag alone.* Local SQLite, deletable, not shared between machines. Kept as a mirror.
- *`fcntl` or an advisory lock.* Not persistent, and not available on Windows.
- *Making `LockedTestSplit.open()` check the marker.* Stronger, but it changes frozen interface 1
  and needs a record approved by Aliaa and every consumer. Not needed for one opening. Worth a
  follow-up record if the team wants the guarantee in the type.
- *A git tag as the lock.* Needs the network at the burn point.

## What would change this decision

- Hillstrom's locked split needing confirmation as well: a separate record and a separate marker.
- Aliaa and the consumers agreeing to move the marker into `LockedTestSplit.open()`.
- Any change to K1, K2 or K3 definitions in `config/kpis.yaml` before the freeze tag.

## Execution log (append-only, filled at execution)

| Field | Value |
|---|---|
| Date and time (UTC) | |
| Operator / witness | Ali / Mahmoud |
| Freeze commit and tag | |
| Marker SHA-256 | |
| `test-inputs.npz` SHA-256 | |
| Result file SHA-256 | |
| MLflow run id | |
| Pull request | |
| Incidents | |
