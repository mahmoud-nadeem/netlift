# Dataset card: Criteo-UPLIFT v2.1

## Overview

A large advertising uplift dataset published by Criteo AI Lab, built from incrementality
tests in which a random part of users was prevented from being targeted. NetLift uses it
as the large-scale benchmark, with a rare binary outcome and one-sided non-compliance.

- Rows: 13,979,592 rows, 16 columns. The publisher describes one row per user. The released file has no user ID to verify uniqueness.
- Columns: see the [data dictionary](criteo-data-dictionary.md)
- Unit of observation: one row, described by the publisher as one user (see [unit of observation](../unit-of-observation.md))

## Source and licence

- Source URL: https://huggingface.co/datasets/criteo/criteo-uplift/resolve/main/criteo-research-uplift-v2.1.csv.gz
- File: `criteo-research-uplift-v2.1.csv.gz`, 311,422,618 bytes
- SHA-256: `2716e1bf0fd157a93b5bf86924d9088419dfbac2022c6cd90030220634f616dc`
- Downloaded: 2026-09-25
- Licence: CC BY-NC-SA 4.0 (non-commercial, share-alike, attribution required)

The recorded checksum is also in [data-sources.md](../data-sources.md).

## Treatment and outcomes

- Treatment column: `treatment` (1 = targeted, 0 = control), randomly assigned.
- Outcomes: `visit` and `conversion`, both binary and rare.
- `exposure` records whether the user actually saw the ad. Only treated users can be
  exposed, so this is one-sided non-compliance; `treatment` is the intention-to-treat
  assignment.
- Randomisation was checked in `reports/randomization-integrity.md`.

## Known issues

- Features `f0` to `f11` are anonymised: the feature meanings are undisclosed. Their distributions and treatment-arm balance are still checked in the project.
- `exposure` happens after assignment and leaks the treatment; never use it as a
  feature.
- Outcomes are rare, so effect estimates need bootstrap intervals and many rows.
- The file is large; it is not stored in git and is loaded from parquet after the first
  conversion (`src/netlift/data/loaders.py`).
- The licence is non-commercial: results and derived data must respect CC BY-NC-SA 4.0.

## Intended use

Benchmarking uplift models at scale and studying non-compliance. The features are
anonymised and contain no personal identifiers. Do not try to re-identify users.
