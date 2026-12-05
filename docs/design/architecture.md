# NetLift Architecture

**Task:** T73 · **Issue:** [#85](https://github.com/mahmoud-nadeem/netlift/issues/85)  
**Architecture origin:** T47 · **Owner:** Mazen Mahmoud · **Partner/reviewer:** Aliaa Elrefaey  
**Milestone:** M6 — Technical documentation  
**Status:** Final as-built description of the semester implementation on `main`, as checked on 5 December 2026.

> **Status vocabulary.** *Implemented* means the behavior is present in the repository's `main` branch. *Mock-backed* means an endpoint exists but returns deterministic illustrative data rather than executing the production computation. *Offline-only* means a script or training workflow runs outside request-time serving. *Future work* means it is not part of the semester runtime. A file or helper being present in the repository does not, by itself, mean it is integrated into the running application.

## 1. Purpose and system boundary

NetLift is a causal decision system for incremental-profit optimization. It estimates conditional average treatment effects (CATE) from randomized-experiment data and turns those estimates into customer-level campaign recommendations under campaign economics, budget, suppression, and abstention rules.

The system addresses the difference between predicting **who will convert** and estimating **whose outcome changes because of treatment**. Its target is the intention-to-treat (ITT) effect of randomized assignment, not the effect of post-assignment exposure. The Criteo `exposure` field and all outcome/treatment fields are excluded from model feature matrices.

The semester implementation is an offline-trained, API-served demonstration. It uses historical randomized datasets (Criteo-UPLIFT and Hillstrom), does not deliver a live campaign, and does not observe new production outcomes. A score or policy plan is not evidence of realized commercial lift.

### 1.1 Implemented semester capabilities

- Validate and preprocess the Criteo-UPLIFT and Hillstrom experimental datasets through the shared data pipeline.
- Build disjoint train, validation, and locked test splits. Training folds preserve the joint treatment/outcome strata; the test rows are guarded by the `LockedTestSplit` interface and the T70 opening procedure.
- Train response-model baselines and uplift estimators, including the T57 `causalml.inference.tree.UpliftRandomForestClassifier` search. Tune uplift estimators using training-split out-of-fold Qini; validation is for reporting and the decision-layer decile table.
- Evaluate uplift ranking with Qini, AUUC and uplift@k conventions, bootstrap uncertainty, and negative-control evidence where a corresponding report/run exists.
- Register model artifacts and experiment evidence in MLflow; export the chosen champion as a standalone bundle with a manifest and file checksums.
- Serve the champion through the FastAPI scoring service when `NETLIFT_MODEL_DIR` points to a valid exported bundle. The deterministic T45 mock remains available when no champion directory is configured.
- Provide single-customer and batch scoring, with input validation and optional batch campaign planning.
- Provide the Streamlit dashboard as an API client and a small web front-end served from `/` by the FastAPI application.
- Run the API and dashboard as two Docker Compose services/containers built from the same image.
- Run the T64 input-feature PSI utility offline against a training reference profile and an input batch.

### 1.2 Explicitly excluded or incomplete

- Live campaign execution, delivery integration, delayed outcome ingestion, and an always-on randomized holdout on production traffic.
- Automated retraining, scheduled monitoring, and Azure hosting for this semester.
- The T61 replay simulator and SHAP explanations. `POST /policy/simulate` remains a mock-backed compatibility endpoint; champion responses currently return an empty `top_drivers` list.
- Real drift calculations through `GET /monitor/drift`. The T64 feature-PSI script is a separate offline utility and is not connected to that endpoint. Score drift, effect drift and live data-quality monitoring are not active API features.
- Production authentication, authorization, rate limiting, secrets management, and internet-facing deployment hardening.
- The neural CATE estimator (T63), multi-treatment uplift, causal forests, and revenue uplift.

The project plan records the semester scope decisions. In particular, T60 scoring-log integration and T61 replay/SHAP were cut from the M5 deliverable. The repository retains some database models, a scoring-log helper, and tests; they must not be described as an active persistence path in the serving API.

## 2. Architecture principles

1. **Causal validity before predictive performance.** Randomization integrity, split integrity, and leakage checks are gates.
2. **One source of truth for each contract.** The feature/fold, metric, and scoring response interfaces are defined in `interfaces.md`; the HTTP boundary is defined in `api-contract.md`.
3. **One scoring implementation.** FastAPI owns model inference, decile lookup and verdict generation. The dashboard calls the API and does not reimplement those rules.
4. **Abstention is a valid result.** `insufficient_evidence` and `insufficient_control_data` produce `no_action`; neither is silently converted to `contact` or `suppress`.
5. **Offline training is separate from serving.** Training, Optuna search, model registration, and champion export are offline operations. The request-time API loads the exported model bundle and does not train or query MLflow for every request.
6. **The champion is an external artifact.** The champion bundle is exported and distributed separately from the Docker image, then mounted read-only into the API container.
7. **Mock behavior is explicit.** Mock data must be identified as mock and never presented as model predictions, measured policy outcomes, or measured drift.
8. **Preserve the frozen response schema.** Reuse T36 `ScoringResponse` and `Driver`; do not add planner-only fields to the eleven-field scoring response.

## 3. Logical architecture

### 3.1 Layers and responsibilities

| Layer | Responsibility | Current implementation |
|---|---|---|
| User interface | Campaign planning, scored-customer review, model evidence and monitoring views | Streamlit dashboard (`dashboard/`) and static/web front-end (`src/netlift/web/static/`) |
| HTTP transport | Request parsing, validation, serialization, OpenAPI and error envelopes | FastAPI, Pydantic and Uvicorn (`src/netlift/api/`) |
| Application/scoring | Select mock or champion adapter; orchestrate score, decile, verdict and economic calculations | `NetLiftService`, `MockNetLiftService`, `ChampionNetLiftService` |
| Decision layer | Decile assignment, uncertainty/abstention rules and batch campaign allocation | `src/netlift/decision/` (`deciles.py`, `verdict.py`, `costs.py`, `config.py`) |
| Data and feature contracts | Raw data validation, preprocessing, leakage prevention, split and fold contracts | `src/netlift/data/` |
| Modeling and evaluation | Response baselines, uplift estimators, search and uplift metrics | `src/netlift/models/`, `src/netlift/evaluation/` |
| Experiment/model lifecycle | Run metadata, metrics, model artifacts, registry and champion export | MLflow plus `scripts/export_champion.py` |
| Runtime and delivery | Container image, service orchestration and offline PSI utility | `Dockerfile`, `docker-compose.yml`, `scripts/monitor_drift.py` |

### 3.2 Offline model lifecycle

```mermaid
flowchart TD
    A["Criteo-UPLIFT / Hillstrom source data"] --> B["Schema validation and preprocessing"]
    B --> C["Leakage checks and joint (treatment, outcome) split"]
    C --> D["Train split: baselines and uplift estimators"]
    D --> E["Optuna: training-split OOF Qini objective"]
    E --> F["Refit selected model and evaluate on validation"]
    F --> G["MLflow experiment and model registry"]
    G --> H["scripts/export_champion.py"]
    H --> I["Champion bundle: model, decile table, manifest, checksums, licence"]
    I -. "versioned release artifact" .-> J["Serving environment"]
```

The validation decile table is built from the selected champion's validation predictions and outcomes. It records the score edges, treatment/control counts, conversion counts, ITT uplift, percentile interval, bootstrap settings, and control-event count used by the abstention rule. The locked test split is not used to construct this serving table.

MLflow is part of the offline workflow. Local experiment tracking uses `MLFLOW_TRACKING_URI=sqlite:///mlflow.db`. The clean serving environment needs the exported champion bundle, not the developer's local MLflow database.

### 3.3 Request-time component view

```mermaid
flowchart LR
    U["Analyst / reviewer"] -->|"Browser :8501"| UI["Streamlit dashboard\ncontainer"]
    U -->|"HTTP :8000"| WEB["FastAPI static web UI\nserved at /"]
    UI -->|"NETLIFT_API_URL=http://api:8000"| API["FastAPI / Uvicorn\nAPI container"]
    WEB --> API
    API --> SERVICE{"Champion configured?"}
    SERVICE -->|"yes"| CH["ChampionNetLiftService"]
    SERVICE -->|"no"| MOCK["MockNetLiftService"]
    BUNDLE[("Read-only champion mount\n/app/champion")]
    BUNDLE --> CH
    CH --> DEC["Decile table + verdict rules"]
    DEC --> API
    MOCK --> API
```

Both UI surfaces are clients of the API. The dashboard's `NETLIFT_API_URL` is set to `http://api:8000` inside the Compose network. A browser uses the published host ports.

### 3.4 Request path for a champion score

1. The caller sends `POST /score` or a row in `POST /score/batch`.
2. Pydantic validates the request shape and numeric inputs. The feature contract rejects treatment, outcome, exposure, spend and segment columns, non-numeric values, missing values, and infinities.
3. The service checks that the submitted feature names match the exported champion signature. Missing or unexpected model features are rejected; no silent imputation is performed by the endpoint.
4. The champion predicts one uplift value for the row.
5. The score is assigned to a decile using the validation-derived decile edges. The API retrieves that decile's interval and control-conversion count.
6. The verdict logic applies the configured minimum control-event threshold first, then interval direction:
   - control events below the minimum → `insufficient_control_data`, `no_action`, `unknown`;
   - lower interval bound above zero → `confident`, `contact`, `persuadable`;
   - upper interval bound below zero → `confident`, `suppress`, `sleeping_dog`;
   - otherwise → `insufficient_evidence`, `no_action`, `unknown`.
7. Expected incremental profit is calculated as `conversion_margin * uplift_score - contact_cost`. The response is serialized using the frozen T36 schema.

The decile interval is a **decile-level validation interval**, not a per-customer confidence interval. The `segment_label` is an inferred presentation label, not ground truth. `top_drivers` is empty in the current champion service because SHAP was cut.

## 4. Deployment architecture

### 4.1 Docker Compose topology

The semester deployment has two services and two containers built from one application image:

| Service | Container role | Port | Command |
|---|---|---:|---|
| `api` | FastAPI and static web app | `8000` | Uvicorn `netlift.api.app:app` |
| `dashboard` | Streamlit dashboard | `8501` | `streamlit run dashboard/app.py` |

The `dashboard` service depends on the API health check and reaches it by the Compose service name `api`. Both services use `netlift:latest`, built from the same `Dockerfile`.

```mermaid
flowchart TB
    subgraph HOST["Developer / demo machine"]
        BROWSER["Browser"]
        CHAMPION["artifacts/champion/\nexported release folder"]
        subgraph COMPOSE["Docker Compose project"]
            API["api container\nnetlift:latest\nUvicorn :8000"]
            DASH["dashboard container\nnetlift:latest\nStreamlit :8501"]
            API <--> |"internal HTTP"| DASH
            CHAMPION -. "read-only bind mount" .-> API
        end
        BROWSER -->|"localhost:8000"| API
        BROWSER -->|"localhost:8501"| DASH
    end
```

### 4.2 Champion and mock configuration

The container image does **not** contain the champion weights. `docker-compose.yml` mounts `./artifacts/champion` at `/app/champion` as read-only. It sets `NETLIFT_MODEL_DIR=/app/champion` only when the host variable `NETLIFT_CHAMPION` is set.

- **Mock demo:** leave `NETLIFT_CHAMPION` unset and run `docker compose up --build`. The API uses `MockNetLiftService`; responses are deterministic and marked as mock.
- **Champion demo:** place the verified exported bundle in `artifacts/champion/`, set `NETLIFT_CHAMPION=1`, then run `docker compose up --build`. The API reads `manifest.json`, `decile_table.json`, and the MLflow pyfunc model from the mounted folder.
- **Invalid champion configuration:** if `NETLIFT_MODEL_DIR` is set but `manifest.json` or other required bundle content is absent/invalid, application construction fails. It does not silently fall back to mock mode.

For PowerShell:

```powershell
$env:NETLIFT_CHAMPION = "1"
docker compose up --build
```

For Bash:

```bash
export NETLIFT_CHAMPION=1
docker compose up --build
```

The release must keep the image version and its matching champion bundle together. To roll back, restore the matching previous image and bundle as a pair.

### 4.3 Local endpoints

| URL | Purpose |
|---|---|
| `http://localhost:8000/health` | API readiness endpoint |
| `http://localhost:8000/docs` | Interactive OpenAPI documentation |
| `http://localhost:8000/openapi.json` | OpenAPI JSON document |
| `http://localhost:8000/` | Static/web front-end mounted by FastAPI |
| `http://localhost:8501/` | Streamlit dashboard |

These are local demo URLs over HTTP. The semester deployment is not an internet-facing production environment.

## 5. Technology stack

| Area | Technology | Role |
|---|---|---|
| Runtime | Python 3.12 | Shared development and container runtime |
| Tabular data | pandas, NumPy, PyArrow/Parquet | Data preparation and model artifacts |
| Classical ML | scikit-learn, LightGBM | Response baselines and base learners |
| Uplift forest | `causalml.inference.tree.UpliftRandomForestClassifier` | T57 uplift-forest candidate/champion family |
| Uplift metrics | scikit-uplift | Qini, AUUC and uplift@k evaluation metrics |
| Statistics | SciPy, statsmodels | Bootstrap and statistical utilities |
| Search | Optuna | Hyperparameter search; uplift search objective is training-split OOF Qini |
| Tracking/registry | MLflow | Runs, metrics, model registry and export source |
| API | FastAPI, Pydantic, Uvicorn | Request/response validation and HTTP serving |
| Dashboard | Streamlit | API-consuming dashboard |
| Visualization | Matplotlib, Seaborn, Streamlit charts | Offline reports and user-facing views |
| Container | Docker (`python:3.12-slim`) | One image for API and dashboard |
| Orchestration | Docker Compose | Two services/containers built from the shared image |
| CI | GitHub Actions | Existing Ruff, format, mypy, pytest and environment verification workflow |

A dependency being pinned in `requirements.txt` does not necessarily mean that its planned feature is enabled in the delivered request path. In particular, the presence of SHAP or other packages does not mean request-time SHAP explanations are active.

## 6. Interfaces and data contracts

The system retains the three frozen T36 interfaces:

1. **Feature matrix and folds:** numeric `X`, binary treatment `t`, binary outcome `y`, fold IDs, raw row IDs, and split metadata. Forbidden columns never enter `X`.
2. **Metric result:** the shared result shape for metric value, interval, settings, split and evaluation fingerprints.
3. **Scoring response:** the eleven-field `ScoringResponse` and nested `Driver` object, described in `interfaces.md` and `api-contract.md`.

The dashboard and both API modes consume these contracts. The planner's `reason`, `selected` and `policy_action` fields are batch-JSON presentation fields only; they do not extend `ScoringResponse`.

## 7. API surface and implementation status

The API exposes six business/health endpoints. The static website is mounted at `/` and does not add a seventh JSON API endpoint.

| Method and path | Implemented behavior | Boundary |
|---|---|---|
| `POST /score` | Champion prediction and validation-decile verdict when configured; deterministic mock otherwise | Champion scoring is real; the mock mode is explicitly illustrative |
| `POST /score/batch` | JSON-array or CSV input; validated batch; ZIP output by default; JSON planner output when requested | Champion scores are real when configured; planner requires the champion decile table; no scoring-log persistence |
| `POST /policy/simulate` | Stable response shape for a policy comparison | Mock-backed in this semester, including when champion scoring is enabled |
| `GET /model/info` | Model version/date/metrics | Champion metadata is bundle-backed; mock mode returns illustrative metrics |
| `GET /monitor/drift` | Drift-report response or explicit not-available state | Mock-backed; not connected to T64 PSI script |
| `GET /health` | Liveness/readiness and mode/model-loaded state | Reports whether the mock or champion adapter is ready |

## 8. Quality, operational and safety boundaries

- Feature validation occurs before scoring. A failed batch is rejected as a whole; partial score archives are not returned.
- The API's `ready` check returns HTTP `503` for business endpoints when the selected service is not ready.
- The API has no production authentication or authorization layer. Run it only in the intended local/demo environment.
- The champion folder is mounted read-only. It should be verified using the supplied manifest/checksums and distributed as a versioned artifact.
- MLflow is not a request-time dependency in the Compose service; the API loads the exported pyfunc artifact.
- The API does not persist each score in the current request path. `src/netlift/db/models.py` and `src/netlift/db/scoring_log.py` are not wired into the scoring routes; do not claim database-backed scoring audit logs.
- The T64 PSI command is an offline comparison of current input features against a reference built from training features. It does not imply scheduled drift monitoring or effect-drift measurement.
- Do not interpret mock metrics, mock simulation curves, or mock drift values as measured project outcomes.

## 9. Repository map

| Path | Responsibility |
|---|---|
| `src/netlift/api/app.py` | FastAPI app factory, route registration and static website mount |
| `src/netlift/api/models.py` | Pydantic transport models |
| `src/netlift/api/schema.py` | Frozen T36 scoring response and driver contracts |
| `src/netlift/api/service.py` | Deterministic mock service and service protocol |
| `src/netlift/api/champion_service.py` | Champion bundle loader and scoring adapter |
| `src/netlift/api/routes/` | Six endpoint routers |
| `src/netlift/api/batch_checks.py` | Batch feature checks and row-level planner reasons |
| `src/netlift/data/` | Dataset schemas, preprocessing, feature contracts and split pipeline |
| `src/netlift/decision/` | Decile table, verdict rules and cost-aware campaign planning |
| `src/netlift/db/` | SQLAlchemy schema and scoring-log helper prototype; not connected to API request flow |
| `scripts/export_champion.py` | MLflow champion export and bundle generation |
| `scripts/monitor_drift.py` | Offline feature PSI monitor |
| `dashboard/app.py` | Streamlit dashboard entry point |
| `docker-compose.yml` | API/dashboard services and read-only champion mount |
| `Dockerfile` | Shared Python 3.12 application image |

## 10. Traceability

- Architecture origin: T47, Issue [#59](https://github.com/mahmoud-nadeem/netlift/issues/59), PR [#114](https://github.com/mahmoud-nadeem/netlift/pull/114) (merged).
- API contract: T45, Issue [#57](https://github.com/mahmoud-nadeem/netlift/issues/57), PR [#112](https://github.com/mahmoud-nadeem/netlift/pull/112) (merged), with later batch-planner work in T77.
- Decision layer: T55, ADR [0009](../decisions/0009-decision-layer.md).
- Champion-backed serving and Compose: T59/T64, PR [#131](https://github.com/mahmoud-nadeem/netlift/pull/131) (merged).
- Dashboard: T62, PR [#127](https://github.com/mahmoud-nadeem/netlift/pull/127) (merged).
- Batch planner and web front-end: T77, described in the current route implementation and API contract.
