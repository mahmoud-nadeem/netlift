# NetLift API Contract

**Task:** T73 · **Issue:** [#85](https://github.com/mahmoud-nadeem/netlift/issues/85)  
**API origin:** T45 · **Owner:** Mazen Mahmoud · **Partner/reviewer:** Ali Alaa Salah  
**Status:** Final as-built HTTP contract on `main`, reconciled with the champion adapter, T77 batch planner and website mount as of 5 December 2026.

> **Runtime modes.** With no `NETLIFT_MODEL_DIR`, the API uses deterministic T45 mock responses. When `NETLIFT_MODEL_DIR` points to a valid exported champion bundle, single and batch scoring use the champion. `/policy/simulate` and `/monitor/drift` remain mock-backed in either mode. The API does not persist scores through the SQLAlchemy scoring-log helper.

## 1. Contract principles

1. The JSON API exposes exactly six endpoints from the T45 contract. The website mounted at `/` is a static/web UI and does not add a seventh JSON endpoint.
2. `netlift.api.schema.ScoringResponse` and `Driver` are the frozen T36 scoring interface. The response has exactly eleven fields.
3. Pydantic request models reject undeclared fields except where `/score` explicitly accepts flat feature columns and `/score/batch` parses its documented row formats.
4. The shared `validate_features()` contract is applied before scoring. Treatment, outcome, exposure, spend and segment data must not enter the model feature matrix.
5. Mock data is for UI integration and contract testing only. It is not a model prediction, measured policy result or measured drift calculation.
6. Batch validation is atomic: every input row is validated before the service scores any row.
7. The optional batch planner returns additional presentation/planning fields in the JSON batch envelope only. It does not change the T36 `ScoringResponse`.

## 2. Endpoint summary

| Method | Path | Request | Success response | Mode/status |
|---|---|---|---|---|
| `POST` | `/score` | One customer, numeric features, contact cost and conversion margin | One T36 `ScoringResponse` | Champion-backed or mock |
| `POST` | `/score/batch` | JSON array or raw UTF-8 CSV; optional planner query parameters | ZIP by default; JSON when requested with `Accept: application/json` | Champion-backed or mock; plan requires champion decile table |
| `POST` | `/policy/simulate` | Scenario, validation split, model version, seed, budget, cost and margin | Four-policy comparison response | Mock-backed, explicitly marked |
| `GET` | `/model/info` | None | Model identity/date and metric estimates | Bundle metadata for champion; illustrative mock otherwise |
| `GET` | `/monitor/drift` | None | Drift report or explicit not-available state | Mock-backed; not linked to PSI script |
| `GET` | `/health` | None | Readiness/mode/model-loaded state | Reports active service adapter |

FastAPI exposes the machine-readable contract at `/openapi.json` and interactive docs at `/docs`.

## 3. Shared scoring response — frozen T36 interface

`POST /score` returns one `ScoringResponse`. Each scored row in a batch uses the same eleven fields.

| Field | Type | Meaning |
|---|---|---|
| `customer_id` | string | Customer/row identifier supplied by the caller |
| `model_version` | string | Version label of the model or mock adapter |
| `uplift_score` | number | Estimated ITT-scale absolute probability difference: treatment-assignment outcome rate minus control-assignment outcome rate |
| `uplift_ci_95` | `[number, number]` | Decile-level 95% interval from the validation-derived decile table; it is not a per-customer interval |
| `decile` | integer, 1–10 | Ranking by predicted uplift; 1 is highest, 10 is lowest |
| `segment_label` | enum | `persuadable`, `sure_thing`, `lost_cause`, `sleeping_dog`, `unknown` |
| `expected_incremental_profit` | number | `conversion_margin * uplift_score - contact_cost` for the assumptions in the request |
| `recommendation` | enum | `contact`, `suppress`, `no_action` |
| `verdict` | enum | `confident`, `insufficient_evidence`, `insufficient_control_data` |
| `top_drivers` | array | Objects with `feature` and numeric `contribution`; currently empty for champion scoring because SHAP is out of scope |
| `scored_at` | ISO 8601 string | Timezone-aware timestamp serialized in UTC with `Z` suffix |

The contract invariants are enforced by `ScoringResponse`:

- A verdict other than `confident` must carry `recommendation = "no_action"`.
- `confident` requires the interval to exclude zero.
- `contact` requires the interval lower bound to be above zero.
- `suppress` requires the interval upper bound to be below zero (sleeping-dog rule).
- A `sleeping_dog` label never carries `contact`.
- `segment_label` is an inference for presentation, not an observed ground-truth class.
- A positive `uplift_score` of `0.03` means a three-percentage-point ITT difference, not a 3% relative lift.

The decision layer uses the decile's validation interval and the `min_control_events_per_decile` threshold from `config/decision.yaml` (10 in the checked-in configuration). The threshold is applied before checking the sign of the interval. The current champion adapter logs the decile control-event count and threshold in structured logs; it does not add a twelfth field to the response.

## 4. `POST /score`

### 4.1 Request format

Content type: `application/json`.

Preferred nested form:

```json
{
  "customer_id": "customer-001",
  "features": {"f0": 0.2, "f3": 1.5},
  "contact_cost": 5.0,
  "conversion_margin": 200.0
}
```

A flat form is also accepted. It contains `customer_id`, `contact_cost`, `conversion_margin`, and one or more numeric feature columns at the top level:

```json
{
  "customer_id": "customer-001",
  "contact_cost": 5.0,
  "conversion_margin": 200.0,
  "f0": 0.2,
  "f3": 1.5
}
```

Nested form is preferred for new clients. Do not supply the same feature in both `features` and flat fields.

### 4.2 Validation rules

- `customer_id` must be a non-empty, non-whitespace string.
- `features` must be a non-empty object with non-empty feature names and finite numeric values. Booleans are not accepted as feature numbers.
- `contact_cost` and `conversion_margin` must be finite positive numbers.
- The feature matrix must have numeric, finite, non-missing columns only.
- Forbidden columns include `treatment`, `exposure`, `visit`, `conversion`, `spend`, `segment`, and generic `outcome` (case-insensitive and whitespace-normalized by the feature contract/transport check).
- The champion service requires exactly its exported feature columns. Missing or unexpected columns are rejected; the route does not silently impute values.
- Pydantic request objects reject undeclared fields, except for the documented flat feature form.

### 4.3 Response and headers

HTTP `200`, one T36 scoring response object. Campaign economics are echoed in headers so the frozen response schema remains unchanged:

- `X-NetLift-Contact-Cost`
- `X-NetLift-Conversion-Margin`
- `X-NetLift-Mock: true|false`

Example deterministic mock response for an ordinary customer ID:

```json
{
  "customer_id": "customer-001",
  "model_version": "netlift-mock-2026.11.04",
  "uplift_score": 0.03,
  "uplift_ci_95": [0.02, 0.04],
  "decile": 1,
  "segment_label": "persuadable",
  "expected_incremental_profit": 1.0,
  "recommendation": "contact",
  "verdict": "confident",
  "top_drivers": [
    {"feature": "f3", "contribution": 0.0012},
    {"feature": "f7", "contribution": -0.0005}
  ],
  "scored_at": "2026-11-04T12:00:00Z"
}
```

The example is synthetic. With `contact_cost=5` and `conversion_margin=200`, its illustrative `expected_incremental_profit` is `200 * 0.03 - 5 = 1.00`.

Mock mode supports stable reserved customer ID prefixes for UI/test states:

| Prefix | Verdict | Segment | Recommendation |
|---|---|---|---|
| `mock-insufficient-evidence:` | `insufficient_evidence` | `unknown` | `no_action` |
| `mock-insufficient-control-data:` | `insufficient_control_data` | `unknown` | `no_action` |
| `mock-sleeping-dog:` | `confident` | `sleeping_dog` | `suppress` |
| Any other ID | `confident` | `persuadable` | `contact` |

Mock scores and timestamps are deterministic and do not depend on feature values.

## 5. `POST /score/batch`

### 5.1 Input formats

The endpoint accepts:

- `Content-Type: application/json`: a non-empty JSON array of objects. Each row may use nested or flat scoring format.
- `Content-Type: text/csv`: raw UTF-8 CSV with headers `customer_id`, `contact_cost`, `conversion_margin`, and one or more numeric feature columns. UTF-8 BOM is accepted.

All rows must use the same `contact_cost` and `conversion_margin`, because one upload represents one campaign scenario. Duplicate CSV headers, missing required headers, malformed row widths, empty batches, non-UTF-8 data and unsupported content types are rejected.

### 5.2 Batch validation and column behavior

The route validates the complete batch before calling `service.score()` for any row.

- A feature column required by the champion but missing from the batch causes HTTP `422`; the error identifies missing columns. Nothing is imputed.
- Columns not used by the champion are dropped and recorded in `summary.warnings`.
- Empty, null, non-numeric or non-finite feature values cause HTTP `422`. The batch-check helper reports bad cells by row and column (with a bounded details list).
- Forbidden treatment/outcome/exposure/spend/segment columns cause the entire batch to fail.
- Different economics across rows cause HTTP `422` and no rows are scored.

CSV syntax/shape failures are HTTP `400`; unsupported media type is HTTP `415`.

### 5.3 Default ZIP output

Unless the caller explicitly requests JSON, HTTP `200` returns `application/zip` as `netlift-scores.zip`, containing:

- `scores.csv`: one row per customer and the eleven T36 fields. `uplift_ci_95` and `top_drivers` are JSON-encoded CSV cells.
- `summary.json`: `row_count`, `model_version`, `verdict_counts`, `campaign_economics`, `total_expected_incremental_profit`, `is_mock`, `message`, and `warnings`.

`X-NetLift-Mock` identifies whether the scores came from the deterministic mock or champion adapter.

### 5.4 JSON output and campaign planner

When the request has `Accept: application/json`, the response is JSON with:

- `summary`: the same batch summary fields as above, including warnings;
- `rows`: every scored row's eleven T36 fields plus `reason`, `selected`, and `policy_action`;
- `plan`: a planner result when a planner mode is requested and the active service exposes a champion `DecileTable`; otherwise `null`.

`reason` gives a human-readable explanation of the verdict/recommendation. `selected` says whether that row is selected by the campaign allocation policy. `policy_action` is `contact` or `no_contact`. These are JSON batch envelope fields and do not change the individual score schema or CSV ZIP format.

Optional query parameters:

| Parameter | Accepted values | Default / requirement | Meaning |
|---|---|---|---|
| `policy_mode` | `fixed_budget`, `profit_maximising`, `suppression_only` | Omitted | Selects an allocation policy for the JSON planner |
| `budget` | Finite number ≥ 0 | Required for `fixed_budget` | Expected campaign cost cap |
| `offer_cost` | Finite number ≥ 0 | `0` | Assumed offer cost per redemption |

The scoring rows themselves still require a common positive `contact_cost` and `conversion_margin`.

Policy behavior:

- **`fixed_budget`:** considers only `contact` recommendations, in descending uplift-score order, and includes a customer only when adding that customer's expected contact-plus-offer cost stays within the budget. Stable sorting preserves input order for ties.
- **`profit_maximising`:** considers only `contact` recommendations with positive expected incremental profit, best first.
- **`suppression_only`:** selects every row except those recommended `suppress`. The policy may contact a `no_action` customer as business-as-usual contact; the original model recommendation/verdict remains visible.

The planner values a row using its validation decile: expected incremental conversions use the decile ITT uplift, expected redemptions use the treated conversion rate, and expected offer cost is `offer_cost * treated_rate`. Total and component estimates include percentile intervals from within-arm binomial redraws using the decile table's seed, resample count and confidence level (ADR 0009). These are validation-derived expectations under user-supplied economics, not guarantees of realized profit.

When the service is the mock, it has no decile table. If a valid planner mode is supplied, the batch still returns scores, `plan: null`, and a warning that campaign planning requires the champion decile table. Invalid planner parameters are rejected before scoring, including an unknown mode, `fixed_budget` without `budget`, or negative/non-finite `budget` or `offer_cost`.

## 6. `POST /policy/simulate`

### Request

```json
{
  "scenario_id": "campaign-demo",
  "data_slice": "validation",
  "model_version": "netlift-mock-2026.11.04",
  "seed": 42,
  "budget": 20000.0,
  "contact_cost": 5.0,
  "conversion_margin": 200.0
}
```

`data_slice` accepts only the literal value `validation`. Requests for `train`, `test`, `locked_test`, or any other value are rejected with HTTP `422`. This route does not open the locked test split.

The response shape carries simulation identity, economic inputs, four policy result objects (`uplift`, `response_model`, `random`, `blanket`), cumulative curve points, uplift-versus-response comparison, and explicit `source`/`is_mock` fields. `recorded_run_created` is always `false` under the current contract.

**Current behavior:** this endpoint is mock-backed even when the champion scoring adapter is active. It returns deterministic synthetic values. It does not execute the shared offline replay implementation, inspect experimental outcomes, calculate a measured paired bootstrap interval, or create an MLflow recorded run. Do not use its numerical values as measured model evidence.

## 7. `GET /model/info`

Returns:

- `model_version`;
- `training_date` (nullable);
- `metrics`: an array of `{name, value, ci_95, status}` estimates;
- `source` (`mock` or `registry`), `is_mock`, and a message.

For a loaded champion, values are read from the exported champion bundle metadata. For the mock, the response has `source: "mock"`, `is_mock: true`, `training_date: null`, and illustrative metric values/statuses. Clients must retain the mock label.

## 8. `GET /monitor/drift`

Returns a typed report with `status` (`available` or `not_available`), `generated_at`, `model_version`, `feature_drift`, optional `score_drift`, optional `effect_drift`, optional `data_quality`, `is_mock`, and a message.

The empty state is HTTP `200`, `status: "not_available"`, an empty `feature_drift` list, null optional sections, and a message such as `No drift report is available yet.` It must not be interpreted as zero drift.

**Current behavior:** the endpoint is mock-backed, including when the champion is loaded. Its sample PSI/KS values, score distribution, effect-drift values and data-quality fields are illustrative. `scripts/monitor_drift.py` is an offline T64 input-feature PSI workflow; it is not wired into this endpoint. The endpoint does not claim live monitoring or effect measurement.

## 9. `GET /health`

Returns:

| Field | Type | Meaning |
|---|---|---|
| `status` | `ready` / `not_ready` | Human-readable state |
| `ready` | boolean | Whether the service adapter can serve requests |
| `mode` | `mock` / `live` | Active service mode (`live` means champion-backed in this API) |
| `model_loaded` | boolean | Whether a champion model is loaded |
| `message` | string | Readable status description |

The mock adapter may be ready with `model_loaded: false`; this means the mock API can serve examples, not that a production model is ready. The champion adapter reports `mode: "live"` and `model_loaded: true` when successfully loaded.

Business endpoints depend on the readiness check. If the adapter is not ready, they return HTTP `503` and no score/simulation result.

## 10. Error contract and status codes

Errors use one JSON envelope:

```json
{
  "error": {
    "code": "request_validation_error",
    "message": "Request validation failed.",
    "details": [
      {
        "location": ["body", "features", "treatment"],
        "message": "Forbidden column(s) in the feature matrix.",
        "type": "value_error"
      }
    ]
  }
}
```

| HTTP status | Meaning |
|---:|---|
| `400` | Empty/malformed JSON batch, malformed/empty CSV, missing CSV headers, duplicate headers or wrong row width |
| `404` | Unknown route |
| `415` | Unsupported batch content type |
| `422` | Request/model validation, forbidden or invalid features, inconsistent batch economics, invalid planner parameters, or invalid simulation split |
| `503` | Service adapter not ready; no score or simulation is returned |

The route-level `ContractError` is serialized as HTTP `422`. Callers should branch on `error.code`, not parse message text. The exact details are generated by the validation handler and HTTP/contract exception handlers.

## 11. API security and non-functional boundaries

- No API authentication/authorization, rate limiting, tenant isolation or secret-management mechanism is implemented in this semester demo.
- Input feature validation is a correctness/leakage gate, not a security boundary for an internet-facing service.
- No production request-size/throughput SLA should be inferred from local demo operation.
- No score persistence or request audit database write is performed by the scoring routes.
- HTTP is used for the local Compose ports; TLS/reverse proxy configuration is not included.
- CSV formula-injection hardening and production-grade abuse controls are not claimed by this contract.

## 12. Running and inspecting the API

From the repository root with the Python 3.12 virtual environment and dependencies installed:

```bash
python -m pip install -r requirements-dev.txt
python -m pip install -e .
uvicorn netlift.api.app:app --reload
```

Inspect:

```text
http://127.0.0.1:8000/health
http://127.0.0.1:8000/docs
http://127.0.0.1:8000/openapi.json
```

The API test suite includes `tests/test_api_endpoints.py` and `tests/test_api_schema.py`; broader batch/decision tests live alongside their implementation modules.

## 13. Traceability

- API origin: T45, Issue [#57](https://github.com/mahmoud-nadeem/netlift/issues/57), PR [#112](https://github.com/mahmoud-nadeem/netlift/pull/112) (merged).
- Frozen response: T36, `docs/design/interfaces.md` and `src/netlift/api/schema.py`.
- Champion service: T59, PR [#131](https://github.com/mahmoud-nadeem/netlift/pull/131) (merged).
- Verdict and threshold: T55, `src/netlift/decision/verdict.py`, `config/decision.yaml`, ADR [0009](../decisions/0009-decision-layer.md).
- Batch planner: T77, `src/netlift/api/routes/scoring.py`, `src/netlift/api/batch_checks.py`, and `src/netlift/decision/costs.py`.
- Web front-end: mounted by `src/netlift/api/app.py`; static assets live under `src/netlift/web/static/`.
- Feature drift utility: T64, `docs/monitoring.md` and `scripts/monitor_drift.py`; not connected to `GET /monitor/drift`.
