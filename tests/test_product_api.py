"""End-to-end tests for the campaign endpoints (src/netlift/api/routes/campaigns.py)."""

from __future__ import annotations

import threading
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from netlift.api import app as app_module
from netlift.api.app import create_app
from netlift.api.routes import campaigns
from netlift.product import builtin
from netlift.product.builtin import simulated_campaign
from netlift.product.jobs import CampaignStore
from netlift.product.pipeline import ProductSettings

CSV = {"Content-Type": "text/csv"}


@pytest.fixture()
def store() -> CampaignStore:
    """A store with a light bootstrap, so a campaign trains in about a second."""
    return CampaignStore(ProductSettings(n_resamples=10))


@pytest.fixture()
def client(store: CampaignStore) -> TestClient:
    """The app with the test store."""
    return TestClient(create_app(campaign_store=store))


def upload_bytes(rows: int = 20_000, seed: int = 4) -> bytes:
    """A simulated campaign written as an upload (no truth file)."""
    frame = simulated_campaign(n_rows=rows, seed=seed).frame
    return frame.to_csv(index=False).encode("utf-8")


def error_of(response: Any) -> dict[str, Any]:
    """The error object of an error response."""
    body: dict[str, Any] = response.json()["error"]
    return body


def test_the_app_has_a_campaign_store() -> None:
    assert isinstance(app_module.app.state.campaign_store, CampaignStore)


def test_a_wrong_content_type_is_415(client: TestClient) -> None:
    response = client.post(
        "/campaigns", content=b"{}", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 415
    assert "text/csv" in error_of(response)["message"]


def test_a_large_body_is_413(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(campaigns, "MAX_BODY_BYTES", 100)
    response = client.post("/campaigns", content=b"x" * 200, headers=CSV)
    assert response.status_code == 413


def test_an_invalid_file_lists_every_problem(client: TestClient) -> None:
    payload = b"customer_id,treatment,age\nc1,2,30\nc1,0,31\n"
    response = client.post("/campaigns", content=payload, headers=CSV)
    assert response.status_code == 422
    problems = [d["problem"] for d in error_of(response)["details"]]
    joined = " | ".join(problems)
    assert "missing required columns ['outcome']" in joined
    assert "at least 1000" in joined
    assert "repeated values" in joined
    assert "'treatment' must be 0 or 1" in joined


def test_unknown_and_malformed_ids_are_404(client: TestClient) -> None:
    assert client.get(f"/campaigns/{uuid.uuid4()}").status_code == 404
    assert client.get("/campaigns/not-a-uuid").status_code == 404
    assert client.get("/campaigns/not-a-uuid/report").status_code == 404


def test_an_unknown_built_in_campaign_is_404(client: TestClient) -> None:
    response = client.post("/campaigns/builtin/criteo")
    assert response.status_code == 404


def test_the_report_waits_until_the_campaign_is_ready(
    client: TestClient, store: CampaignStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = threading.Event()
    real_run = store._run

    def slow_run(job: Any, campaign: Any) -> None:
        release.wait(5)
        real_run(job, campaign)

    monkeypatch.setattr(store, "_run", slow_run)
    started = client.post("/campaigns", content=upload_bytes(5_000), headers=CSV)
    campaign_id = started.json()["campaign_id"]
    assert client.get(f"/campaigns/{campaign_id}/report").status_code == 409
    release.set()
    assert store.wait(campaign_id, 60).status == "ready"


def test_upload_train_report_score_and_plan(
    client: TestClient, store: CampaignStore
) -> None:
    started = client.post("/campaigns", content=upload_bytes(), headers=CSV)
    assert started.status_code == 202
    body = started.json()
    assert uuid.UUID(body["campaign_id"]).version == 4
    assert body["status"] in {"queued", "training"}
    job = store.wait(body["campaign_id"], 120)
    assert job.status == "ready", job.error

    status = client.get(f"/campaigns/{body['campaign_id']}").json()
    assert status["status"] == "ready"
    assert status["timings_seconds"]["total"] > 0

    report = client.get(f"/campaigns/{body['campaign_id']}/report").json()
    assert report["dataset"] == "campaign"
    assert report["truth"] is None
    assert report["bootstrap"]["n_resamples"] == 10
    assert report["summary"].startswith("On 4,000 held-out customers")

    customers = simulated_campaign(n_rows=50, seed=9).frame.drop(
        columns=["treatment", "outcome"]
    )
    scored = client.post(
        f"/campaigns/{body['campaign_id']}/score",
        content=customers.to_csv(index=False).encode("utf-8"),
        headers=CSV,
    )
    assert scored.status_code == 200
    rows = scored.json()["customers"]
    assert len(rows) == 50
    assert {"customer_id", "uplift", "decile", "action_label", "reason"} <= set(rows[0])

    missing = client.post(
        f"/campaigns/{body['campaign_id']}/score",
        content=customers.drop(columns=["channel"]).to_csv(index=False).encode(),
        headers=CSV,
    )
    assert missing.status_code == 422
    no_list = client.get(f"/campaigns/{body['campaign_id']}/next-list")
    assert no_list.status_code == 404  # only the simulated store has a built-in list

    plan = client.post(
        f"/campaigns/{body['campaign_id']}/plan",
        json={"cost_per_contact": 0.5, "margin": 40.0},
    )
    assert plan.status_code == 200
    assert plan.json()["break_even_uplift"] == pytest.approx(0.0125)
    no_budget = client.post(
        f"/campaigns/{body['campaign_id']}/plan",
        json={"cost_per_contact": 0.5, "margin": 40.0, "mode": "fixed_budget"},
    )
    assert no_budget.status_code == 422


def test_the_simulated_built_in_campaign_starts(
    client: TestClient, store: CampaignStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "netlift.api.routes.campaigns.builtin_campaign",
        lambda name: simulated_campaign(n_rows=5_000, seed=6),
    )
    started = client.post("/campaigns/builtin/simulated")
    assert started.status_code == 202
    job = store.wait(started.json()["campaign_id"], 60)
    assert job.status == "ready", job.error
    report = client.get(f"/campaigns/{job.campaign_id}/report").json()
    assert report["truth"] is not None
    monkeypatch.setattr(
        "netlift.api.routes.campaigns.next_customer_list",
        lambda name: builtin.next_customer_list(name, n_rows=300),
    )
    listed = client.get(f"/campaigns/{job.campaign_id}/next-list")
    assert listed.status_code == 200
    customers = listed.json()["customers"]
    assert len(customers) == 300
    assert {"customer_id", "action_label", "reason"} <= set(customers[0])
