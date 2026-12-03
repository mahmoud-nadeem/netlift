"""Regression tests for the #139 reviews: planner parameters, quoted CSV fields, the JS core."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_batch_checks import HEADER, champion, csv_post

from netlift.api.app import create_app
from netlift.api.service import MockNetLiftService

ROOT = Path(__file__).resolve().parents[1]
ONE_ROW = f"{HEADER},f0,f1\nc1,0.1,50,0.06,0.0\n"


def mock() -> TestClient:
    """A test client on the T45 mock, which has no decile table."""
    return TestClient(create_app(MockNetLiftService()))


@pytest.mark.parametrize("make_client", [champion, mock], ids=["champion", "mock"])
@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"policy_mode": "fixed_budget"}, "fixed_budget needs a budget"),
        ({"policy_mode": "fixed_budget", "budget": -1}, "budget must be"),
        (
            {"policy_mode": "profit_maximising", "offer_cost": -0.5},
            "offer_cost must be",
        ),
        ({"policy_mode": "fixed_target"}, "policy_mode must be one of"),
    ],
)
def test_invalid_planner_parameters_are_refused_on_every_service(
    make_client: Any, params: dict[str, Any], message: str
) -> None:
    """Mazen's review: the mock returned 200 with plan null instead of 422."""
    response = csv_post(make_client(), ONE_ROW, **params)
    assert response.status_code == 422
    assert message in response.json()["error"]["message"]


@pytest.mark.parametrize("make_client", [champion, mock], ids=["champion", "mock"])
def test_valid_planner_parameters_are_accepted_on_every_service(
    make_client: Any,
) -> None:
    response = csv_post(
        make_client(), ONE_ROW, policy_mode="fixed_budget", budget=10, offer_cost=1
    )
    assert response.status_code == 200
    assert (response.json()["plan"] is None) == (make_client is mock)


def with_economics(text: str, contact_cost: str, margin: str) -> str:
    """Python twin of planner-core.js withEconomics: prefix two columns to every line."""
    lines = [line for line in text.replace("\r\n", "\n").split("\n") if line.strip()]
    return (
        "\n".join(
            [f"contact_cost,conversion_margin,{lines[0]}"]
            + [f"{contact_cost},{margin},{line}" for line in lines[1:]]
        )
        + "\n"
    )


def test_quoted_fields_with_commas_round_trip() -> None:
    """Mohammed's review: a quoted ID with a comma must not shift the feature values."""
    uploaded = (
        'customer_id,f0,f1\r\n"ACME, West",0.06,0.0\r\n"Smith ""Jr""",-0.05,0.0\r\n'
    )
    body = csv_post(champion(), with_economics(uploaded, "0.1", "50")).json()
    rows = {row["customer_id"]: row for row in body["rows"]}
    assert set(rows) == {"ACME, West", 'Smith "Jr"'}
    assert rows["ACME, West"]["uplift_score"] == pytest.approx(0.06)
    assert rows["ACME, West"]["decile"] == 1
    assert rows['Smith "Jr"']["uplift_score"] == pytest.approx(-0.05)
    assert rows['Smith "Jr"']["recommendation"] == "suppress"


@pytest.mark.skipif(
    shutil.which("node") is None, reason="needs Node.js (present in CI)"
)
def test_planner_core_javascript() -> None:
    """Runs tests/js/planner-core.test.js: the request text and stale-result guard."""
    result = subprocess.run(
        ["node", str(ROOT / "tests" / "js" / "planner-core.test.js")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
