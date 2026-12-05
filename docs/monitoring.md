# T64 — Input-feature drift monitor

**Scope:** one on-demand Population Stability Index (PSI) script over the model's input features.
Azure hosting, scheduled monitoring, automated retraining, score-distribution drift and effect
drift are not implemented by this task. The existing `GET /monitor/drift` T45 endpoint remains an
explicitly labelled mock unless a separate integration task connects a real report to it.

## What is compared

- **Reference:** the `X` feature matrix from the canonical **training split** (`train.X`) for the
  selected dataset/target. When monitoring the Criteo conversion champion, the default is
  `criteo` / `conversion`.
- **Current:** the preprocessed numeric feature columns in a batch intended for scoring. It may be
  the same CSV uploaded to `POST /score/batch`; `customer_id`, `contact_cost` and
  `conversion_margin` are treated as request metadata and removed before comparison.
- The current and reference feature-name sets must match exactly. Both frames pass the frozen T36
  `validate_features()` contract, so treatment, exposure, outcomes, spend and segment cannot enter
  the comparison. Values must be numeric, finite and non-missing.

The script consumes only `splits.train.X` from `load_splits()`. It does not call
`LockedTestSplit.open()` or use validation/test features in the comparison.

## PSI method

Each feature is binned using boundaries learned **only from its training-reference values**. Low-
cardinality numeric features (including binary/one-hot columns) use exact-value bins plus an
unseen-value bin. Higher-cardinality features use reference quantile bins plus separate
underflow/overflow bins. Quantile edges may equal the training minimum or maximum when many rows
share an extreme value; those tied boundary edges are valid and are retained in the profile. The
current batch never determines the reference bin edges.

The saved reference profile stores each feature's training dtype as well as its bin boundaries and
reference counts. Current values are cast back to that training dtype before bin assignment. This is
important for CSV batches: a float32 training value may be parsed from CSV as a nearby float64 value,
and without restoring float32 precision it can fall on the wrong side of a frozen edge.

PSI is the sum across bins of `(current_share - reference_share) * ln(current_share /
reference_share)`. A configurable additive pseudocount prevents zero-frequency bins from producing
infinite values. The default operational levels in `config/drift.yaml` are:

| PSI | Level |
|---:|---|
| `< 0.10` | stable |
| `0.10` to `< 0.25` | warning |
| `>= 0.25` | alert |

These are configurable operational heuristics, not hypothesis tests or universal significance
cut-offs. Interpret them together with reference/current sample sizes and domain context.

## First run — build and save the reference

From the repository root, with the project's Python 3.12 virtual environment active and the
selected raw dataset available at the paths expected by `netlift.data.loaders`:

```bash
python scripts/monitor_drift.py \
  --dataset criteo \
  --target conversion \
  --current data/incoming/criteo-scoring-inputs.csv \
  --save-reference data/processed/criteo-train-psi-reference.json \
  --output reports/drift/criteo-latest.json
```

When `--reference` is omitted, the script calls the canonical data pipeline and uses only
`train.X`. `--save-reference` writes a compact JSON profile containing the training row count,
feature names, each feature's training dtype, reference bin boundaries and reference bin counts. It
does **not** write the raw training rows or the full feature matrix. The `data/` directory is
git-ignored; do not commit reference profiles unless the team explicitly chooses to version one.

The reference profile format is schema 2. Rebuild profiles created with schema 1 after updating this
monitor because they do not contain the training dtypes needed for safe CSV comparisons.

For Hillstrom, choose `--dataset hillstrom` and `--hillstrom-arm mens` or `womens` to compare the
selected email arm with the no-email control.

## Later runs — reuse the saved reference

```bash
python scripts/monitor_drift.py \
  --reference data/processed/criteo-train-psi-reference.json \
  --current data/incoming/criteo-next-batch.csv \
  --output reports/drift/criteo-next-batch.json
```

The JSON report contains the reference/current row counts, settings, per-feature PSI and level,
and an overall level. Exit code `0` means the report was generated; `2` means the configuration or
input could not be processed. A `warning` or `alert` is recorded in the report and does not itself
make the command fail.

## CI boundary

The existing GitHub Actions CI workflow remains unchanged. Unit tests use deterministic synthetic
feature frames, so CI does not download the private/local Criteo or Hillstrom files and does not run
an operational drift report on a real batch.
