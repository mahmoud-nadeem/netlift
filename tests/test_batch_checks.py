"""Tests for /score/batch input checks and JSON planning mode (T77, Mohammed's items)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from netlift.api.app import create_app
from netlift.api.champion_service import ChampionNetLiftService
from netlift.api.service import MockNetLiftService
from netlift.decision.deciles import DecileRow, DecileTable

COLUMNS = ("f0", "f1")
MIN = 10


def decile(number: int, low: float, high: float, control_events: int) -> DecileRow:
    """A decile with 100 treated and 100 control rows."""
    return DecileRow(
        decile=number,
        rows=200,
        treated=100,
        control=100,
        treated_events=10,
        control_events=control_events,
        uplift=(low + high) / 2,
        ci_low=low,
        ci_high=high,
    )


# Decile 1 contact, 3 too few control conversions, 10 suppress, the rest straddle zero.
TABLE = DecileTable(
    edges=(0.05, 0.04, 0.03, 0.02, 0.01, 0.0, -0.01, -0.02, -0.03),
    rows=(
        decile(1, 0.01, 0.03, 50),
        decile(2, -0.01, 0.02, 50),
        decile(3, 0.01, 0.03, MIN - 1),
        *(decile(d, -0.01, 0.01, 50) for d in range(4, 10)),
        decile(10, -0.03, -0.01, 50),
    ),
    split_name="validation",
    n_resamples=200,
    confidence_level=0.95,
    seed=42,
)


class FeatureSum:
    """A fake champion: uplift = f0 + f1."""

    def predict(self, model_input: pd.DataFrame) -> np.ndarray:
        """Sum of the two features, per row."""
        assert list(model_input.columns) == list(COLUMNS)
        return model_input.sum(axis=1).to_numpy()


def champion() -> TestClient:
    """A test client on the champion service with the fake model."""
    service = ChampionNetLiftService(
        model=FeatureSum(),
        feature_columns=COLUMNS,
        decile_table=TABLE,
        min_control_events=MIN,
        model_version="netlift-criteo-conversion-champion/1",
    )
    return TestClient(create_app(service))


def csv_post(client: TestClient, text: str, **params: Any) -> Any:
    """POST a CSV batch, asking for JSON."""
    return client.post(
        "/score/batch",
        content=text.encode("utf-8"),
        headers={"Content-Type": "text/csv", "Accept": "application/json"},
        params=params,
    )


HEADER = "customer_id,contact_cost,conversion_margin"


def test_a_missing_model_column_is_refused_and_named() -> None:
    response = csv_post(champion(), f"{HEADER},f0\nc1,0.1,50,0.1\nc2,0.1,50,0.2\n")
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["message"].startswith("Missing feature columns: ['f1']")
    assert error["details"][0]["location"] == ["f1"]
    assert error["details"][0]["message"] == "Missing in every row."


def test_extra_columns_are_ignored_with_a_warning() -> None:
    response = csv_post(
        champion(), f"{HEADER},f0,f1,zip_code\nc1,0.1,50,0.06,0.0,12345\n"
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"]["warnings"] == [
        "Ignored columns the model does not use: ['zip_code']."
    ]
    assert body["rows"][0]["decile"] == 1


def test_every_bad_value_is_listed_by_row() -> None:
    text = (
        f"{HEADER},f0,f1\n"
        "c1,0.1,50,0.02,0.0\n"
        "c2,0.1,50,abc,0.0\n"
        "c3,0.1,50,0.02,\n"
        "c4,0.1,50,inf,nan\n"
    )
    response = csv_post(champion(), text)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["message"].startswith("4 feature value(s) in rows 2, 3, 4 ")
    assert [d["location"] for d in error["details"]] == [
        ["row 2", "f0"],
        ["row 3", "f1"],
        ["row 4", "f0"],
        ["row 4", "f1"],
    ]


def test_json_rows_get_the_same_checks() -> None:
    response = champion().post(
        "/score/batch",
        json=[
            {
                "customer_id": "c1",
                "contact_cost": 0.1,
                "conversion_margin": 50,
                "f0": None,
                "f1": 0.0,
            }
        ],
        headers={"Accept": "application/json"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["location"] == ["row 1", "f0"]


def test_json_mode_gives_a_reason_for_every_row() -> None:
    text = (
        f"{HEADER},f0,f1\n"
        "contact,0.1,50,0.06,0.0\n"
        "few_controls,0.1,50,0.035,0.0\n"
        "straddle,0.1,50,0.045,0.0\n"
        "sleeping_dog,0.1,50,-0.05,0.0\n"
    )
    rows = csv_post(champion(), text).json()["rows"]
    reasons = {row["customer_id"]: row["reason"] for row in rows}
    assert "lies above zero" in reasons["contact"]
    assert "9, fewer than the minimum of 10" in reasons["few_controls"]
    assert "contains zero" in reasons["straddle"]
    assert "sleeping dog" in reasons["sleeping_dog"]


def test_the_plan_respects_the_budget_and_shows_the_cost_split() -> None:
    text = f"{HEADER},f0,f1\n" + "".join(
        f"c{i},1.0,50,{0.06 + i / 1000},0.0\n" for i in range(5)
    )
    # Expected cost per contact: 1.0 + 4.0 * 0.10 = 1.4, so a budget of 3 buys two.
    body = csv_post(
        champion(), text, policy_mode="fixed_budget", budget=3.0, offer_cost=4.0
    ).json()
    plan = body["plan"]
    assert plan["contacts"] == 2
    assert plan["contact_cost_total"] == pytest.approx(2.0)
    assert plan["offer_cost_total"]["value"] == pytest.approx(4.0 * 0.2)
    assert plan["total_cost"]["value"] == pytest.approx(2.8)
    assert plan["assumptions"]["label"] == "Your assumptions, not estimates."
    chosen = [row["customer_id"] for row in body["rows"] if row["selected"]]
    assert chosen == ["c3", "c4"]


def test_an_unknown_policy_mode_is_refused() -> None:
    response = csv_post(
        champion(), f"{HEADER},f0,f1\nc1,0.1,50,0.06,0\n", policy_mode="fixed_target"
    )
    assert response.status_code == 422


def test_the_mock_has_no_plan_and_says_so() -> None:
    client = TestClient(create_app(MockNetLiftService()))
    body = csv_post(
        client, f"{HEADER},recency\nmock-1,0.1,50,3\n", policy_mode="profit_maximising"
    ).json()
    assert body["plan"] is None
    assert body["summary"]["is_mock"] is True
    assert any("mock has none" in w for w in body["summary"]["warnings"])


def test_the_zip_stays_the_default() -> None:
    response = champion().post(
        "/score/batch",
        content=f"{HEADER},f0,f1\nc1,0.1,50,0.06,0\n".encode(),
        headers={"Content-Type": "text/csv"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
