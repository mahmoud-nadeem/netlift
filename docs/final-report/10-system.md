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
  - the bundle holds no data rows (#131, merged 4 Dec).
- **The scoring service against the champion** (T59, #131) and the decision layer (T55, #131),
  merged on 4 Dec. `/policy/simulate` and `/monitor/drift` stay labelled mocks.
- **The website at `/`** and the JSON planning mode of `/score/batch` (T77, #139, merged 5 Dec). The
  API keeps its six endpoints.
- **The scoring log (T60) was cut** from the plan on 28 Nov. Aliaa's #142 (merged 4 Dec) adds
  the SQLAlchemy models for `data-model.md`'s scoring tables and `log_scoring_run`, which records
  one scoring run and one score per customer, tested on SQLite. The Alembic migration, a
  PostgreSQL run and the wiring into the API are deferred, so the API does not log scores yet.
- **Configuration, logging and errors (T58, #132, merged 4 Dec):** `config/data.yaml` is
  validated on load, `setup_logging` reads its `logging` section, and the leakage audit runs as
  tests in CI and as `python -m netlift.data.leakage` on the real data (section 12.3).
- **Drift monitoring:** the PSI input-feature drift monitor (T64, #143, merged 5 Dec) builds a
  reference profile from the training split and compares a batch with it from the command line
  (`scripts/monitor_drift.py`, `docs/monitoring.md`). It is not wired into the API:
  `GET /monitor/drift` is still the T45 mock.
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

**The deployment test record** that Mazen asked for is in [#131's description](https://github.com/mahmoud-nadeem/netlift/pull/131), with
the full log. It was run on 3 Dec on `7f5a880` (#131 with `main` merged), Docker 29.9.3,
Compose 5.7.0:

- `docker compose config` and `build`: two services, the champion folder mounted read-only;
- a mock run: `/health` says `mock`, and `/score` answers 200 with `x-netlift-mock: true`;
- the mounted folder checked against the 10 files of `netlift-champion.zip` and every SHA-256
  in its manifest;
- a live run with `NETLIFT_CHAMPION=1`: `/health` says `live`, `/model/info` returns version 1,
  and `/score` answers 200 with `x-netlift-mock: false`;
- in both runs the dashboard answers 200 and reaches the API from its container.
