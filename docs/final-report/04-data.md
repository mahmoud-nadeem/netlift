# 4. Data

Owner: Aliaa Gomaa. Drafted by Mahmoud, reviewed by the owner.

## 4.1 The two datasets

| | Criteo-UPLIFT v2.1 | Hillstrom MineThatData |
|---|---|---|
| Source | Hugging Face `criteo/criteo-uplift`, file `criteo-research-uplift-v2.1.csv.gz` | minethatdata.com, 20 Mar 2008 |
| Rows | 13,979,592 | 64,000 |
| Columns | 16: f0–f11, treatment, conversion, visit, exposure | 12 |
| Treatment | Randomized assignment, 85% treated / 15% control (11,882,655 treated) | Three arms: Mens E-Mail, Womens E-Mail, No E-Mail |
| Outcomes | visit, conversion | visit, conversion, spend (two weeks after the e-mail) |
| Size, checked by SHA-256 | 311,422,618 bytes | 3,964,977 bytes |
| Licence | CC BY-NC-SA 4.0 | none stated at the source; "refer to the original dataset source" |

Sources: `docs/data-sources.md`, `reports/t16_dataset_verification.md`. `src/netlift/data/download.py`
downloads both files and checks each SHA-256.

## 4.2 Verified against the files, and taken from documentation

The specification's figures come from each dataset's published documentation. T16 re-checked
them against the downloaded files (`scripts/t16_check.py`, `reports/t16_dataset_verification.md`):

- **Verified against the files:**
  - row counts, column counts and zero nulls;
  - Criteo: visit rate 4.699200%, conversion rate 0.291668%, the 85/15 split, and exposure (428,212 rows with exposure = 1, none of them in control);
  - Hillstrom: arm sizes (Mens 21,307, Womens 21,387, No E-Mail 21,306) and the per-arm visit, conversion and spend rates.

  Every published figure matched.
- **Taken from documentation only:** that one Criteo row is one user. Criteo has no user ID, so
  this cannot be checked ("Confidence: Medium", `docs/unit-of-observation.md`). For Hillstrom,
  one row is one customer ("Confidence: High").

## 4.3 Randomization integrity (K6)

`scripts/randomization_integrity.py`, `reports/randomization-integrity.md` (31 Oct), settings in
`config/randomization.yaml` (seed 42). Outcomes and `exposure` are excluded from the checks.

| Comparison | Max \|SMD\| | Treatment-predictability AUC, 95% CI | Verdict |
|---|---|---|---|
| Hillstrom Mens vs No E-Mail | 0.0164 | 0.4995 [0.4934, 0.5050] | PASS |
| Hillstrom Womens vs No E-Mail | 0.0143 | 0.5042 [0.4988, 0.5093] | PASS |
| Hillstrom Mens vs Womens | 0.0169 | 0.5029 [0.4974, 0.5078] | PASS |
| Criteo treated vs control | 0.0488 (f3) | 0.5078 [0.5060, 0.5100] | NOTE: every SMD under 0.1 |

The overall verdict is PASS. The Criteo f3 imbalance is small in absolute terms but about 65 times
its sampling noise, and is reported, not smoothed over. No row falls outside the [0.01, 0.99]
propensity overlap in any comparison.

## 4.4 The split

From `config/data.yaml` and ADR 0003 (`docs/decisions/0003-split-design.md`):

- **60 / 20 / 20** train, validation and locked test, seed 42.
- **Stratified jointly on (arm, conversion)**, whatever the target in use. That gives four cells for
  Criteo and six for Hillstrom, and the split never depends on the target.
- Five stratified folds inside train.
- Hillstrom is filtered to a comparison after the split, so no control row changes split
  between the two comparisons.
- Measured sizes:
  - Criteo: train 8,387,755, validation 2,795,918;
  - Hillstrom Mens vs control: 25,568 / 8,522 / 8,523.
- **The locked test split** (`LockedTestSplit`, `src/netlift/data/contracts.py`): its metadata and
  row IDs can be read while it is closed. `open(reason)` needs a reason and refuses a second call
  in the same process. A persistent marker across processes is the T70 procedure (ADR 0010,
  #146, approved by Mohammed and Mazen, not yet merged at 19:30 on 5 Dec). **The test split has not been opened.**
- **The evaluation fingerprint** (ADR 0004) hashes the dataset, the ordered row IDs, y and t, so a
  paired comparison refuses results computed on different rows.

## 4.5 The leakage audit (K7)

- **The forbidden columns:** `exposure`, `visit`, `conversion`, `spend`, `treatment` and `segment`
  (`FORBIDDEN_COLUMNS`, `src/netlift/data/contracts.py`). `validate_features()` refuses any of
  them, case-insensitively, before a matrix is built, scored or trained on. Both outcomes are always
  forbidden in the feature matrix, which is stricter than "whichever is not the target".
- **The schema check** refuses Criteo data where a control row has exposure = 1.
- **Tests:**
  - `test_forbidden_column_is_rejected`
  - `test_forbidden_column_is_rejected_at_construction`
  - `test_criteo_exposure_not_in_features_and_subsample_is_stratified`
- **The CI leakage audit** (`netlift.data.leakage`, with a check that the configured list equals
  `FORBIDDEN_COLUMNS`) merged with #132 (T58) on 4 Dec. Section 12.3 describes it.

## 4.6 Duplicates and cleaning

- **No row is dropped when the data is loaded** (ADR 0003, decision 7).
- **Exact duplicate rows are detected and documented, not removed** (decision 6):
  - Hillstrom: 6,562;
  - Criteo: 1,259,545, with 2,811,714 rows (20.11%) inside repeated profiles
    (`docs/unit-of-observation.md`).
- The raw value `Surburban` is kept as spelled in the file.
- The Hillstrom comparison filter and the Criteo 10% search subsample are applied after the split.
- **No separate cleaning log exists in the repository.** The specification asks for one (§24); the
  facts above are what the repository records instead.

The dataset cards and data dictionaries (T66) are in #144, approved by Mohammed and not yet
merged at 19:30 on 5 Dec.
