# ADR 0010: T70, opening the locked test split once

Status: proposed. Accepted when a teammate other than the witness approves the pull request and
it is merged to `main`. It must be merged **before** the freeze tag, and the split is not opened
without it.
Date: 2026-12-04
Deciders: Ali (owner, T70; operator if present), Mahmoud (witness)
Task: T70, issue #82. Planned execution: **Sun 6 Dec 2026, 15:00 Cairo**, as soon as the
rehearsal on the frozen tag passes, and **no later than an 18:00 start** (section 3).

History: drafted by Ali as 0009 in #136 (30 Nov). Mahmoud's review of 1 Dec (points 1 to 9) and
the decisions of 4 Dec after the supervisor's review are applied here, and the record is folded
into #146 together with the code that carries it out (`scripts/t70_open_and_confirm.py`,
`src/netlift/evaluation/lock_marker.py`).

## Context

The specification (Leakage and Validity Audit, Milestone 6) says the test split is locked and
touched exactly once, at champion confirmation, and that the rule is written down **before** it is
opened. This record is that rule.

`LockedTestSplit.open()` (`src/netlift/data/contracts.py`, interface 1) refuses a second call, but
its `_opened_for` state lives in memory. A second process, a restart after a crash, or another
member's script starts with a fresh object and can open the split again. `docs/design/interfaces.md`
leaves the persistent marker to T70. This record defines it.

The KPI definitions are not changed here: they are those of `config/kpis.yaml` and of the code at
the freeze tag. Two models play different roles, and both were fixed before any Criteo result
was seen (ADR 0006):

- **The champion** is the uplift forest, `models:/netlift-criteo-conversion-champion/1` (run
  `58df7c9d73614f0dab7f253d23543a7b`), chosen by out-of-fold Qini inside the training split. It is
  the model of K2, the champion–challenger comparison and the decision layer.
- **K1's uplift model** is the T-learner (run `b2a649d9dc764345813be16ef7276dfb`), the better of
  the T- and X-learner by out-of-fold Qini under ADR 0006's K1 rule. K1 uses it on test as it did
  on validation (#135, #140), so the two answer the same question.

On validation the forest ranks below every challenger (report section 7.2). It stays the
champion: switching after seeing validation would make validation a selection set. The test split
gives every model's unbiased number because no model was chosen on it.

## Decision

### 1. Scope of "once"

- **One opening per (dataset, seed).** The split does not depend on the target, so the conversion
  and visit views of the Criteo test split are the same rows. Opening either view spends the split
  for both, under **one marker**: opening the conversion view releases the visit view too. No
  visit model is frozen, so visit sensitivity is not measured at T70, and the visit view is not
  evaluated afterwards.
- **Criteo only.** The Hillstrom test split stays locked. Hillstrom is reported from validation.
- **Synthetic data is exempt.** The marker applies to `criteo` and `hillstrom`. Tests open the
  synthetic fixture freely.

### 2. The persistent marker

| Item | Rule |
|---|---|
| File | `reports/t70/test-split-opened.json`. Must not be git-ignored (pre-flight runs `git check-ignore`). |
| Creation | `os.open(path, os.O_CREAT \| os.O_EXCL \| os.O_WRONLY)`: atomic, fails if the file exists, the same on Windows and Linux. |
| Order | **The marker is written and fsynced before any row is released.** If the opening then fails, the split counts as opened. This fails in the safe direction. |
| Second attempt | `FileExistsError` becomes `ContractError` naming the existing marker. Nothing is released. |
| Content | dataset, seed, split `test`, target views, the test `row_ids` SHA-256 and row count (readable without opening), reason, issue #82, operator, witness, freeze tag, git commit, hostname, pid, UTC time. |
| Remote check | Before acquiring, the script runs `git fetch origin` and refuses if the marker exists on `origin/main`. After the result is written, the marker is committed and pushed, so every clone sees it. |
| Module | `src/netlift/evaluation/lock_marker.py`. `LockedTestSplit` is not changed, so interface 1 needs no change record. |

The only caller of `LockedTestSplit.open()` on real data is `scripts/t70_open_and_confirm.py`. A
source-scan test enforces this.

### 3. Schedule and pre-conditions

T70 moved from Sat 5 Dec to **Sun 6 Dec 2026**, so that the final upload on Saturday is not
rushed and the single opening is not either. Cairo time:

| When | What |
|---|---|
| by Sun 11:00 | This record and #146 approved by a teammate and merged to `main`; CI green; `reports/t70/freeze.json` committed and the tag `t70-freeze` placed on that `main` commit. |
| Sun morning, after the tag | The rehearsal (P8) on the frozen tag. The complete pass, measured on validation on 5 Dec with this code, takes about 2 h 50 min at 1,000 resamples: 87 s to load and verify the models, 470 s to score, and about 9.5 s per resample to evaluate (from runs at 50 and 100 resamples). It must start by about 12:10 to finish by 15:00. |
| **Sun 15:00** | **The opening**, as soon as the rehearsal has passed and every pre-condition holds. Its pass takes about as long as the rehearsal's, so a 15:00 start ends at about 17:50. |
| **Sun 18:00 at the latest** | **The opening must start by 18:00.** If it cannot start by then, **there is no opening this semester:** the report and presentation keep the validation results and say the test split was not opened. |

Saturday's uploads (the safety upload and the final upload) go ahead with the validation results
either way; they do not wait for the opening.

All of these must hold. `t70_open_and_confirm.py preflight` checks the programmatic ones and
prints a pass/fail list.

| # | Pre-condition |
|---|---|
| P1 | This record is merged to `main`, approved by a teammate. It is not edited afterwards except by a new record. |
| P2 | CI green on the tagged `main` commit: `ruff check .`, `ruff format --check .`, `mypy src scripts dashboard`, `pytest -q`, `scripts/verify_environment.py`. |
| P3 | These tests exist and pass (`tests/test_t70.py`, `tests/test_t70_k1_formula.py`, `tests/test_profit_example.py`): the marker is written once; a two-process race has exactly one winner; the marker refuses `synthetic`; only the T70 script calls `.open(` on a real locked split; scoring receives the features only; results are written once; K1 matches #140's formula bit for bit; the frozen decile edges reproduce the validation table on the same rows. |
| P4 | **Code frozen.** Tag `t70-freeze` on a clean `main` commit. After the tag, no change to `src/netlift/evaluation/`, `src/netlift/decision/`, `src/netlift/models/`, `config/` or `scripts/t70_*`. Any change means a new tag and a restart from P2. |
| P5 | The champion is registered as `netlift-criteo-conversion-champion` version 1 and was selected by out-of-fold Qini inside the training split (ADR 0006). Validation was never used for selection. |
| P6 | `config/t70.yaml` holds the primary `k` (0.2, ADR 0008), the sensitivity `k` values, the bootstrap settings (1,000 resamples, 95%, seed 42) and the profit example's `c` and `m` with their sources (section 5). None is chosen or changed after this point. |
| P7 | **K4 comes from #119's validation result on `main`, not from this pass.** The negative control checks the pipeline, not the split: it permutes the treatment and refits the T-learner, so it needs no test rows, and running it in the pass would add a full retrain to a pass that already takes about 2 h 50 min. If #119 is merged before the freeze tag, `config/t70.yaml` records its result before the freeze (`k4`: the report, its SHA-256, the point value and the interval), and `preflight` refuses to open unless the report matches, shows those numbers, and the interval contains zero; an interval without zero means a bug or a leak, so **do not open**. The result file then points to #119's report. If #119 is not merged before the tag, K4 is not in the pass, and the result says so. |
| P8 | **Rehearsal** on the frozen tag: `t70_open_and_confirm.py rehearse` runs the whole pass on **validation**. Every model must reproduce its saved validation scores exactly, and K1 must reproduce #140 (point values and fingerprints exactly, interval bounds to a relative 1e-9, `rehearsal_check`). If K1 is not reproduced, the command still writes its report, for diagnosis, and exits with status 1: the rehearsal has failed and the split is not opened. It records wall time and peak memory. Its output supports no claim and changes nothing. |
| P9 | One machine, one process, a log file, enough memory (the 5 Dec measurement peaked at 4.25 GB) and a time window that covers the rehearsal's wall time with margin. |
| P10 | Mahmoud is present live as witness for the whole act. Operator and witness read the freeze record aloud and confirm the marker is absent. |
| P11 | The marker is absent locally and on `origin/main`. No MLflow run holds a Criteo result with `split_name == "test"`. |

**Freeze record.** `reports/t70/freeze.json`, committed before the tag, holds: the git commit; the
SHA-256 of `config/t70.yaml`, of every file in `config/` and of `requirements.txt`; the four
models (the champion by URI, version and run id; the T- and X-learner by run id, with the
search report's SHA-256 and their saved validation scores' SHA-256; the response model by run id
and bundle SHA-256); the primary and sensitivity `k` and the uplift@k strategy (`overall`, with
tied scores sharing the places at the cut by fractional weight, ADR 0007); the bootstrap settings;
the profit example's inputs; and the test split's `row_ids` SHA-256 and row count.

### 4. Steps to open the split once

The operator runs `t70_open_and_confirm.py open`, with the witness watching. It performs these
steps in order and stops at the first failure.

1. **Read-only checks.** Working tree clean, `HEAD` tagged `t70-freeze`, freeze record matches the
   config, marker absent locally and on `origin/main`, the inputs' SHA-256 values match.
2. **Load everything that can fail, before burning anything.** The champion by URI (its run id
   checked), the response model from its checked bundle, and the T- and X-learner refitted with
   their recorded parameters. Each model must reproduce its saved validation scores exactly. The
   test rows' `row_ids` hash must equal the freeze record. A failure here leaves the split unopened.
3. **Acquire the marker** (section 2). This is the burn point.
4. **Open** the split with the reason, in the same process.
5. **Score outcome-blind.** Every model scores the features only. **Before any metric is
   computed**, the script writes `reports/t70/test-inputs.npz` (row ids, `t`, `y`, every model's
   score) and logs its SHA-256.
6. **Evaluate** from that file only (section 5).
7. **Write the result** write-once (`O_EXCL`): `reports/t70/locked-test-result.json`.
8. **Commit and push** `reports/t70/` (marker, freeze record, result; the inputs file stays out of
   git and is kept with its SHA-256) on a branch, and open a pull request.
9. **Witness sign-off** on #82: the marker commit and the SHA-256 of the marker, the inputs and
   the result. The witness checks that the record is complete; he does not re-derive the numbers.

### 5. What the pass reports

Target `conversion`. Every number carries a 95% percentile interval from 1,000 resamples drawn
**within treatment arms**, seed 42, with the **same resamples for every model and policy**, so
every difference is paired (`paired_difference`, fingerprints checked). scikit-uplift is the
source of every Qini, AUUC and uplift@k (ADR 0001). No accuracy, F1, precision, recall or ROC-AUC.

1. **All four models** (forest, T-learner, X-learner, response model): Qini, AUUC and uplift@k at
   10%, 20% and 30%, and each challenger minus the champion on each of these, paired (`metrics`
   and `challenger_minus_champion` in the result file). **K2:** the champion's Qini
   and AUUC intervals lie entirely above zero. **The champion stays the champion whatever this
   shows:** a challenger ahead on test is reported, not adopted.
2. **K1, as pre-registered (ADR 0008):** the T-learner against the response model at `k = 0.2`,
   in incremental conversions among the top `int(k·N)` customers by each policy's own score,
   tie-aware at the cut (ADR 0007), with the paired difference. Success: the difference's interval
   lies above zero. An interval containing zero is a reportable finding. Sensitivity: `k` = 0.1
   and 0.3.
3. **The X-learner against the response model at `k = 0.2`,** paired, in the same form. Reported
   next to K1, never in its place.
4. **K3 as a break-even value:** `q`, the T-learner's incremental conversions per contact at
   `k = 0.2`, with its interval. Contacting pays off when `c/m < q`. It assumes no cost or margin.
5. **The profit example,** with the inputs fixed in `config/t70.yaml` before the freeze and their
   sources cited in the report: margin per conversion `m` = median order value × gross margin;
   cost per contact `c` = impressions per contacted customer × CPM / 1,000, with the impressions at
   10 and, as sensitivity, at 5 and 20. Incremental profit is `m` × incremental conversions − `c` ×
   contacts, with its interval, for three policies: the champion with the decision layer in
   profit-maximising mode, the top 20% by response score, and the top 20% by the champion's
   score; and the paired differences between them. It illustrates the decision layer under
   stated assumptions; K3's break-even value stays the assumption-free figure.
6. **The decision layer on test.** The verdicts stay as set from validation (ADR 0009): the forest
   was not selected on validation, so its decile intervals carry no selection bias. On test, each
   customer is placed in a decile by the **frozen validation edges**, and each decile's test uplift
   and 95% interval are reported next to validation's. Nothing is re-set from them.
7. **K4,** #119's validation result, under P7. It is not re-run in the pass.

No numeric target is set for any of these. The success conditions are structural.

### 6. The result is recorded once and never revisited

- `reports/t70/locked-test-result.json` is the **only** source of these numbers in the final
  report, the presentation and the README.
- **Not allowed, ever:** scoring or evaluating the test rows a second time; changing `k`, models,
  seeds, `n_resamples`, metric, library, `c` or `m`; "re-running to check"; adding or dropping
  rows; using the test result to choose, tune, re-rank or re-select anything; softening an
  unfavourable result. A null or negative result is reported as a finding.
- **Allowed:** reading and presenting the record; fixing prose and formatting; dated, signed errata
  appended below the record, which never alter a number.
- A defect found later in the evaluation code is disclosed as an erratum and in the final report.
  The number is not recomputed, because the split is spent.

### 7. Failure handling

| When it fails | What happens |
|---|---|
| Before step 3 | Nothing is burnt. Fix and re-run within the schedule. A code change means a new tag and a restart from P2. |
| After step 3, before `test-inputs.npz` exists | The split counts as opened and is not reopened. The incident is written up on #82, and the report presents the validation results as final, labelled validation. |
| After `test-inputs.npz` exists, before the result file | Recompute **from that file only**: same tag, same seeds, no code change, the witness present, logged. This is not a second opening. |
| After the result file exists | No re-run of any kind (section 6). |

## Consequences

**Benefits.** "Opened once" survives a restart, a second process and a second clone that has
fetched. The act is witnessed, and the inputs are written before any metric, so a late crash does
not cost the result. Every model gets an unbiased number on data no choice was made on.

**What this does not protect against.** A person who deletes the marker or edits code after the
tag. Git history, the marker's recorded commit and the freeze hashes make either detectable, not
impossible. A direct `.open()` call elsewhere is caught by the source-scan test and by review.

**Alternatives rejected.** An MLflow tag alone (local, deletable); `fcntl` or an advisory lock (not
persistent, not on Windows); making `LockedTestSplit.open()` check the marker (changes frozen
interface 1); a git tag as the lock (needs the network at the burn point).

## What would change this decision

- Hillstrom's locked split needing confirmation: a separate record and marker.
- Any change to the KPI definitions in `config/kpis.yaml` before the freeze tag.

## Execution log (append-only, filled at execution)

| Field | Value |
|---|---|
| Date and time (UTC) | start 2026-12-11T22:25:11Z; marker 2026-12-11T22:27:07+00:00; end 2026-12-12T00:30:21Z; exit 0 |
| Operator / witness | Mahmoud Nadeem / none (ADR 0011) |
| Freeze commit and tag | `t70-freeze` → `620a0648966601ff734d003701b02d97781ac42b`; the marker's `git_commit` is `94cf5ed` (note 1) |
| Marker SHA-256 | `0f907979bf80c5293ab18353d319c4c2aab8037639bb3c1a6b632d77ba36bde4` as written; `fc35535d29afd12410903395980b2de948ea96cad44c91804a2b3d568f5375f6` in git (note 2) |
| `test-inputs.npz` SHA-256 | `3af65af8faad8725f74e84910f0b3be34803efdb1d789c81f54de8dc2bc2e3fc` (kept out of git) |
| Result file SHA-256 | `cfd2268c59a659be306ad30be520a5fdc73e048fb73a5eefce2ae355e90ebdf8` as written; `61c645b1d5f0c2546a9e80dd8f066aa60d7e29fb0d86bcd52243fe0f270a1d6e` in git (note 2) |
| Pull request | #163 (`8f0282e`); the SHA-256 values posted on #82 |
| Incidents | None during the opening (note 3) |

Notes:

1. The marker copies `git_commit` from the freeze record, which was written on `94cf5ed`. The tagged
   tree differs from that commit only by #162 (outside every P4 path) and the freeze record itself
   (ADR 0011, section 2).
2. `.gitattributes` stores text with LF line endings; the script wrote the JSON files with CRLF on
   Windows. The two SHA-256 values of each file differ by line endings only.
3. The first rehearsal attempt, on validation, stopped while loading the champion because MLflow's
   default tracking URI did not point at `mlflow.db`; no marker existed and nothing was burnt. The
   rehearsal and the opening both ran with `MLFLOW_TRACKING_URI=sqlite:///mlflow.db`.
