# NetLift Architecture

**Task:** T47 · **Issue:** [#59](https://github.com/mahmoud-nadeem/netlift/issues/59)  
**Owner:** Mazen Mahmoud · **Partner/reviewer:** Mahmoud Nadeem  
**Milestone:** M4 — System Analysis and Design  
**Document status:** Target architecture for the semester deliverable. One-container deployment is planned; the Azure host is intentionally undecided. Nothing in this document claims that the dashboard or cloud deployment is already running.

> **Status convention.** “Current” means visible in the supplied repository/environment snapshot. “Planned” means assigned to a later implementation task. “Not built this semester” means excluded from the release architecture. The deployment diagram contains one Docker image, one container and one Azure host; the hosting service is left for the team to select.

## 1. Purpose and scope

NetLift is a causal decision system for incremental-profit optimization. It estimates conditional average treatment effects (CATE) from randomized-experiment data, converts uplift estimates into budget-aware targeting decisions, and evaluates candidate policies through simulated campaign replay.

The system is API-first. FastAPI owns scoring and policy behavior; the Streamlit dashboard is a client of that API, not a second implementation of the model or decision logic. For the semester deliverable, FastAPI and Streamlit are packaged in the same Docker image and run in one container on one Azure host. The host service is not selected by this document.

The project uses historical randomized datasets and simulated replay. It does not operate a live campaign or observe new production outcomes.

### 1.1 In-scope semester capabilities

- Validate and prepare the Criteo-UPLIFT and Hillstrom randomized-experiment data.
- Train and evaluate uplift estimators against random, blanket and response-model baselines.
- Report Qini, AUUC and uplift@k with bootstrap confidence intervals and negative-control results.
- Export the selected champion model from the MLflow Model Registry and include that versioned model artifact in the application image.
- Serve the six API endpoints in Specification §35 using the frozen T36 scoring response.
- Provide a Streamlit dashboard as a client of the FastAPI service. The dashboard implementation does not exist in the supplied repository snapshot; it is planned work (T62).
- Provide SHAP-based explainability as part of the campaign-policy simulator work (T61). SHAP is planned, not implemented in the supplied source snapshot.
- Persist application scoring records in SQLite through SQLAlchemy (T60), following the reviewer-directed semester replan.
- Run FastAPI and Streamlit from one Docker image in one container on one Azure host. The host service remains a team decision.

### 1.2 Outside the current semester scope

- A permanent randomized holdout on live campaign traffic.
- Live treatment-assignment logging and delayed outcome ingestion.
- A real-world conversion window and ongoing causal-effect measurement.
- Scheduled retraining or drift-triggered model promotion.
- Live campaign delivery to an external campaign execution system.
- Multiple Azure environments or a multi-service cloud topology.

A simulated replay over historical data is not a live campaign. The original randomized control arm provides the comparison group; replay does not create a new live holdout.

### 1.3 Current implementation snapshot

The supplied PR #132 source-branch archive contains the Python 3.12 dependency set, GitHub Actions CI, data and evaluation contracts, MLflow tracking conventions, and the frozen T36 scoring schema. It contains `src/netlift/api/schema.py`, but it does **not** contain the T45 FastAPI route/service implementation, `docs/design/api-contract.md`, or the T45 transport dependency pins.

Those transport components are supplied separately by T45 PR [#112](https://github.com/mahmoud-nadeem/netlift/pull/112). This architecture describes the intended combined target state after #112 is merged and the T47 branch is synchronized with `main`; it does not claim that the T45 implementation is present in the supplied PR #132 archive.

In the T45 implementation supplied separately, API responses are deterministic mocks. They do not yet load the MLflow champion model, execute the production replay implementation, persist real scoring records, or calculate real drift. The mock is for contract and integration testing only; it is not a model result.

The supplied PR #132 archive does not contain a Streamlit application, `Dockerfile`, container startup script, SQLAlchemy scoring-log implementation, or Azure deployment manifests. Those are planned implementation tasks, not current capabilities. The local MLflow SQLite tracking database described in `environment.md` is experiment-tracking storage; it is separate from the application scoring log planned for T60.

## 2. Problem-to-architecture overview

The system must answer: *whose outcome changes because the campaign contacts them?* It must not substitute a response-probability ranking for an uplift estimate.

| Problem or constraint | Architectural response |
|---|---|
| Individual treatment effects are not directly observed | Train and evaluate with randomized-experiment data; estimate uplift and report uncertainty. |
| Treatment and control groups can be unbalanced | Preserve the joint treatment/outcome split and check randomization integrity before training. |
| Post-treatment variables can leak the answer | Enforce feature contracts and forbidden-column checks before training or scoring. |
| A score is not yet a business action | Keep cost/margin policy, budget allocation, suppression and abstention in a distinct decision layer. |
| Model evidence must be reproducible | Track experiments and artifacts in MLflow; record the selected model version in the image and API responses. |
| The dashboard must not own ML logic | Streamlit calls the FastAPI contract; scoring and policy logic remain in the backend. |
| Historical data cannot demonstrate ongoing live lift | Use offline simulated replay; do not claim live effect monitoring or a permanent live holdout. |
| The semester deployment must stay small | Ship one Docker image, one container and one Azure host; do not introduce separate cloud services or environments. |
| A release must be reversible | Tag each image immutably and roll back by redeploying the previous image tag, including its bundled model version. |

## 3. Architecture principles

1. **Causal validity before model performance.** Randomization integrity, leakage checks and split integrity are gates, not optional monitoring.
2. **One contract across producers and consumers.** The feature/fold, metric and scoring interfaces are defined in `docs/design/interfaces.md`; HTTP request/response behavior is documented in `docs/design/api-contract.md`.
3. **Separate scoring from decisions.** The scoring engine estimates uplift and uncertainty; the decision layer applies campaign economics and eligibility rules.
4. **Preserve abstention.** `insufficient_evidence` and `insufficient_control_data` are explicit outcomes. Both map to `no_action`; neither becomes a directional recommendation.
5. **Keep recorded replay offline.** Recorded replay and retraining are command-line/offline jobs. The API does not add scenario-creation, reveal, training or recorded-replay endpoints.
6. **Package the exact model used by the service.** The champion model and its required preprocessing artifacts are exported from MLflow and copied into the Docker image at build time. The image's model version is returned by `/model/info` and every scoring response.
7. **Use one deployable runtime.** FastAPI and Streamlit run from the same image in the same container. No separate dashboard runtime or model-serving endpoint is part of this semester's topology.
8. **Keep scoring persistence distinct from experiment tracking.** T60's SQLAlchemy/SQLite scoring log is an application database; the local MLflow SQLite backend remains the experiment-tracking store.
9. **Preserve the T36/T45 API contract.** The serving integration must reuse the frozen `ScoringResponse` and `Driver` types and the six existing endpoint paths. It must not create a second scoring schema.

## 4. Layered architecture

| Layer | Responsibility | Technology / implementation status |
|---|---|---|
| Presentation | Campaign planner, policy comparison, model evidence and monitoring views | Streamlit; planned M5 work, not present in the supplied snapshot. |
| API / transport | HTTP boundary, request validation, response serialization and OpenAPI | FastAPI, Pydantic and Uvicorn; supplied separately by T45 PR #112, not present in the PR #132 source archive. |
| Application / decision | Score orchestration, cost/margin policy, budget allocation, suppression and abstention | Shared `src/netlift/decision/` package and T45 API service integration; production model-backed behavior is planned. |
| ML / evaluation | Feature preparation, retained baselines and uplift estimators, metrics, bootstrap and model evaluation | pandas, NumPy, PyArrow, scikit-learn, LightGBM, scikit-uplift, SciPy, statsmodels and planned SHAP (T61). `causalml` is limited to the Qini comparison utility described in §5. |
| Experiment / model lifecycle | Reproducible runs, trial metrics, artifacts and champion registration | MLflow and Optuna. The selected champion is exported from MLflow during image build; the running container does not fetch a model dynamically. |
| Scoring persistence | Application scoring records | SQLite accessed through SQLAlchemy; planned for T60. |
| Runtime / delivery | API and dashboard process packaging, quality checks and hosting | One Docker image, one container, one Azure host (service undecided); existing GitHub Actions CI remains unchanged. |

The API is a transport/application boundary, not a second implementation of model or evaluation logic. It calls shared package services and preserves the T36 scoring response schema.

## 5. Technology stack

The table lists technologies used by the supplied code/environment or explicitly added by the M5 implementation plan. A package being pinned in `requirements.txt` does not by itself make it part of the shipped architecture if no project code or scheduled task uses it.

| Area | Technology | Role and status |
|---|---|---|
| Language/runtime | Python 3.12 | Project runtime; `pyproject.toml` requires `>=3.12,<3.13`. |
| Tabular data | pandas, NumPy, PyArrow / Parquet | Dataset loading, transformations and tabular artifacts; present in the pinned runtime set. |
| Classical ML and uplift | scikit-learn, LightGBM, scikit-uplift | Retained baselines, tree-based learners and uplift estimators used by the project model code. |
| Qini comparison utility | causalml | Used by `scripts/qini_library_comparison.py` to compare Qini implementations against scikit-uplift; evaluation-contract tests also use its library identifier as provenance data. It is not imported by `src/netlift/models/` and is not part of the deployed estimator path. |
| Explainability | SHAP | Planned T61 capability for the campaign-policy simulator; pinned in the supplied requirements, but implementation is not present in the supplied PR #132 source archive. |
| Statistics | SciPy, statsmodels | Bootstrap intervals and statistical checks; pinned runtime dependencies. |
| Hyperparameter search | Optuna | Tuning uplift estimators with the training-split OOF Qini objective described in §5.2; trials are tracked in MLflow. |
| Experiment tracking / registry | MLflow | Run parameters, metrics, artifacts and champion registration. Local development uses `sqlite:///mlflow.db`; the deployed container receives an exported champion artifact rather than a live MLflow service dependency. |
| Visualization | Matplotlib, Seaborn | Existing analysis/report visualization dependencies. The dashboard can use Streamlit's supported display/chart components; Plotly is not part of the selected stack. |
| API | FastAPI, Pydantic, Uvicorn | T45 HTTP service, typed request/response validation and OpenAPI contract; supplied by PR #112 and expected in the combined T47 target branch, not pinned in the PR #132 source archive. |
| Dashboard | Streamlit | Planned M5 frontend; not installed and no dashboard implementation is present in the supplied snapshot. |
| Scoring log | SQLAlchemy with SQLite | Planned T60 application persistence. SQLAlchemy must be added and pinned when implemented. SQLite is the database engine; it is not PostgreSQL. |
| Container | Docker | One image containing FastAPI, Streamlit and the versioned champion model bundle; planned, with no Dockerfile in the supplied snapshot. |
| Azure runtime | One Azure application host | The single host that runs the container. The Azure service/provider is intentionally **not selected here** and requires a team decision. |
| CI | GitHub Actions | Existing PR and `main` checks remain unchanged: Ruff, formatting, mypy, pytest and environment verification. No new cloud services or deployment environments are introduced by this architecture. |

### 5.1 Runtime and environment conventions

- **Local development:** Python 3.12 in `.venv`; install from `requirements-dev.txt`, which includes `requirements.txt`.
- **Local experiment tracking:** MLflow uses `MLFLOW_TRACKING_URI=sqlite:///mlflow.db`. `mlflow.db` and `mlartifacts/` are local experiment-tracking files and are not copied into the application image.
- **CI:** the existing GitHub Actions workflow uses Ubuntu 24.04 and Python 3.12. It runs dependency installation, `ruff check .`, `ruff format --check .`, `mypy src scripts`, `pytest -q` and `scripts/verify_environment.py`. This workflow is retained unchanged.
- **Application scoring log:** T60 adds SQLAlchemy and a separate SQLite database for scoring records. It is not the MLflow tracking database.
- **Runtime image:** one Docker image contains the API, dashboard, their runtime dependencies, and the versioned champion model/preprocessing bundle. Training datasets, the MLflow tracking database and the full MLflow artifact store are not included.
- **Cloud:** one Azure host runs the one container. The exact Azure host service and its ingress/storage configuration are deliberately open.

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

The component view separates offline model development from request-time inference. The dashboard is a planned client; the T45 API skeleton exists but currently uses deterministic mocks.

```mermaid
flowchart TB
    Analyst["Analyst / dashboard user"]

    subgraph Offline["Offline training and evaluation"]
        Data["Randomized experiment data"]
        Train["Training pipeline<br/>validation · randomization checks · leakage audit<br/>joint (treatment, outcome) split"]
        Tune["Uplift tuning<br/>Optuna · training-only OOF Qini"]
        Evaluate["Validation reporting<br/>Qini · AUUC · uplift@k · intervals"]
        MLflow["MLflow tracking and Model Registry"]
        Data --> Train --> Tune --> Evaluate --> MLflow
    end

    subgraph Image["One application image / one container"]
        UI["Streamlit dashboard<br/>planned; not implemented yet"]
        subgraph API["FastAPI service — T45 contract"]
            Endpoints["POST /score<br/>POST /score/batch<br/>POST /policy/simulate<br/>GET /model/info<br/>GET /monitor/drift<br/>GET /health"]
            Validate["Pydantic validation<br/>T36 response serialization"]
        end
        Decision["Application and decision layer<br/>policy · budget · cost · margin · abstention"]
        Scorer["Scoring adapter"]
        Model["Bundled champion model<br/>+ fitted preprocessing<br/>version embedded in image"]
        Log["SQLAlchemy"]
        SQLite[("SQLite scoring log<br/>T60")]
        UI -->|"API client"| Endpoints
        Endpoints --> Validate --> Decision --> Scorer --> Model
        Decision --> Log --> SQLite
    end

    MLflow -->|"export selected champion + version at image build"| Model
    Analyst --> UI
```

### 6.1 Request-time responsibilities

1. The dashboard or API client sends a single-customer, batch or policy-simulation request to FastAPI over HTTPS.
2. Pydantic validates the fixed request fields; the feature contract rejects forbidden treatment, outcome and post-treatment columns.
3. The service loads the champion model and fitted preprocessing artifacts bundled in the image. It does not query MLflow on every request.
4. The scoring engine estimates uplift and uncertainty.
5. The decision layer applies campaign cost, conversion margin, budget and eligibility rules, including suppression and abstention.
6. The service returns the frozen T36 `ScoringResponse`. Its `model_version` is the version bundled in the running image.
7. T60 persists the scoring record through SQLAlchemy into the application's SQLite database.

The API must retain the two abstention verdicts, `insufficient_evidence` and `insufficient_control_data`; both return `recommendation = "no_action"`. A non-confident result must not be converted into `contact` or `suppress`.

### 6.2 API contract and replay boundary

The service exposes exactly the six T45 / Specification §35 endpoints:

| Method | Path | Responsibility |
|---|---|---|
| `POST` | `/score` | Score one customer and return one T36 `ScoringResponse`. |
| `POST` | `/score/batch` | Score a JSON or CSV batch and return the score archive and summary. |
| `POST` | `/policy/simulate` | Return the four-policy what-if comparison under the frozen T45 request contract. |
| `GET` | `/model/info` | Return metadata and evaluation information for the champion bundled in the image. |
| `GET` | `/monitor/drift` | Return the latest drift report or the contract's explicit empty state. |
| `GET` | `/health` | Return service liveness/readiness. |

T45 reuses `netlift.api.schema.ScoringResponse` and `Driver`; it does not define a second scoring schema. `ScoringResponse` already contains `model_version`, so no new response field is required. The same bundled version must appear in `/model/info`, every `/score` response, every row returned by `/score/batch`, and the batch summary.

`POST /policy/simulate` accepts `data_slice="validation"` only while Q1 remains open. Requests for `train`, `test` or `locked_test` are rejected. The endpoint does not open the locked test split. The locked test split is opened once through `LockedTestSplit.open(reason)` under the T70 procedure.

Recorded replay and retraining remain offline jobs, logged to MLflow. The API does not add a recorded-replay endpoint or start a recorded run from the dashboard. The dashboard can display prepared replay results, but it does not own or initiate the offline replay process.

### 6.3 Offline training and model packaging

The offline pipeline validates source data, checks randomization integrity, audits leakage, creates the joint stratified split, fits preprocessing on training data, trains the retained baselines and uplift estimators, evaluates candidates, and registers the selected champion in MLflow.

At application-image build time, the release process must make the approved champion artifact available to the image builder. The local development default `MLFLOW_TRACKING_URI=sqlite:///mlflow.db` and local `mlartifacts/` directory are ignored workspace files; they are not committed and must not be assumed to exist on a clean remote builder.

The release/build environment must therefore use one of these explicit hand-off patterns:

- Run the export in an authorized environment that can read the configured MLflow tracking store **and** the artifact location recorded by the model version; or
- Export the approved model bundle in an authorized environment and provide that bundle as an explicit, versioned input to the image build.

The architecture does not select a shared MLflow hosting service or artifact-storage product. Whichever hand-off is implemented must provide read access to the registered model metadata and its actual artifact files; a tracking database connection without artifact access is insufficient. Any credentials are supplied securely to the build/export process and are not copied into the image.

The release hand-off must:

1. Identify the approved registered model name and exact model version selected by T57.
2. Export the model and all required fitted preprocessing/inference assets as one versioned bundle.
3. Include a manifest identifying the registered model name/version, source MLflow run ID, and checksums for the exported bundle (or its constituent artifacts).
4. Verify that the bundle is complete and that its manifest version matches the selected release version before the Docker build proceeds.
5. Copy the verified bundle and version metadata into the image.
6. Ensure `/model/info` and every scoring response report that exact packaged version.

The running application does not query MLflow or download/upgrade a model at request time. Do not copy `mlflow.db`, the full `mlartifacts/` directory, full experiment runs or training datasets into the image; only the selected deployable model bundle and required inference assets belong in it.

## 7. Deployment architecture

### 7.1 Semester deployment boundary

The semester target is **one Docker image, one container and one Azure host**:

- The image contains the FastAPI service, the Streamlit dashboard, the shared Python runtime and the versioned champion model/preprocessing bundle.
- FastAPI and Streamlit run as two application processes inside the same container. They are not deployed as separate runtimes.
- The selected Azure host provides the HTTPS entry point for the container. Its service name, port/ingress mapping and storage configuration are left for the team to decide.
- The application scoring log is a SQLite database accessed through SQLAlchemy inside the container.
- The existing GitHub Actions CI workflow remains unchanged.

The dashboard is not implemented in the supplied snapshot. This is the target packaging boundary for the T59/T60/T62/T64 implementation work, not a claim about the current repository state.

### 7.2 Single-container deployment path

```mermaid
flowchart TB
    Repo["GitHub repository<br/>reviewed commit"]
    CI["Existing GitHub Actions CI<br/>unchanged quality gate"]
    Registry["MLflow Model Registry<br/>approved champion + version"]
    Export["Release export<br/>model + preprocessing + manifest"]
    Build["Build one Docker image<br/>FastAPI + Streamlit + model bundle"]

    subgraph Azure["One Azure host — service selection intentionally open"]
        subgraph Container["One running container"]
            UI["Streamlit dashboard<br/>planned"]
            API["FastAPI service<br/>six T45 endpoints"]
            Model["Champion model + preprocessing<br/>packaged at build time"]
            SQLAlchemy["SQLAlchemy"]
            DB[("SQLite scoring log")]
            UI -->|"internal API client"| API
            API --> Model
            API --> SQLAlchemy --> DB
        end
        HTTPS["HTTPS ingress / host routing"]
        HTTPS --> UI
        HTTPS --> API
    end

    Repo --> CI
    Repo --> Build
    CI -. "successful existing checks are required" .-> Build
    Registry -->|"read approved version and artifacts"| Export
    Export -->|"verified versioned bundle"| Build
    Build -->|"deploy the image tag"| Container
    User["Analyst / API client"] -->|"HTTPS"| HTTPS
```

The build/release path is shown separately from the existing quality-check workflow: the current CI continues to run its existing checks and is not silently expanded into a cloud deployment pipeline. The image build consumes a reviewed repository commit and a verified champion bundle exported from MLflow. The release builder must have access to the selected model version's artifact files, either through a configured MLflow tracking/artifact location or through an explicit pre-exported bundle. The default local `mlflow.db` and `mlartifacts/` are not automatically available to a clean remote builder. The host service must be selected before the final ingress, port and persistent-storage settings can be implemented.

### 7.3 Hosting decision

This architecture deliberately does **not** recommend or name an Azure hosting product. The team will select one Azure host before deployment implementation is finalized. The selection must support the one-container deployment, HTTPS ingress to the dashboard and API, and the storage behavior required by the SQLite scoring log.

No second runtime, managed model endpoint, database service, object store, telemetry service or container registry is included in the semester topology.

## 8. Build, release and rollback

### 8.1 Existing CI

The current `.github/workflows/ci.yml` remains unchanged. On pull requests and pushes to `main`, it uses Python 3.12 on Ubuntu 24.04 and runs:

1. Install `requirements-dev.txt` and the editable package.
2. `ruff check .`
3. `ruff format --check .`
4. `mypy src scripts`
5. `pytest -q`
6. `python scripts/verify_environment.py`

This workflow is a quality gate. The supplied workflow does not currently build or deploy the Docker image; any image-release step is separate implementation work and must not be described as an existing CI capability.

### 8.2 Image and model versioning

1. Build from a reviewed commit that has passed the existing CI checks.
2. Make the approved champion's model metadata and artifact files available to the release builder, using an authorized MLflow export environment or an explicit pre-exported bundle. Do not assume a clean builder can read a developer's ignored local `mlflow.db` or `mlartifacts/` directory.
3. Export the selected model and fitted preprocessing artifacts into one versioned bundle with a manifest containing the registered model name/version, source run ID and artifact checksums.
4. Verify the bundle and confirm that the manifest version is the version approved for this release.
5. Copy the verified bundle into the Docker image. Do not include MLflow tracking databases, the full artifact store, or training datasets.
6. Tag the image immutably with both the source commit and model version, for example `netlift:git-<short-sha>-model-<version>`.
7. Do not use `latest` as the deployment identity.
8. Ensure `/model/info`, `/score`, and `/score/batch` report the exact model version packaged in that image.
9. Keep the previous known-good image tag available for rollback.

The model is not fetched dynamically at request time. A new champion requires a new image build and deployment, which keeps the code, inference assets and model version tied to one release artifact.

### 8.3 Deployment

1. Confirm the repository commit has passed the existing CI workflow.
2. Build the single Docker image with the approved champion artifact.
3. Deploy that image to the one Azure host selected by the team.
4. Configure HTTPS ingress and the container's application ports according to the selected host.
5. Configure the SQLite database path and verify the persistence behavior described in §8.4.
6. Run smoke tests for `/health`, `/model/info`, one `/score` request, a batch request and the Streamlit landing page.
7. Record the deployed image tag, Git commit and model version.

The exact hosting commands and ingress configuration are intentionally not specified until the host is selected. No separate development, test, staging or production Azure environments are assumed.

### 8.4 SQLite scoring-log persistence

T60 adds SQLAlchemy and writes application scoring records to a SQLite database located at a configured path inside the container. This database is separate from the local MLflow tracking database (`mlflow.db`).

A container's writable layer may not survive replacement of the container. Therefore, before deployment is accepted, the selected host must provide a durable mounted storage path for the SQLite file, or the team must explicitly accept that scoring records are ephemeral and document the export/retention behavior. This is a host capability requirement, not a reason to add PostgreSQL or another managed database to this architecture.

### 8.5 Rollback

Rollback is intentionally simple:

1. Keep the previous known-good immutable image tag.
2. When a release fails a health/scoring smoke test or causes an API contract regression, stop using the new image.
3. Redeploy the previous image tag.
4. Verify `/health`, `/model/info` and a scoring smoke test.
5. Confirm the returned `model_version` matches the model bundled in the restored image.

Because the model artifact is included in the image, redeploying the previous image restores the corresponding application code, preprocessing artifacts and champion model version together. Rollback does not require a separate live model-registry switch.

## 9. Reliability, observability and security

- **Health:** `/health` provides the T45 liveness/readiness contract. Production readiness must reflect whether the packaged model and required local dependencies are available; the current mock readiness response is not proof of production readiness.
- **API compatibility:** `/openapi.json` and `/docs` expose the FastAPI contract. The T36 schema and T45 endpoint tests remain compatibility gates.
- **Model traceability:** `/model/info` and every score identify the model version loaded from the image. The image tag identifies the matching Git commit and model version.
- **Scoring persistence:** SQLAlchemy writes to the SQLite scoring log. Its file path, mounted-storage durability, backup and retention behavior must be verified with the chosen host.
- **Statistical monitoring:** `/monitor/drift` is part of the API contract. The supplied T45 implementation is mocked; do not describe its mock response as calculated drift. Effect drift requires outcome feedback and a valid control comparison, which the historical-data demo does not provide live.
- **Experiment tracking:** MLflow stores experiment runs and model artifacts in the offline model workflow. Its local SQLite tracking backend is not the application's scoring log and is not a runtime dependency of every scoring request.
- **Secrets:** credentials and connection settings must be supplied through runtime configuration, not committed to Git. The host-specific secret mechanism remains open.
- **Data scope:** the semester demo uses approved historical/synthetic data. Live customer/campaign data, permanent holdout operations and live campaign delivery are outside this deployment.
- **Security boundary:** authentication, authorization, network restrictions, encryption/key management and data-retention periods must be specified before serving real customer or campaign data.

## 10. Not built this semester

The following technologies and deployment components are not part of the semester release architecture. They must not appear as active components in the deployment diagram or be presented as deployed services.

| Excluded item | Reason / status |
|---|---|
| PyTorch, TARNet and Dragonnet neural estimator | The neural estimator was cut from the revised M5 scope (T63). |
| XGBoost | It is pinned in the supplied `requirements.txt`, but no import is present in the supplied `src/` files and it is not part of the retained M5 stack. The dependency pin should be cleaned up separately if no remaining task requires it. |
| Plotly | Not pinned in the supplied environment and not selected for the dashboard. |
| Azure Machine Learning managed endpoint / `azure-ai-ml` | Not part of the one-container serving path. |
| Azure Blob Storage | Not part of the semester deployment; the champion artifact is copied into the image. |
| Azure Application Insights | Not part of the semester deployment. |
| PostgreSQL / managed PostgreSQL | Replaced for this semester's scoring log by SQLite through SQLAlchemy. |
| Azure Container Registry (ACR) | Not included in the chosen semester topology. The image delivery mechanism is finalized after the single host is selected. |
| Separate Azure development, test, staging and production environments | The semester uses local development, existing CI and one Azure deployment target only. |
| A second dashboard runtime or separate API runtime | FastAPI and Streamlit are packaged in the same image and run in one container. |
| Permanent randomized live holdout, delayed outcome ingestion and live campaign integration | Production-only capabilities; the current project demonstrates replay on historical randomized data. |

## 11. Open implementation constraints

These items must be resolved by the implementation tasks without expanding the architecture into additional services:

| Constraint | Required resolution |
|---|---|
| Azure host | The team selects one Azure host. This document does not recommend a product. |
| Ingress / application ports | Confirm the selected host can expose the Streamlit UI and FastAPI endpoints from the same container and document the route/port configuration. |
| SQLite durability | Confirm a durable mounted path is available for the scoring-log file, or explicitly accept/document ephemeral storage and export behavior. |
| Model export and artifact access | T57/T59 define the registered champion name/version and ensure the release builder can access its model and preprocessing artifacts, or receives a verified pre-exported bundle. Keep credentials out of the image and do not depend on ignored local MLflow files being present on a clean builder. |
| Image distribution | After host selection, define how the single image is imported or pulled by that host. No container registry product is selected by this architecture. |
| Streamlit implementation | T62 implements the dashboard as an API client; no dashboard code exists in the supplied PR #132 source archive. |
| SQLAlchemy dependency and schema | T60 adds and pins SQLAlchemy and defines the scoring-log persistence behavior. |

Any change to the frozen scoring interface, replay boundary, deployment boundary or protected-data rules must be recorded through the team's decision/PR process.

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

It also follows:

- T45 PR [#112](https://github.com/mahmoud-nadeem/netlift/pull/112) as the separate source of the FastAPI transport implementation, six-endpoint API contract and transport dependency pins; these are expected in the combined target branch after the required merge sequence.
- `docs/design/interfaces.md` — frozen feature/fold, metric and scoring interfaces, including `ScoringResponse`.
- `docs/design/api-contract.md` — T45 six-endpoint contract and validation/replay boundary.
- `docs/decisions/0002-replay-runs-as-offline-jobs.md` — recorded replay and retraining remain offline jobs.
- `docs/decisions/0003-split-design.md` — split integrity and the joint treatment/outcome split.
- `docs/decisions/0005-response-model-tuning.md` — separate response-model baseline tuning protocol.
- `docs/environment.md` — Python 3.12, pinned local dependencies and MLflow's local SQLite tracking backend.
- The existing GitHub Actions workflow — retained without changes.

**Tuning-source note:** the supplied Project Specification §26 contains a sentence saying “select on validation” after describing the training-split OOF Qini objective. This architecture follows the explicit reviewer instruction for T47/T57: validation is reporting-only for uplift-model tuning and is not used to optimize or rank Optuna trials. The project specification should be reconciled separately so that its wording does not contradict this implementation decision.

**Source-snapshot and scope note:** the supplied PR #132 archive's `docs/project-plan.md` still lists PostgreSQL for T60 and describes the T63 neural estimator as time-boxed with a cut condition. This architecture follows the later reviewer-directed T47 semester scope: SQLite through SQLAlchemy for the scoring log, the neural estimator cut, and SHAP retained as planned T61 work. The older planning rows should be reconciled separately rather than treated as evidence that these components are already implemented.

**Deployment status note:** the single-container topology is the planned semester target. The Azure host remains intentionally undecided; no Azure service, registry, database, telemetry product or separate cloud environment is selected by this document.
