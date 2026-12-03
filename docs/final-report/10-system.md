# 10. System

Owner: Mazen Mahmoud. Drafted by Mahmoud, reviewed by the owner.

## 10.1 Technical documentation

The technical documentation is in `docs/design/` and is not repeated here:

| Document | What it holds |
|---|---|
| [`architecture.md`](../design/architecture.md) (T47, #114, #141) | Layers, components, the Docker Compose deployment, build, release and rollback, and what is not built this semester |
| [`data-model.md`](../design/data-model.md) (T48, #109) | The ERD and the logical and physical schema: replay scenarios, campaigns, assignments, holdout membership, model versions, scoring runs, scores, outcomes and drift reports |
| [`api-contract.md`](../design/api-contract.md) (T45, #112) | The six endpoints, the frozen 11-field scoring response, errors, and the dashboard's sources |
| [`interfaces.md`](../design/interfaces.md) (T36, #92) | The three frozen interfaces: feature/fold, metric result, scoring response |

## 10.2 What changed since M4 (6 Nov)

- **Deployment: Docker Compose instead of Azure** (decision of 28 Nov):
  - one image, two services: `api` (Uvicorn, port 8000, health check) and `dashboard` (Streamlit, port 8501, starts once the API is healthy);
  - Azure is future work.

  (`architecture.md` §7, #114.)
- **The champion is exported, not baked into the image:**
  - `scripts/export_champion.py` writes the model, the decile table, a manifest with every file's SHA-256, and the licence;
  - the folder is mounted read-only, and `NETLIFT_CHAMPION=1` switches the API to it;
  - without it, the API serves the T45 mock, and every response says so;
  - the bundle holds no data rows (#131, in review).
- **The scoring service against the champion** (T59, #131) and the decision layer (T55, #131),
  in review. `/policy/simulate` and `/monitor/drift` stay labelled mocks.
- **The website at `/`** and the JSON planning mode of `/score/batch` (T77, #139, in review). The
  API keeps its six endpoints.
- **The scoring log (T60) was cut** from the plan on 28 Nov, so `data-model.md`'s scoring tables
  are not implemented on `main`. Aliaa's #142 (score logging) is in review.
- **Drift monitoring:** a PSI input-feature drift monitor is in #143 (T64, in review). On `main`,
  `GET /monitor/drift` is the T45 mock.
- **The SHAP explanations (T61) were cut,** so `top_drivers` stays empty.

## 10.3 The API

Six endpoints (`api-contract.md` §2):

- `POST /score`
- `POST /score/batch` (a ZIP by default; JSON with `Accept: application/json`, #139)
- `POST /policy/simulate` (mock)
- `GET /model/info`
- `GET /monitor/drift` (mock)
- `GET /health`

Every score returns the frozen 11-field `ScoringResponse`: customer ID, model version, uplift
score, the decile's 95% interval, decile, segment, expected incremental profit, recommendation,
verdict, drivers, and the time it was scored.

**The Compose run with the real champion** (29 Nov, a local merge of #131 and #122):

- `/health` reports live mode;
- `/model/info` returns version 1 and the five metrics;
- `/score` and `/score/batch` answer 200 with `X-NetLift-Mock: false`;
- the dashboard reaches the API.

That run found a float32/float64 mismatch that made every `/score` fail with a 500 (section 19).
The test record that Mazen asked for on #131 is in progress.
