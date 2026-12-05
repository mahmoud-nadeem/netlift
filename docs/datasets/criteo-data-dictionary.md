# Criteo-UPLIFT: data dictionary

File: `criteo-research-uplift-v2.1.csv.gz` (13,979,592 rows, 16 columns). The publisher describes one row
per user. See the [dataset card](criteo-dataset-card.md) and
[unit of observation](../unit-of-observation.md).

| Column | Role | Type | Allowed values | Description |
|---|---|---|---|---|
| `f0` to `f11` | feature | float | any | Twelve anonymised, dense user features. Names and meaning are not disclosed by the publisher. |
| `treatment` | treatment | binary | 0, 1 | 1 if the user was randomly assigned to be targeted by the advertising campaign, 0 for the control group. |
| `exposure` | post-treatment | binary | 0, 1 | 1 if the user was effectively exposed to the advertisement. |
| `visit` | outcome | binary | 0, 1 | 1 if the user visited the advertiser's website. |
| `conversion` | outcome | binary | 0, 1 | 1 if the user converted (purchased). |

The twelve feature columns are documented individually as `f0`, `f1`, `f2`, `f3`, `f4`,
`f5`, `f6`, `f7`, `f8`, `f9`, `f10`, `f11`.

## Important notes

- `exposure` is measured after assignment. It must never be used as a model feature,
  because it leaks the treatment (only treated users can be exposed).
- The data has one-sided non-compliance: no control user is exposed. `check_criteo`
  raises an error if a row has `treatment = 0` and `exposure = 1`.

## Checks enforced in code

`check_criteo` in `src/netlift/data/schema.py` rejects a file with a missing column,
any null, a non-numeric column, a treatment, outcome or exposure flag that is not 0/1,
or an exposed control row. These checks are tested in `tests/test_data_validation.py`.
