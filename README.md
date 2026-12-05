<div align="center">

# NetLift

### A Causal Decision System for Incremental Profit Optimization

**Spend the campaign budget on the customers the offer actually persuades, and say so only when the evidence holds.**

[![CI](https://github.com/mahmoud-nadeem/netlift/actions/workflows/ci.yml/badge.svg)](https://github.com/mahmoud-nadeem/netlift/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-13233A)
![Tests](https://img.shields.io/badge/tests-872-1E7A68)
![MLflow](https://img.shields.io/badge/tracking-MLflow-0194E2)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688)
![Docker Compose](https://img.shields.io/badge/deploy-Docker%20Compose-2496ED)
![Licence](https://img.shields.io/badge/licence-all%20rights%20reserved-C9671E)

DEPI capstone · Microsoft Machine Learning Engineer Track · Team NHA-5-174

<img src="docs/assets/netlift-overview.gif" alt="A walk through NetLift: the problem, the pipeline, the results, the decision layer, the profit example, the system and its tests" width="900">

[Submission repository](https://github.com/nhahub/NHA-5-174) ·
[Champion release](https://github.com/mahmoud-nadeem/netlift/releases/tag/champion-v1) ·
[Decisions (ADRs)](docs/decisions/) ·
[Quick start](#docker-compose)

</div>

---

## The idea

A conventional campaign model asks *who is likely to buy?* NetLift asks *who buys **because** we contacted them?* It estimates each customer's uplift: the change in conversion probability caused by the contact (CATE, on the intention-to-treat scale). It then decides who to contact, who to leave alone, and who must not be contacted at all:

| ✅ Contact | ⛔ Suppress | ⏸️ No action |
|---|---|---|
| The decile's uplift interval is entirely above zero. | The interval is entirely below zero: sleeping dogs, whom the contact makes less likely to convert. | The interval straddles zero, or the decile holds too few control-group conversions to say. The response always gives the reason. |

Every reported uplift number carries a 95% bootstrap interval, resampled within treatment arms. Accuracy, F1 and ROC-AUC are not uplift measures; NetLift reports Qini, AUUC and uplift@k.

**Data:** the [Criteo Uplift Prediction Dataset v2.1](https://ailab.criteo.com/criteo-uplift-prediction-dataset/) (13,979,592 rows, the primary dataset) and [Hillstrom's MineThatData e-mail challenge](https://blog.minethatdata.com/2008/03/minethatdata-e-mail-analytics-and-data.html) (the sensitivity leg). Their licences are in [Data and licences](#data-and-licences).

## At a glance

| Number | What it means |
|---|---|
| **13,979,592** Criteo rows · **64,000** Hillstrom customers | two randomized marketing experiments; 60/20/20 split, test locked |
| **+0.115 pp** [+0.100, +0.131] | the offer's average effect on conversion (Criteo, validation) |
| **4 models · 1,000 paired resamples** | uplift forest (champion), T-learner, X-learner, tuned response model |
| **872 tests · 5 CI gates** | lint, format, type check, tests and environment check on every pull request |

## Results on the validation split

| Model | Qini [95% interval] | uplift@20% | Qini minus the forest, paired |
|---|---|---|---|
| Uplift forest (champion) | 0.158 [0.128, 0.190] | 0.00437 | reference |
| T-learner | 0.175 [0.145, 0.205] | 0.00480 | +0.017 [+0.004, +0.029] |
| X-learner | 0.193 [0.163, 0.224] | 0.00499 | +0.035 [+0.018, +0.052] |
| Response model | 0.183 [0.154, 0.215] | 0.00489 | +0.025 [+0.015, +0.034] |

- **Every model ranks customers better than random:** every Qini interval is above zero.
- **The champion was chosen by a rule fixed before any result** (out-of-fold Qini inside the training split, [ADR 0006](docs/decisions/)). On validation it ranks below every challenger. It was kept, because switching after seeing validation would make every validation number optimistic. The locked test split, opened once at T70, settles it.
- **On Criteo, uplift targeting is not distinguishable from a tuned response model:** at the top 20% (559,183 customers) the T-learner minus the response model is **−46.5 [−150.1, +71.2]** incremental conversions (K1, `reports/k1-result.json`).

<details>
<summary><b>The project on one page (infographic)</b></summary>
<br>
<img src="docs/assets/netlift-infographic.png" alt="NetLift infographic" width="900">
</details>

## How it works

```mermaid
flowchart LR
    A["Criteo and Hillstrom<br/>randomized experiments"] --> B["Checked data<br/>joint stratified split<br/>test split locked"]
    B --> C["Models<br/>S-, T-, X-learners<br/>uplift forest<br/>response baseline"]
    C --> D["Evaluation<br/>Qini, AUUC, uplift@k<br/>within-arm bootstrap"]
    D --> E["MLflow registry<br/>@champion"]
    E --> F["Decision layer<br/>contact, suppress<br/>or no action"]
    F --> G["FastAPI<br/>scoring service"]
    G --> H["Streamlit dashboard<br/>and planning website"]
    classDef data fill:#E9EEF0,stroke:#13233A,color:#13233A
    classDef model fill:#7FD6B8,stroke:#1E7A68,color:#13233A
    classDef serve fill:#13233A,stroke:#13233A,color:#F6F5F0
    class A,B data
    class C,D,E,F model
    class G,H serve
```

## Contents

[System requirements](#system-requirements) · [Installation](#installation) · [Getting the data](#getting-the-data) · [Configuration](#configuration) · [Running the pipeline](#running-the-pipeline) · [The API](#the-api) · [The dashboard](#the-dashboard) · [Docker Compose](#docker-compose) · [Tests](#tests) · [Documentation](#documentation) · [Team](#team) · [Licence](#licence)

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
- **The repository's licence (all rights reserved, see [LICENSE](LICENSE)) covers our code only,** not the datasets. The champion model and its decile table are adapted from the Criteo data, so they are shared under CC BY-NC-SA 4.0 (see [Getting the exported champion](#getting-the-exported-champion)).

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

1. **Download `netlift-champion.zip`** from the [`champion-v1` release](https://github.com/mahmoud-nadeem/netlift/releases/tag/champion-v1). It is the release's only file, and the release notes carry its SHA-256.
2. **Check the zip and unpack it:**

   ```powershell
   (Get-FileHash netlift-champion.zip -Algorithm SHA256).Hash
   Expand-Archive netlift-champion.zip -DestinationPath artifacts
   ```

   The hash must match the one in the release notes. Afterwards, `artifacts\champion\manifest.json` must exist.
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
| [Aliaa Gomaa](https://github.com/aliaaelrefaey) | Data engineering and experiment validity |
| [Mohammed Sherif](https://github.com/mohamedshrief44) | Uplift modelling core and the dashboard |
| [Mahmoud Nadeem](https://github.com/mahmoud-nadeem) | Advanced models and experiment tracking; team leader |
| [Ali Alaa](https://github.com/Ali-Alaa-Salah) | Evaluation, statistics and the decision layer |
| [Mazen Mahmoud](https://github.com/MazenSr) | MLOps, backend and deployment |

## Licence

Copyright © 2026 the NetLift team. **All rights reserved**: see [LICENSE](LICENSE). The repository is public so that
DEPI can evaluate it and readers can see the work; it grants no right to copy, modify or reuse the code. The
champion model and its decile table are shared under CC BY-NC-SA 4.0, as the Criteo dataset's licence requires
(see [Data and licences](#data-and-licences)). The datasets keep their own licences.
