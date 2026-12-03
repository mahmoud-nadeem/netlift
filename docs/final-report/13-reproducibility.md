# 13. Reproducibility

Owner: Mahmoud Nadeem. Drafted by Mahmoud, reviewed by the owner.

## 13.1 MLflow conventions

All tracking goes through one wrapper, `src/netlift/utils/tracking.py` (T41, #104,
`docs/experiment-tracking.md`):

- **Backend:** `MLFLOW_TRACKING_URI`, set in the terminal; the default is `sqlite:///mlflow.db`.
  No code loads `.env` (#123).
- **Names:** experiments are named `netlift-<dataset>-<target>`, and runs `<task>-<model>` (for
  example `T38-response-model`), built by `experiment_name()` and `run_name()`. Every run needs a
  task tag.
- **Provenance on every run:** the git commit, whether the tree was dirty, the seed, and the
  library and settings behind every metric. Results produced from a dirty tree are re-run from a
  clean one. For example, the first Hillstrom conversion search was re-run on `9acd117`, and the
  superseded runs are tagged `superseded=true` (#122).
- **The registered champion:** `netlift-criteo-conversion-champion` version 1, alias `@champion`,
  tagged with its run, the search report's SHA-256 and the commit.
- **Evaluation results:** each reported metric carries its evaluation fingerprint (ADR 0004) and
  resample fingerprint, so paired comparisons refuse mismatched rows.

## 13.2 Reproducing the headline result

**The champion–challenger table**, from saved validation scores (the README in #133,
"Rebuilding the champion–challenger table"):

```
python scripts/champion_challenger_table.py
```

It writes `reports/t57-champion-challenger.md` and `.json`, with the commit that computed each
column and the SHA-256 of every input, the outcomes file included. On 1 Dec it was rerun from a
clean tree on `72bfba5` and matched the 29 Nov run on `afd4739` in all 455 fields. It spent 9,144
seconds on the metrics.

**K1** (#135): `python scripts/run_k1_comparison.py` with the T57 K1 bundle and the response-model
bundle, whose SHA-256 values are checked (`reports/central-comparison.md` on #135, section 6).
#140 records the git commit and the working-tree state in `k1-result.json`.

**From scratch:**
- `src/netlift/data/download.py` downloads the two datasets and verifies them;
- `scripts/run_uplift_search.py` runs the search;
- `scripts/refit_champion.py` and `scripts/refit_k1_models.py` refit the models;
- `scripts/export_champion.py` exports the champion.

The README in #133 (approved, merging after #131) lists each command with its run time.

**Still open:** K8 asks for a run from a clean checkout on a second machine. T68 (#80), the five
checks on a fresh clone of `main`, is open.
