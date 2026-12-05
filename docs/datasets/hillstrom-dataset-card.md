# Dataset card: Hillstrom e-mail campaign

## Overview

A randomised e-mail marketing experiment (the MineThatData E-Mail Analytics and Data
Mining Challenge, 2008). Customers were randomly assigned to receive a men's e-mail, a
women's e-mail, or no e-mail. NetLift uses it as a small, clean, fully randomised uplift
benchmark with three arms and three outcomes.

- Rows: 64,000 customers, 12 columns
- Columns: see the [data dictionary](hillstrom-data-dictionary.md)
- Unit of observation: one customer (see [unit of observation](../unit-of-observation.md))

## Source and licence

- Source URL: http://www.minethatdata.com/Kevin_Hillstrom_MineThatData_E-MailAnalytics_DataMiningChallenge_2008.03.20.csv
- File: `hillstrom.csv`, 3,964,977 bytes
- SHA-256: `0e5893329d8b93cefecc571777672028290ab69865718020c78c7284f291aece`
- Downloaded: 2026-09-25
- Licence: refer to the original dataset source for usage and licensing terms

The recorded checksum is also in [data-sources.md](../data-sources.md) and is verified
by `tests/test_data_validation.py` when the raw file is present.

## Treatment and outcomes

- Treatment column: `segment` with arms `Mens E-Mail`, `Womens E-Mail`, `No E-Mail`
  (control). Assignment was randomised; the arms are roughly equal in size.
- Treatment definitions used: Men's vs control and Women's vs control.
- Outcomes: `visit` (website visit, binary), `conversion` (purchase, binary), `spend`
  (dollars, continuous), all measured over two weeks after the e-mail.
- Randomisation was checked in `reports/randomization-integrity.md`.

## Known issues

- The `zip_code` value `Surburban` is a misspelling in the raw file; we keep it so the
  data stays identical to the source.
- Conversion is rare, so conversion and spend estimates are noisy.
- Duplicate rows are counted and logged by `log_duplicates` in
  `src/netlift/data/loaders.py`.
- The data is from 2008 and from a single retailer, so results may not transfer to
  other markets or periods.

## Intended use

Benchmarking uplift models on a small randomised experiment, and testing the pipeline.
It contains no names or contact details, only customer-level behaviour. Do not try to
re-identify customers.
