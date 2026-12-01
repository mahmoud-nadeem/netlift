# NetLift

**A causal decision system for incremental profit optimization.** DEPI capstone, Microsoft Machine Learning Engineer track.

A conventional campaign model asks *who is likely to buy?* NetLift asks *who buys **because** we contacted them?* It estimates each customer's uplift: the change in conversion probability caused by the contact (CATE, on the intention-to-treat scale). It then decides who to contact, who to leave alone, and who must not be contacted at all:

- **Contact** customers whose decile's uplift interval is above zero.
- **Suppress** customers whose decile's interval is below zero (sleeping dogs: contacting them lowers conversion).
- **Abstain** (`no_action`) when the interval straddles zero, or when the decile holds too few control-group conversions to say. The response always gives the reason.

Every reported uplift number carries a 95% bootstrap interval, resampled within treatment arms. Accuracy, F1 and ROC-AUC are not uplift measures; NetLift reports Qini, AUUC and uplift@k.

**Data:** the [Criteo Uplift Prediction Dataset v2.1](https://ailab.criteo.com/criteo-uplift-prediction-dataset/) (13,979,592 rows, the primary dataset) and [Hillstrom's MineThatData e-mail challenge](https://blog.minethatdata.com/2008/03/minethatdata-e-mail-analytics-and-data.html) (the sensitivity leg). Their licences are in [Data and licences](#data-and-licences).

**The system:**

```
data/raw  →  load_splits (stratified on treatment × outcome; test split locked)
          →  models: S/T/X-learners, uplift random forest, response model
          →  evaluation harness: Qini, AUUC, uplift@k with within-arm bootstrap intervals
          →  champion in the MLflow Model Registry
          →  decision layer: decile intervals, verdicts, policy modes
          →  FastAPI service  →  Streamlit dashboard
```

## System requirements

- **Python 3.12**, not 3.11 or 3.13: `causalml` ships Windows wheels for 3.12. See [docs/environment.md](docs/environment.md).
- **About 16 GB of RAM** for the Criteo steps: the uplift forest refit, the search, and the champion–challenger table. Hillstrom runs on any laptop.
- About 0.5 GB of disk for the data: the Criteo download is 311 MB, Hillstrom 4 MB, and the Criteo Parquet copy 125 MB. MLflow runs and artifacts come on top.
- **Docker Desktop** (optional), for `docker compose`.

The commands below are for Windows PowerShell. On macOS or Linux, paths use `/`, the interpreter is `.venv/bin/python`, and environment variables are set with `export`, for example `export MLFLOW_TRACKING_URI="sqlite:///mlflow.db"`.

## Installation

```powershell
git clone https://github.com/mahmoud-nadeem/netlift.git
cd netlift
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pip install -e .
.venv\Scripts\python scripts\verify_environment.py
```

`verify_environment.py` checks the Python version, the pinned packages and a small uplift run. Every check must pass.

## Getting the data

```powershell
.venv\Scripts\python src\netlift\data\download.py
.venv\Scripts\python scripts\criteo_to_parquet.py
```

The first command downloads both datasets into `data/raw/` and verifies each file's SHA-256 against [docs/data-sources.md](docs/data-sources.md). The second writes a typed `data/interim/criteo.parquet`, and keeps it only if the row count matches ADR 0003. `data/` is git-ignored: data never goes into the repository.

### Data and licences

| Dataset | Source | Licence | How we use it |
|---|---|---|---|
| Criteo Uplift Prediction Dataset **v2.1** | [Criteo AI Lab](https://ailab.criteo.com/criteo-uplift-prediction-dataset/). `download.py` fetches `criteo-research-uplift-v2.1.csv.gz` from [Criteo's Hugging Face repository](https://huggingface.co/datasets/criteo/criteo-uplift) | **CC BY-NC-SA 4.0**: non-commercial use, attribution, share-alike | The primary dataset, 13,979,592 rows |
| Kevin Hillstrom's MineThatData e-mail analytics challenge (2008) | [The challenge announcement](https://blog.minethatdata.com/2008/03/minethatdata-e-mail-analytics-and-data.html). `download.py` fetches the CSV from minethatdata.com | No licence is stated in the announcement; see the source | The sensitivity leg |

- **We use Criteo v2.1, as Criteo recommends.** The first version (25,309,483 rows) had a leak: the incrementality level varied across advertisers, so a model could inflate uplift by telling advertisers apart from their features. v2.1 is the corrected release with the same fields.
- **Citation for Criteo:** Eustache Diemert, Artem Betlei, Christophe Renaudin and Massih-Reza Amini, "A Large Scale Benchmark for Uplift Modeling", Proceedings of the AdKDD and TargetAd Workshop, KDD 2018, ACM.
- **The MIT licence of this repository covers our code only,** not the datasets. The champion model and its decile table are adapted from the Criteo data, so they are shared under CC BY-NC-SA 4.0 (see [Getting the exported champion](#getting-the-exported-champion)).

## Configuration

- **Settings live in `config/`:**
  - `data.yaml`: the split;
  - `baselines.yaml` and `response_tuning.yaml`: the baselines and the response model;
  - `uplift_search.yaml`: the T57 search;
  - `decision.yaml`: the abstention threshold;
  - `kpis.yaml`: the KPIs;
  - `randomization.yaml`: the randomization check.
- **MLflow tracking.** No code loads `.env`. Set the tracking URI in the terminal you run scripts from:

  ```powershell
  $env:MLFLOW_TRACKING_URI = "sqlite:///mlflow.db"
  ```

  `sqlite:///mlflow.db` is also the default when the variable is unset. To browse runs:

  ```powershell
  .venv\Scripts\python -m mlflow ui --backend-store-uri sqlite:///mlflow.db
  ```

  [docs/experiment-tracking.md](docs/experiment-tracking.md) covers the naming conventions and the optional tracking server. `.env.example` lists the variables. Never commit `.env` or `mlflow.db`.

## Running the pipeline

There is no separate preprocessing step. Every script builds the same splits through `netlift.data.pipeline.load_splits`, stratified jointly on treatment and outcome with seed 42. The locked test split is opened once, at T70.

| Step | Command |
|---|---|
| Randomization integrity report | `.venv\Scripts\python scripts\randomization_integrity.py --hillstrom data\raw\hillstrom.csv --criteo data\interim\criteo.parquet` |
| Baselines, S- and T-learner (Hillstrom) | `.venv\Scripts\python scripts\run_baselines.py --target both --contact-cost 1` |
| Meta-learners (Criteo conversion) | `.venv\Scripts\python scripts\run_meta_learners.py --model all` |
| Response-model baseline, tuned inside train folds | `.venv\Scripts\python scripts\tune_response_model.py --dataset criteo --target conversion` |
| T57 search: T-learner, X-learner, uplift forest, Optuna on out-of-fold Qini | `.venv\Scripts\python scripts\run_uplift_search.py --dataset criteo --target conversion` |
| K1 inputs: refit the chosen T/X learner on full train | `.venv\Scripts\python scripts\refit_k1_models.py` |
| Champion: refit on full train, register in MLflow | `.venv\Scripts\python scripts\refit_champion.py` |
| Export the champion for the API | `.venv\Scripts\python scripts\export_champion.py` |

The Criteo search runs for hours. ADR 0006 records its budget. Every run is logged to MLflow under `netlift-<dataset>-<target>`, with `git_commit` and `git_dirty` tags.

### Rebuilding the champion–challenger table from saved artifacts

The table compares the champion forest, the T-learner, the X-learner and the response model on the same 1,000 paired within-arm resamples. It needs no training: it reads the saved validation scores in `data/processed/` (from the refit scripts, or from the shared zips) and the response model's bundle, `data/processed/criteo-conversion-log_loss.zip`, whose SHA-256 it checks.

```powershell
$env:MLFLOW_DISABLE_AGENT_HINT = "1"; .venv\Scripts\python scripts\champion_challenger_table.py
```

It writes `reports/t57-champion-challenger.md` and `.json`, with the commit that computed each column. On the full validation split, the 29 Nov run spent 9,144 seconds (about 2.5 hours) on the metrics (the `seconds` field of the JSON). `--n-resamples 20` gives a quick, non-reportable check.

## The API

```powershell
.venv\Scripts\python -m uvicorn netlift.api.app:app --port 8000
```

- **Interactive docs:** http://127.0.0.1:8000/docs.
- **Endpoints:**
  - `POST /score` and `POST /score/batch`;
  - `POST /policy/simulate`;
  - `GET /model/info`;
  - `GET /monitor/drift`;
  - `GET /health`.
- **Without a model** the API serves deterministic mock responses, and says so in every response.
- **To serve the champion,** get the exported champion (next section) and point the API at the folder:

  ```powershell
  $env:NETLIFT_MODEL_DIR = "artifacts\champion"; .venv\Scripts\python -m uvicorn netlift.api.app:app --port 8000
  ```

### Getting the exported champion

The trained model is not in git. The champion is registered in the MLflow Model Registry on the machine that trained it, and `scripts/export_champion.py` writes it into one folder, `artifacts/champion/`:

- `model/`: the MLflow `pyfunc` files;
- `decile_table.json`: the validation decile intervals behind every verdict;
- `manifest.json`: the registry version and run ID, the feature columns, the abstention threshold, and the SHA-256 of every file;
- `LICENSE-MODEL.md`: the licence and the dataset's citation.

The folder holds no data rows, scores or outcomes: the export removes the input example that MLflow saves inside the model.

**Licence:** the champion model and its decile table are derived from the Criteo Uplift Prediction Dataset v2.1, so they are shared under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/), **for non-commercial use only**. Cite the dataset as in [Data and licences](#data-and-licences).

To get it without retraining:

1. **Download `netlift-champion.zip`** from the [`champion-v1` release](https://github.com/mahmoud-nadeem/netlift/releases/tag/champion-v1). It is the release's only file. Its SHA-256 is
   `8f7976721324b8a9629b09db2417de2aa88ed1de490d0be48c82050cb4469858`.
2. **Check the zip and unpack it:**

   ```powershell
   (Get-FileHash netlift-champion.zip -Algorithm SHA256).Hash
   Expand-Archive netlift-champion.zip -DestinationPath artifacts
   ```

   The hash must match the one above. Afterwards, `artifacts\champion\manifest.json` must exist.
3. **Run it,** either with uvicorn and `NETLIFT_MODEL_DIR` (above), or with Docker Compose and `NETLIFT_CHAMPION=1` (below).

If the folder is missing, the API serves the mock and `GET /health` says so. If `NETLIFT_MODEL_DIR` points at a folder without `manifest.json`, the API refuses to start, with a message naming the folder.

The contract is in [docs/design/api-contract.md](docs/design/api-contract.md). The response schema and the verdict rules are in [docs/design/interfaces.md](docs/design/interfaces.md), section 3, and [ADR 0009](docs/decisions/0009-decision-layer.md).

## The dashboard

```powershell
$env:NETLIFT_API_URL = "http://127.0.0.1:8000"; .venv\Scripts\python -m streamlit run dashboard\app.py
```

Start the API first. The dashboard opens on http://localhost:8501.

## Docker Compose

```powershell
docker compose up --build                                # the API on :8000, the dashboard on :8501
$env:NETLIFT_CHAMPION = "1"; docker compose up --build   # the same, serving the exported champion
```

**To serve the champion,** put the exported folder in `artifacts\champion\` first ([Getting the exported champion](#getting-the-exported-champion)). With `NETLIFT_CHAMPION=1`, Compose mounts it read-only at `/app/champion` and points `NETLIFT_MODEL_DIR` at it. Without the variable, the API serves the mock even if the folder is there.

The image never contains data, `.env`, `mlflow.db`, `mlruns` or the model.

## Tests

CI runs these five checks on every pull request. Run them before you push:

```powershell
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m ruff format --check .
.venv\Scripts\python -m mypy src scripts
.venv\Scripts\python -m pytest -q
.venv\Scripts\python scripts\verify_environment.py
```

The tests use synthetic data and need no download. The test plan, keyed to the requirement IDs, is [docs/design/test-plan.md](docs/design/test-plan.md).

## Documentation

- [Project specification](docs/NetLift_Project_Specification.pdf) and [project plan](docs/project-plan.md)
- Requirements: [stakeholders](docs/requirements/01-stakeholders.md), [user stories and use cases](docs/requirements/02-user-stories-and-use-cases.md), [functional](docs/requirements/03-functional-requirements.md) and [non-functional](docs/requirements/04-non-functional-requirements.md) requirements
- Design: [API contract](docs/design/api-contract.md), [interfaces](docs/design/interfaces.md), [data model](docs/design/data-model.md), [DFD and UI](docs/design/dfd-and-ui.md), [test plan](docs/design/test-plan.md)
- Decisions: [docs/decisions/](docs/decisions/), one ADR per decision, starting with the [uplift library](docs/decisions/0001-uplift-library.md)
- Data: [data sources](docs/data-sources.md), [unit of observation](docs/unit-of-observation.md)
- Working: [working agreement](docs/working-agreement.md), [git workflow](docs/git-workflow.md), [glossary](docs/glossary.md)

## Team

| Member | Role |
|---|---|
| Aliaa Gomaa | Data engineering and experiment validity |
| Mohammed Sherif | Uplift modelling core and the dashboard |
| Mahmoud Nadeem | Advanced models and experiment tracking; team leader |
| Ali Alaa | Evaluation, statistics and the decision layer |
| Mazen Mahmoud | MLOps, backend and deployment |

Code: [MIT License](LICENSE). Data and the champion model: see [Data and licences](#data-and-licences).
