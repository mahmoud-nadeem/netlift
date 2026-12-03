# NetLift Architecture

**Task:** T47 · **Issue:** [#59](https://github.com/mahmoud-nadeem/netlift/issues/59)  
**Owner:** Mazen Mahmoud · **Partner/reviewer:** Mahmoud Nadeem  
**Milestone:** M4 — System Analysis and Design  
**Document status:** Semester delivery architecture following the 28 November 2026 scope decision. The M5 and final-presentation deployment uses Docker Compose: two services/containers built from one application image. The champion is a separately exported, read-only mounted artifact; it is not baked into the image.

> **Status convention.** “On `main`” refers to code delivered by merged pull requests. “Target implementation” refers to work described by an open implementation PR. “Not built this semester” means excluded from the M5/final-presentation deliverable. The Compose target is defined in T59 PR [#131](https://github.com/mahmoud-nadeem/netlift/pull/131).

## 1. Purpose and scope

NetLift is a causal decision system for incremental-profit optimization. It estimates conditional average treatment effects (CATE) from randomized-experiment data and converts uplift estimates into campaign decisions under cost, margin, budget, suppression and abstention rules.

The system is API-first. FastAPI owns scoring and decision behavior; the Streamlit dashboard is a client of that API, not a second implementation of the model or decision logic. The semester deployment uses Docker Compose with two services: an API container and a dashboard container. Both containers use the same Docker image. The champion model is supplied separately as a versioned artifact folder mounted read-only into the API container.

The project uses historical randomized datasets. It does not operate a live campaign or observe new production outcomes.

### 1.1 In-scope semester capabilities

- Validate and prepare the Criteo-UPLIFT and Hillstrom randomized-experiment data.
- Train and evaluate uplift estimators against random, blanket and response-model baselines.
- Use Optuna to select uplift-model parameters with training-split out-of-fold Qini, stratified on the joint `(treatment, outcome)` key; use validation for reporting only.
- Use `causalml`'s `UpliftRandomForestClassifier` as the T57 uplift-forest champion estimator. Use scikit-uplift as the source of the reported Qini, AUUC and uplift@k metrics.
- Report evaluation results with bootstrap confidence intervals and negative-control results.
- Serve the six API endpoints in Specification §35 through the T45 FastAPI contract, reusing the frozen T36 scoring response.
- Provide the Streamlit dashboard as an API client. The dashboard implementation is on `main` through T62 PR [#127](https://github.com/mahmoud-nadeem/netlift/pull/127).
- Run the API and dashboard as two Docker Compose services/containers built from the same Python 3.12 image, as specified by T59 PR [#131](https://github.com/mahmoud-nadeem/netlift/pull/131).
- Export the approved champion from the MLflow registry into `artifacts/champion/`, verify its manifest/checksums, and mount that folder read-only into the API container. The model is not baked into the Docker image.
- Support an explicit mock mode: without the champion bundle enabled, the API serves the T45 mock and marks mocked responses as mock.
- Keep existing GitHub Actions CI unchanged.

### 1.2 Outside the current semester scope

- Live drift calculations. The frozen `/monitor/drift` endpoint remains present but returns a clearly labelled mock response.
- The neural CATE estimator (T63), including PyTorch, TARNet and Dragonnet.
- A permanent randomized holdout on live campaign traffic, delayed outcome ingestion, continuous causal-effect measurement, and live campaign delivery to an external execution system.

The historical randomized control arm is used for offline evaluation. It is not a new live holdout, and the semester demo does not claim production campaign lift.

### 1.3 Repository implementation state

The current `main` branch includes the T45 FastAPI implementation and six-endpoint contract from PR [#112](https://github.com/mahmoud-nadeem/netlift/pull/112) (merged), and the Streamlit dashboard from PR [#127](https://github.com/mahmoud-nadeem/netlift/pull/127) (merged).

The T57 model-search work is tracked by PR [#122](https://github.com/mahmoud-nadeem/netlift/pull/122): its uplift-forest family uses `causalml.inference.tree.UpliftRandomForestClassifier`. The T59 champion-backed API integration, champion export utility, Dockerfile and Compose definition are tracked by PR [#131](https://github.com/mahmoud-nadeem/netlift/pull/131). This architecture describes the combined M5 target after those implementation changes are integrated; it does not imply that an open PR is already part of `main`.

When no champion model directory is configured, the API retains the deterministic T45 mock service. With the exported champion enabled, T59 loads the model from the mounted folder; it does not connect to MLflow at request time. `/policy/simulate` and `/monitor/drift` remain mock-backed for this semester, and their responses must identify that status.

## 2. Problem-to-architecture overview

The system must answer: *whose outcome changes because the campaign contacts them?* It must not substitute a response-probability ranking for an uplift estimate.

| Problem or constraint | Architectural response |
|---|---|
| Individual treatment effects are not directly observed | Train and evaluate with randomized-experiment data; estimate uplift and report uncertainty. |
| Treatment and control groups can be unbalanced | Preserve the joint treatment/outcome split and check randomization integrity before training. |
| Post-treatment variables can leak the answer | Enforce feature contracts and forbidden-column checks before training or scoring. |
| A score is not yet a business action | Keep campaign economics, policy rules, suppression and abstention in the decision layer. |
| Model evidence must be reproducible | Track experiments and registered model versions in MLflow; export a checksum-verified champion bundle for serving. |
| The dashboard must not own ML logic | Streamlit calls the FastAPI service over the Compose network; scoring and decision logic remain in the API. |
| The serving machine must not need the training workspace | Publish the champion bundle separately as a versioned release ZIP; the clean machine does not need the developer's `mlflow.db`. |
| The semester deployment must stay small | Build one image and run two Compose services/containers from it: `api` and `dashboard`. |
| A release must be reversible | Roll back the image and its matching champion folder as a pair. |

## 3. Architecture principles

1. **Causal validity before model performance.** Randomization integrity, leakage checks and split integrity are gates, not optional monitoring.
2. **One contract across producers and consumers.** The feature/fold, metric and scoring interfaces are defined in `docs/design/interfaces.md`; HTTP request/response behavior is documented in `docs/design/api-contract.md`.
3. **Separate scoring from presentation.** FastAPI owns inference and decision behavior. Streamlit consumes the API and does not reproduce the model or verdict rules.
4. **Preserve abstention.** `insufficient_evidence` and `insufficient_control_data` are explicit outcomes. Both map to `no_action`; neither becomes a directional recommendation.
5. **Keep offline evaluation separate from serving.** Training, Optuna search, model registration and champion export are offline steps. The API does not train, tune or query MLflow on every request.
6. **Do not bake the champion into the image.** Export it into `artifacts/champion/`, publish the versioned release ZIP, and mount the folder read-only into the API service when `NETLIFT_CHAMPION=1` is set.
7. **Use two services from one image.** `api` runs Uvicorn on port 8000; `dashboard` runs Streamlit on port 8501. They are separate containers, not two processes in one container.
8. **Make mock behavior explicit.** If the champion bundle is not enabled, the API uses the T45 mock and marks mock responses. A mock must never be presented as a champion score, measured drift or a completed policy simulation.
9. **Preserve the T36/T45 API contract.** Reuse the frozen `ScoringResponse` and `Driver` types and the six existing endpoint paths. Do not create a second scoring schema.

## 4. Layered architecture

| Layer | Responsibility | Technology / implementation status |
|---|---|---|
| Presentation | Campaign overview, customer scoring, model information and API-backed views | Streamlit dashboard; delivered on `main` by T62 PR #127. |
| API / transport | HTTP boundary, request validation, response serialization and OpenAPI | FastAPI, Pydantic and Uvicorn; delivered on `main` by T45 PR #112. |
| Application / decision | Score orchestration, campaign cost/margin inputs, verdicts, suppression and abstention | T55 decision layer and T59 champion-service integration; implementation tracked by PR #131. |
| ML / evaluation | Feature preparation, baseline models, uplift estimators, metrics and bootstrap evaluation | pandas, NumPy, PyArrow, scikit-learn, LightGBM, `causalml`, scikit-uplift, SciPy and statsmodels. `causalml` supplies the uplift-forest estimator; scikit-uplift supplies the reported uplift metrics. |
| Experiment / model lifecycle | Reproducible runs, Optuna trials, metrics, artifacts and champion registration/export | MLflow and Optuna; export is performed offline by `scripts/export_champion.py`. |
| Runtime / delivery | Build one image and run the API and dashboard services | Docker (`python:3.12-slim`) and Docker Compose; deployment definition tracked by T59 PR #131. Existing GitHub Actions CI remains unchanged. |

The API is a transport/application boundary, not a second implementation of model or evaluation logic. The dashboard calls the API and must preserve the T36 scoring response contract.

## 5. Technology stack

The table distinguishes the technologies used by the semester implementation from items explicitly cut or deferred. A package being pinned in `requirements.txt` does not by itself make it part of the shipped architecture.

| Area | Technology | Role and status |
|---|---|---|
| Language/runtime | Python 3.12 | Project runtime; the Docker base is `python:3.12-slim`. |
| Tabular data | pandas, NumPy, PyArrow / Parquet | Dataset loading, transformations and tabular artifacts. |
| Classical ML | scikit-learn, LightGBM | Retained response-model baselines and base learners for T- and X-learners. |
| Uplift estimator | `causalml.inference.tree.UpliftRandomForestClassifier` | T57 uplift-forest estimator and selected champion family; implemented in `src/netlift/models/uplift_search.py` and tracked by PR #122. |
| Uplift evaluation | scikit-uplift | Source of reported Qini, AUUC and uplift@k metrics, under the project's frozen evaluation conventions. |
| Statistics | SciPy, statsmodels | Bootstrap intervals and statistical checks. |
| Hyperparameter search | Optuna | Selects uplift-model parameters using training-split OOF Qini as described in §5.2; trial metadata is tracked in MLflow. |
| Experiment tracking / registry | MLflow | Run parameters, metrics, artifacts and champion registration. Local development uses `MLFLOW_TRACKING_URI=sqlite:///mlflow.db`; the running Compose services load the exported champion folder and do not require a live MLflow server. |
| Visualization | Matplotlib, Seaborn | Existing analysis and report figures. The dashboard uses Streamlit's supported display/chart components. |
| API | FastAPI, Pydantic, Uvicorn | T45 HTTP service, request/response validation and OpenAPI contract; merged through PR #112. |
| Dashboard | Streamlit | API client; dashboard implementation merged through PR #127. |
| Container | Docker | One image based on `python:3.12-slim`; it contains the API and dashboard code/runtime but not the champion model artifact. |
| Orchestration | Docker Compose | Starts `api` and `dashboard` as two containers using the same `netlift:latest` image; `dashboard` waits for the API health check. |
| CI | GitHub Actions | Existing pull-request and `main` quality checks; unchanged by the Compose deployment. |

### 5.1 Runtime, tracking and local deployment conventions

- **Local development:** Python 3.12 in `.venv`; install the pinned runtime and development dependencies as documented in `docs/environment.md`.
- **Local experiment tracking:** MLflow uses `MLFLOW_TRACKING_URI=sqlite:///mlflow.db`. `mlflow.db` and `mlartifacts/` are local experiment-tracking files. They are used by the training/export workflow, not required on a clean machine that receives the published champion bundle.
- **Champion export:** run `python scripts/export_champion.py` in the authorized environment that can access the registered champion and its matching validation artifacts. The script writes `artifacts/champion/`; `--zip` also writes a ZIP and SHA-256 file. The release artifact is distributed as `champion-v1`.
- **Compose with the mock:** `docker compose up --build` builds/starts the `api` and `dashboard` services. When `NETLIFT_CHAMPION` is unset, the API uses the T45 mock and identifies mocked responses as mock.
- **Compose with the champion:** place the verified `champion-v1` release contents in `artifacts/champion/`, set `NETLIFT_CHAMPION=1`, and run `docker compose up --build`. Compose mounts the folder read-only; the service loads the model from that folder. If the champion switch is enabled but the required manifest/bundle is missing or invalid, startup fails rather than silently falling back to mock mode.
- **CI:** the existing GitHub Actions workflow remains unchanged. Its current Python 3.12 checks include Ruff, formatting, mypy, pytest and environment verification. Docker Compose is the M5/final-presentation runtime, not a replacement for CI.

### 5.2 Uplift-model tuning and validation boundary

For uplift-estimator hyperparameter tuning, the Optuna objective is the **Qini coefficient computed from out-of-fold predictions inside the training split**.

- Create the folds from the training split only.
- Stratify the folds on the joint `(treatment, outcome)` key so each fold preserves the treatment/outcome strata.
- Compute each trial's Qini objective from the out-of-fold predictions for those training rows. Validation rows must not be passed to the Optuna objective or used to rank Optuna trials.
- Use the validation split for post-tuning reporting and comparison only.
- Keep the locked test split sealed until the one-time T70 procedure. It may only be opened through `LockedTestSplit.open(reason)` with the required reason and audit trail.
- Log Optuna trials, parameters and objective values to MLflow; report the number of trials for each model family.

**Do not conflate this uplift-estimator objective with the response-model baseline protocol.** ADR 0005 (`docs/decisions/0005-response-model-tuning.md`) defines the response-model baseline's primary tuning objective as treated-row OOF log loss, with OOF Qini as a sensitivity objective. That is a separate baseline protocol, not a reason to tune uplift estimators on validation data.

## 6. Component architecture

The component view separates offline model development and champion export from the two request-time Compose services. The API can load the exported champion or retain the explicitly labelled T45 mock.

```mermaid
flowchart TB
    Analyst["Analyst / dashboard user"]

    subgraph Offline["Offline training and champion export"]
        Data["Criteo / Hillstrom randomized data"]
        Train["Training pipeline<br/>data validation · leakage audit<br/>joint (t, y) split"]
        Tune["Optuna search<br/>OOF Qini on training only"]
        Forest["causalml<br/>UpliftRandomForestClassifier"]
        Metrics["scikit-uplift<br/>Qini · AUUC · uplift@k"]
        Registry["MLflow Model Registry"]
        Export["scripts/export_champion.py"]
        Bundle["artifacts/champion/<br/>model · decile table · manifest<br/>checksums · licence"]
        Data --> Train --> Tune --> Forest --> Registry
        Train --> Metrics
        Registry --> Export --> Bundle
    end

    subgraph Compose["Docker Compose — two services, one image"]
        subgraph APIContainer["api container · netlift:latest · port 8000"]
            API["Uvicorn / FastAPI<br/>six T45 endpoints<br/>/health"]
            Champion["Champion service<br/>NETLIFT_CHAMPION=1"]
            Mock["T45 mock service<br/>explicitly marked mock"]
            API --> Champion
            API -. "champion loading disabled" .-> Mock
        end
        subgraph DashboardContainer["dashboard container · same image · port 8501"]
            UI["Streamlit dashboard"]
        end
        Volume[("Read-only mount<br/>/app/champion")]
        Bundle -. "mount artifacts/champion/:ro" .-> Volume
        Volume --> Champion
        UI -->|"NETLIFT_API_URL=http://api:8000"| API
    end

    Analyst -->|"HTTP localhost:8501"| UI
    Analyst -->|"HTTP localhost:8000"| API
```

### 6.1 Request-time responsibilities

1. The dashboard calls the API over the Docker Compose network at `http://api:8000`. A developer or local API client can call `http://localhost:8000`; the dashboard is available at `http://localhost:8501`. These local demo endpoints use HTTP, not HTTPS.
2. Pydantic validates the fixed request fields; the feature contract rejects forbidden treatment, outcome and post-treatment columns.
3. When `NETLIFT_CHAMPION=1` is set and the verified champion folder is mounted, the API loads the model and decile table from the read-only folder. When the switch is unset, it uses the T45 mock service. If the switch is enabled but the bundle is missing or invalid, application startup fails instead of silently switching to mock mode.
4. The champion scoring service predicts uplift, assigns the customer's decile, and applies the decile interval and abstention rules. Mock responses must identify themselves as mock (including the `X-NetLift-Mock` scoring response header and mock metadata on the other endpoints); they must not be represented as model output.
5. The API returns the frozen T36 `ScoringResponse`. When the champion is active, `model_version` identifies the version in the mounted bundle and is returned by `/model/info` and every score.
6. The dashboard renders API responses and does not run a separate estimator, decision layer or replay simulator.

The API retains the two abstention verdicts, `insufficient_evidence` and `insufficient_control_data`; both return `recommendation = "no_action"`. A non-confident result must not be converted into `contact` or `suppress`.

### 6.2 API contract and mock boundaries

The service exposes exactly the six T45 / Specification §35 endpoints:

| Method | Path | Semester behavior |
|---|---|---|
| `POST` | `/score` | Uses the champion when enabled; otherwise returns an explicitly marked T45 mock score. |
| `POST` | `/score/batch` | Scores a batch with the active service; mock mode is identified in response metadata/summary. |
| `POST` | `/policy/simulate` | Endpoint retained for contract compatibility; campaign-policy simulation is cut for this semester, so the response remains a labelled mock. |
| `GET` | `/model/info` | Returns the active model/version information and clearly identifies mock versus registry-backed mode. |
| `GET` | `/monitor/drift` | Endpoint retained for contract compatibility; real drift monitoring is not built this semester, so the response remains a labelled mock. |
| `GET` | `/health` | API health check used by Docker Compose readiness ordering. |

T45 reuses `netlift.api.schema.ScoringResponse` and `Driver`; it does not define a second scoring schema. `ScoringResponse` already contains `model_version`, so no new scoring-response field is required. When the champion is active, the same bundled version must appear in `/model/info`, every `/score` response, every row returned by `/score/batch`, and the batch summary. In mock mode, response metadata must make the mock status explicit.

`POST /policy/simulate` accepts `data_slice="validation"` only under the T45 replay-safety contract. Requests for `train`, `test` or `locked_test` are rejected. This endpoint does not open the locked test split. The locked test split is opened once through `LockedTestSplit.open(reason)` under the T70 procedure.

The simulator itself is not delivered in M5. ADR 0002 continues to govern any future recorded replay: recorded runs and retraining remain offline jobs, not API-triggered actions. The six-path API contract is retained without claiming that the cut simulator is implemented.

### 6.3 Offline training and champion export

The offline pipeline validates source data, checks randomization integrity, audits leakage, creates the joint stratified split and fits preprocessing on training data. T57 selects and registers the champion using `causalml.inference.tree.UpliftRandomForestClassifier`. scikit-uplift is the source of the reported Qini, AUUC and uplift@k metrics under the project's evaluation conventions.

The champion is registered in MLflow. `scripts/export_champion.py` runs in the authorized environment that can access that registered model version and its matching validation artifacts. It writes `artifacts/champion/` with:

- `model/`: the exported MLflow `pyfunc` model and required inference assets;
- `decile_table.json`: validation decile edges, uplift intervals and control-event counts used by the decision service;
- `manifest.json`: registered model name/version, source run ID, feature columns, threshold, validation metadata and SHA-256 checksums;
- `LICENSE-MODEL.md`: the champion's applicable dataset/model licence and citation.

The exporter resolves the champion alias to one exact model version and verifies that the validation score/outcome artifacts belong to that model version. It refuses a mismatched artifact set. The locked test split is not read during export. The bundle contains no training rows, validation rows, scores or outcomes.

The same champion folder is packaged as the `champion-v1` release ZIP with its SHA-256 checksum. A clean machine downloads and verifies that release, then places the extracted folder at `artifacts/champion/`. It does not need the training machine's local `mlflow.db`, `mlartifacts/` directory or a live MLflow server.

The Compose API service mounts `./artifacts/champion` at `/app/champion` as read-only. Setting `NETLIFT_CHAMPION=1` enables `NETLIFT_MODEL_DIR` for that mount. The model is not copied into the Docker image and is not fetched dynamically at request time. The API's `/model/info` and every score report the model version in the mounted bundle.

## 7. Deployment architecture

### 7.1 Docker Compose semester deployment

The semester deployment is **one Docker image and two Docker Compose services/containers**:

- **Image:** built from `Dockerfile`, based on `python:3.12-slim`. It contains the application code and dependencies for both FastAPI and Streamlit. It does not contain the champion model bundle, datasets, `.env`, `mlflow.db`, `mlruns` or `mlartifacts/`.
- **`api` service/container:** starts Uvicorn for `netlift.api.app:app`, binds port 8000, and uses the Dockerfile health check against `http://127.0.0.1:8000/health`.
- **`dashboard` service/container:** uses the same image and runs `streamlit run dashboard/app.py` on port 8501. It sets `NETLIFT_API_URL=http://api:8000` and starts only after the API service is healthy.
- **Champion mount:** Compose mounts `./artifacts/champion` into `/app/champion` read-only. With champion loading disabled, the API serves the T45 mock. With `NETLIFT_CHAMPION=1`, startup requires a valid champion bundle and fails if `manifest.json` is missing.
- **Local access:** the API is at `http://localhost:8000` and the dashboard at `http://localhost:8501`. This is the local M5/final-presentation deployment, not an HTTPS cloud endpoint.
- **CI:** existing GitHub Actions checks remain unchanged.

This Docker Compose path is the T59 deployment target specified by PR [#131](https://github.com/mahmoud-nadeem/netlift/pull/131). The API and dashboard are separate containers even though they share one image.

### 7.2 Docker Compose deployment path

```mermaid
flowchart TB
    Developer["Developer / presenter"]
    Source["Repository source<br/>Dockerfile · src/ · dashboard/ · config/"]
    Build["docker compose up --build<br/>build netlift:latest once"]

    subgraph Compose["Docker Compose project"]
        subgraph API["api service / container"]
            APIRuntime["Uvicorn / FastAPI<br/>port 8000<br/>health check: /health"]
            ChampionSwitch["NETLIFT_CHAMPION=1"]
            Mock["T45 mock service<br/>responses marked mock"]
            APIRuntime --> ChampionSwitch
            APIRuntime -. "no champion enabled" .-> Mock
        end
        subgraph Dashboard["dashboard service / container"]
            Streamlit["Streamlit<br/>port 8501"]
            Env["NETLIFT_API_URL=http://api:8000"]
            Streamlit --- Env
        end
        ChampionDir[("artifacts/champion/<br/>mounted read-only at /app/champion")]
        ChampionDir --> ChampionSwitch
        Dashboard -->|"waits for api: service_healthy"| APIRuntime
    end

    User["Browser / local API client"]
    Developer --> Source --> Build
    Build --> API
    Build --> Dashboard
    User -->|"HTTP localhost:8501"| Streamlit
    User -->|"HTTP localhost:8000"| APIRuntime
```

### 7.3 Compose service mapping

| Service | Image | Command / process | Container port | Dependency / configuration |
|---|---|---|---:|---|
| `api` | `netlift:latest` built from `Dockerfile` | `uvicorn netlift.api.app:app --host 0.0.0.0 --port 8000` | 8000 | Docker health check calls `/health`; mounts `./artifacts/champion:/app/champion:ro`; `NETLIFT_CHAMPION=1` selects the champion. |
| `dashboard` | Same `netlift:latest` image | `streamlit run dashboard/app.py --server.port=8501 --server.address=0.0.0.0` | 8501 | Depends on `api` with `condition: service_healthy`; `NETLIFT_API_URL=http://api:8000`; dashboard health check is disabled rather than inheriting the API check. |

Compose starts both services with `docker compose up --build`. The dashboard is not placed behind a separate profile: it starts with the API and waits for API health. The same image is reused; there is no second dashboard image build.

## 8. Build, run, release and rollback

### 8.1 Existing CI

The current `.github/workflows/ci.yml` remains unchanged. On pull requests and pushes to `main`, it uses Python 3.12 on Ubuntu 24.04 and runs the existing quality checks:

1. Install `requirements-dev.txt` and the editable package.
2. `ruff check .`
3. `ruff format --check .`
4. `mypy src scripts dashboard`
5. `pytest -q`
6. `python scripts/verify_environment.py`

CI remains a quality gate. Docker Compose is the M5/final-presentation runtime; this architecture does not add cloud deployment stages to the existing CI workflow.

### 8.2 Local image and champion versioning

- Compose builds one local image named `netlift:latest` from the Dockerfile and reuses it for both services. The `latest` tag is acceptable for this single-machine demo; it is not treated as a permanent release identity.
- The champion is versioned separately from the image. The `champion-v1` release ZIP is accompanied by its SHA-256 checksum and contains the exported model folder and manifest.
- Before enabling the champion, verify the ZIP checksum and the manifest's per-file checksums. The manifest's registered model version must match the version displayed by `/model/info` and every scoring response.
- The Docker image must not contain the champion artifact, datasets, credentials, `.env`, `mlflow.db`, `mlruns` or `mlartifacts/`.
- For a future remote deployment, immutable image tags and a registry/promotion policy can be introduced with the hosting work. They are not prerequisites for the local Compose demo.

### 8.3 Run the semester deployment

From the repository root:

```bash
# Start both services; without an enabled bundle, the API uses the T45 mock.
docker compose up --build
```

To use the champion, first extract the verified `champion-v1` release ZIP so that the folder is `artifacts/champion/`, then set `NETLIFT_CHAMPION=1` before starting Compose. For example, in PowerShell:

```powershell
$env:NETLIFT_CHAMPION = "1"
docker compose up --build
```

The API is available at `http://localhost:8000`; the dashboard is available at `http://localhost:8501`. The dashboard calls `http://api:8000` over the Compose network. These local endpoints use HTTP. A clean machine needs Docker and the repository/image source plus the optional verified champion release ZIP; it does not need the original MLflow tracking database.

Useful checks after startup:

- `GET http://localhost:8000/health` — API health;
- `GET http://localhost:8000/model/info` — active model version or explicit mock status;
- `POST http://localhost:8000/score` — single-customer score from the champion or the labelled mock;
- open `http://localhost:8501` — Streamlit dashboard.

### 8.4 Rollback

The image and champion artifact are versioned separately, so rollback must restore the previous **pair**:

1. Stop the current Compose project.
2. Restore the previous known-good application image/tag (or rebuild the previous reviewed commit).
3. Restore the matching previous champion folder under `artifacts/champion/` and verify its checksum. Do not pair an older image with a different champion version unless that combination was explicitly tested.
4. Set `NETLIFT_CHAMPION=1` if the restored release uses a champion; otherwise leave it unset to return to the T45 mock.
5. Run `docker compose up` and verify `/health`, `/model/info`, a scoring request and the dashboard.
6. Confirm the returned `model_version` is the one in the restored manifest; in mock mode, confirm the API marks the responses as mock.

Because the model folder is mounted rather than baked into the image, restoring only the image is not a complete rollback. The previous image and matching champion folder must be retained together.

## 9. Reliability, observability and security

- **API health:** the API container health check calls `/health`; Compose starts the dashboard only after the API becomes healthy.
- **Mock transparency:** without the champion bundle enabled, the T45 mock is used. Mock responses and metadata must identify mock mode; synthetic scores are not measured champion output.
- **Model traceability:** `/model/info`, each `/score` response, each `/score/batch` row and the batch summary identify the champion version when the champion is active.
- **Artifact integrity:** `manifest.json` records model metadata and per-file SHA-256 checksums. The separate `champion-v1` ZIP also has a SHA-256 checksum; verify it before extraction/use.
- **API compatibility:** `/openapi.json` and `/docs` expose the T45 contract. The T36 `ScoringResponse` and `Driver` types and the six endpoint paths remain compatibility gates.
- **Mock-only capabilities:** `/policy/simulate` and `/monitor/drift` remain explicitly labelled mocks. No live replay, incremental-profit simulator or drift calculation is claimed for this semester.
- **Experiment tracking:** MLflow stores experiment runs and registered-model artifacts in the offline training/export workflow. A clean serving machine uses the exported champion ZIP and does not need `mlflow.db` or a live tracking server.
- **Local network boundary:** the Compose demo exposes HTTP ports 8000 and 8501 on the local machine. It is a presentation/development deployment, not a production HTTPS configuration.
- **Secrets:** credentials and connection settings must not be committed to Git or included in the image. Any credentials required for champion export are used only in the authorized export environment.
- **Data scope:** the semester demo uses approved historical data. Live customer/campaign data, a permanent live holdout and live campaign delivery are outside this deployment.
- **Future production security:** authentication, authorization, TLS termination, network restrictions, encryption/key management, backups and retention periods must be designed before exposing the application to real customer/campaign data.

## 10. Not built this semester

The following items are excluded from the M5/final-presentation implementation. They must not appear as active components in the semester architecture or deployment diagrams.

| Excluded item | Status / reason |
|---|---|
| T60 application scoring log (SQLAlchemy with SQLite) | Cut for this semester on 28 Nov. The local SQLite database `mlflow.db` remains only the MLflow experiment-tracking backend; it is not an application scoring log. |
| T61 campaign-policy simulator/replay with incremental-profit output | Cut for this semester on 28 Nov. The frozen `POST /policy/simulate` route remains a labelled mock for contract compatibility. |
| T61 SHAP explainability | The champion returns an empty `top_drivers` list. The T45 mock returns synthetic drivers (`f3` and `f7`). |
| Live drift-monitor calculations | Not delivered in this semester build; `GET /monitor/drift` remains a labelled mock. |
| PyTorch, TARNet and Dragonnet neural estimator | The neural CATE estimator (T63) was cut from the revised M5 scope. |
| XGBoost | Not part of the selected estimator path or Compose runtime. Remove an unused dependency pin separately if no remaining task needs it. |
| Plotly | Not part of the selected dashboard stack. |
| **Azure hosting: future work (decided 28 Nov).** | No Azure host or Azure deployment is part of the semester release. |
| Permanent randomized live holdout, delayed outcome ingestion and live campaign integration | Production-only capabilities; the semester work uses historical randomized experiments. |

## 11. Implementation constraints and hand-off checks

| Concern | Required check before the final presentation |
|---|---|
| Main-branch integration | Keep the merged T45 API (#112) and Streamlit dashboard (#127) on `main`; integrate the champion and Compose changes from T57/T59 before calling the end-to-end path complete. |
| Champion export | Run `scripts/export_champion.py` against the registered champion and that version's matching validation artifacts; reject version/hash mismatches. |
| Champion release | Publish the exported folder as the `champion-v1` release ZIP with its SHA-256; verify the checksum on the clean machine before extraction. |
| Compose image | Build the Python 3.12-slim image once and start both services from it. Confirm `api` is healthy before `dashboard` starts. |
| Champion switch | Test both paths: `NETLIFT_CHAMPION=1` with a valid read-only mounted folder, and unset/disabled champion mode with clearly labelled T45 mock responses. |
| Model version | Compare the manifest version with `/model/info`, individual scores and batch score outputs. |
| Local networking | Confirm API port 8000, dashboard port 8501, and `NETLIFT_API_URL=http://api:8000`; verify browser access uses the documented localhost HTTP URLs. |
| Frozen API boundary | Keep the six T45 endpoint paths, `ScoringResponse`, `Driver`, abstention behavior and validation-only simulation request boundary unchanged. |

Any change to the frozen scoring interface, model bundle contract or Compose service boundary must be recorded through the team's decision/PR process. Remote image distribution and production HTTPS are future work, not open choices needed to run the semester Compose demo.

## 12. Source alignment

This design follows the NetLift Project Specification, particularly:

- §4 — Complete System Workflow.
- §10–§15 — Decision policy, abstention, output schema, simulator, replay and production-only requirements.
- §18–§20 — Leakage, splitting and randomization integrity.
- §26 — Hyperparameter tuning under an uplift objective.
- §27–§34 — Evaluation, statistical significance, monitoring, experiment tracking and testing.
- §35 — Deployment architecture and six API endpoints.
- §36 — Technology stack.
- §37 — Repository structure.
- §57 — Final architecture diagram.

It also follows the current repository implementation and delivery decisions:

- T45 API implementation and six-endpoint contract, merged to `main` through PR [#112](https://github.com/mahmoud-nadeem/netlift/pull/112).
- T62 Streamlit dashboard, merged to `main` through PR [#127](https://github.com/mahmoud-nadeem/netlift/pull/127).
- T57 uplift-forest search and champion selection, tracked by PR [#122](https://github.com/mahmoud-nadeem/netlift/pull/122) and `src/netlift/models/uplift_search.py`.
- T59 Dockerfile, Compose services, champion service and exporter, tracked by PR [#131](https://github.com/mahmoud-nadeem/netlift/pull/131).
- `docs/design/interfaces.md` — frozen feature/fold, metric and scoring interfaces, including `ScoringResponse`.
- `docs/design/api-contract.md` — T45 six-endpoint contract and validation/replay boundary.
- `docs/decisions/0002-replay-runs-as-offline-jobs.md` — recorded replay and retraining remain offline jobs.
- `docs/decisions/0003-split-design.md` — split integrity and the joint treatment/outcome split.
- `docs/decisions/0005-response-model-tuning.md` — separate response-model baseline tuning protocol.
- The existing GitHub Actions workflow — retained without changes.
