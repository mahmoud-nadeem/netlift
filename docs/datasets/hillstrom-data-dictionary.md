# Hillstrom: data dictionary

File: `hillstrom.csv` (64,000 rows, 12 columns). One row is one customer. See the
[dataset card](hillstrom-dataset-card.md) and [unit of observation](../unit-of-observation.md).

| Column | Role | Type | Allowed values | Description |
|---|---|---|---|---|
| `recency` | feature | integer | 1 to 12 | Months since the customer's last purchase. |
| `history_segment` | feature | category | `1) $0 - $100`, `2) $100 - $200`, `3) $200 - $350`, `4) $350 - $500`, `5) $500 - $750`, `6) $750 - $1,000`, `7) $1,000 +` | Band of dollars spent in the past year. |
| `history` | feature | float | >= 0 | Actual dollars spent in the past year. |
| `mens` | feature | binary | 0, 1 | 1 if the customer bought men's merchandise in the past year. |
| `womens` | feature | binary | 0, 1 | 1 if the customer bought women's merchandise in the past year. |
| `zip_code` | feature | category | `Rural`, `Surburban`, `Urban` | Area type of the customer's zip code. The raw file spells it `Surburban`; we keep the raw spelling. |
| `newbie` | feature | binary | 0, 1 | 1 if the customer is new in the past twelve months. |
| `channel` | feature | category | `Multichannel`, `Phone`, `Web` | Channel the customer bought through in the past year. |
| `segment` | treatment | category | `Mens E-Mail`, `Womens E-Mail`, `No E-Mail` | Randomised arm: which e-mail the customer received (`No E-Mail` is the control). |
| `visit` | outcome | binary | 0, 1 | 1 if the customer visited the website in the two weeks after the e-mail. |
| `conversion` | outcome | binary | 0, 1 | 1 if the customer bought in the two weeks after the e-mail. |
| `spend` | outcome | float | >= 0 | Dollars spent in the two weeks after the e-mail. |

## Checks enforced in code

`check_hillstrom` in `src/netlift/data/schema.py` rejects a file with a missing
column, any null, a non-numeric numeric column, a flag that is not 0/1, a category
outside the lists above, or negative `spend`. These checks are tested in
`tests/test_data_validation.py`.

## Treatment definitions

Two binary treatment definitions are used, each comparing one e-mail arm with the
control: Men's vs control and Women's vs control (see `src/netlift/data/contracts.py`).
