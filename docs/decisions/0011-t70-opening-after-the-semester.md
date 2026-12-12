# ADR 0011: T70, opening the locked test split after the DEPI semester

Status: proposed. Accepted when a teammate other than the operator approves the pull request and
it is merged to main. It is merged **after** the `t70-freeze` tag. The opening does not wait for
the merge: this pull request (#160) was public from 11 Dec 2026, 13:23 UTC, before the opening.
Date: 2026-12-11
Deciders: Mahmoud (operator); there is no live witness (section 2)
Task: T70, issue #82. Amends ADR 0010 (section 3, P10 and step 9 only), which by its own P1 is changed
only by a new record.

## Context

ADR 0010 fixed the procedure for opening the locked test split once, and a schedule tied to the
DEPI semester: the opening had to start by 18:00 Cairo on Sun 6 Dec 2026, or there would be "no
opening this semester". It did not start by then, and the split is still unopened.

The DEPI semester is over. NetLift continues as the team's own product, and the champion has
still not been confirmed on data that played no part in choosing it. ADR 0010 locked the split
for the semester: its limit tied the opening to the semester's report and presentation. With the
semester over, that tie no longer holds, and the rest of the procedure still does.

## Decision

The locked test split is opened once, with ADR 0010's procedure, on the code frozen at the
`t70-freeze` tag. Only the schedule and the roles change.

### 1. Schedule

The opening starts after the rehearsal on the `t70-freeze` tag has passed (ADR 0010, P8) and
every pre-condition holds. There is no fixed date or hour. P9 still applies: the time window
must cover the pass's wall time (about 2 h 50 min, measured on 5 Dec) with margin.

### 2. Roles

ADR 0010's P10 becomes:

> **P10.** Operator: Mahmoud Nadeem. There is no live witness; the evidence of a single opening is
> the persistent marker, the `t70-freeze` tag, the logs, and the SHA-256 of the marker, the inputs
> and the result, posted on #82.

`t70_open_and_confirm.py open` requires `--witness` and is frozen (P4), so the marker records
`--operator "Mahmoud Nadeem"` and `--witness "none (ADR 0011)"`. ADR 0010's step 9 (witness
sign-off on #82) becomes the operator's post of those SHA-256 values on #82.

### 3. What was already visible about the test split

`load_splits` has logged the test split's row counts per arm × outcome every time it ran, since
the split was built (#103, 1 Nov 2026, `src/netlift/data/split.py`), to check the joint
stratification. From those counts the test split's average treatment effect was computable
without opening it. No model score on the test split has been computed: no model has scored a
test row, and no uplift metric (Qini, AUUC, uplift@k) or decile has been measured on it. ADR
0010's P11 check of the MLflow store confirms this before the opening. The
average effect selects nothing, since every T70 model and setting was fixed before the freeze,
but it is recorded here so that the claim "untouched" is exact.

### 4. What does not change

- **One opening.** The persistent marker, the pre-flight checks and the burn point are those of
  ADR 0010 and `scripts/t70_open_and_confirm.py`.
- **Frozen code.** ADR 0010's P4 holds: no change to `src/netlift/evaluation/`,
  `src/netlift/decision/`, `src/netlift/models/`, `config/` or `scripts/t70_*` after the tag. The
  opening runs on the tag, which does not contain this record; this record adds no code.
  #162 (the synthetic campaign generator, outside every P4 path) merged before the freeze
  record, so the tagged tree differs from `94cf5ed`, the commit the freeze record names as
  `git_commit`, only by `src/netlift/data/synthetic_campaign.py`, its tests and the freeze
  record itself.
- **The registered metrics.** Everything ADR 0010, section 5, reports, with the settings in
  `config/t70.yaml` and `config/kpis.yaml` as frozen. K4 stays #119's validation result (P7).
- **No change of champion because of the test result.** The champion is
  `netlift-criteo-conversion-champion` version 1 whatever the test shows. The test result is
  reported as it comes out; it can lead to a new decision for future work, recorded in a new ADR,
  but it does not re-select a model, a `k` or a threshold in this pass.

## Consequences

- The ADR 0010 execution log is filled with the date of the opening, operator Mahmoud Nadeem and
  witness "none (ADR 0011)".
- A follow-up issue, opened after the opening, stops `load_splits` from logging the test split's
  outcome counts.
