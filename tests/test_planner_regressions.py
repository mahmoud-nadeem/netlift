"""Regression tests for the #139 reviews: planner parameters, quoted CSV fields, the JS core."""

from __future__ import annotations

import csv
import io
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


def records(text: str) -> list[str]:
    """Python twin of planner-core.js records: non-empty logical CSV records."""
    source = text.removeprefix("﻿")
    found: list[str] = []
    start, quoted, field_start, i = 0, False, True, 0
    while i < len(source):
        ch = source[i]
        if quoted:
            if ch == '"':
                if source[i + 1 : i + 2] == '"':
                    i += 1
                else:
                    quoted = False
        elif ch == '"' and field_start:
            quoted, field_start = True, False
        elif ch == ",":
            field_start = True
        elif ch == "\n":
            end = i - 1 if i > start and source[i - 1] == "\r" else i
            found.append(source[start:end])
            start, field_start = i + 1, True
        else:
            field_start = False
        i += 1
    found.append(source[start:])
    return [record for record in found if record.strip()]


def with_economics(text: str, contact_cost: str, margin: str) -> str:
    """Python twin of planner-core.js withEconomics: prefix two columns to every record."""
    rows = records(text)
    return (
        "\n".join(
            [f"contact_cost,conversion_margin,{rows[0]}"]
            + [f"{contact_cost},{margin},{record}" for record in rows[1:]]
        )
        + "\n"
    )


@pytest.mark.parametrize(
    "text",
    [
        'customer_id,f0,f1\n"ACME\nWest",0.06,0.015\n',
        'customer_id,f0,f1\r\n"ACME\r\nWest",0.06,0.015\r\n"B ""x""",1,2\r\n',
        'customer_id,f0,f1\r\n"ACME, West",0.06,0.0\r\n"Smith ""Jr""",-0.05,0.0\r\n',
        'customer_id,f0,f1\nab"c,1,2\nd,3,4\n\n',
        '﻿customer_id,f0,f1\n"a\n\nb",1,2\n',
    ],
)
def test_records_match_the_servers_csv_reader(text: str) -> None:
    """The planner counts and prefixes the same records the server's csv.reader parses."""
    parsed = [
        row for row in csv.reader(io.StringIO(text.removeprefix("﻿"), newline="")) if row
    ]
    assert [
        next(csv.reader(io.StringIO(record, newline=""))) for record in records(text)
    ] == parsed


def test_a_quoted_id_with_a_line_break_round_trips() -> None:
    """Mohammed's review: "ACME<newline>West" was 2 rows and became "ACME\\n5,200,West"."""
    uploaded = 'customer_id,f0,f1\n"ACME\nWest",0.06,0.015\n'
    assert len(records(uploaded)) - 1 == 1
    body = csv_post(champion(), with_economics(uploaded, "5", "200")).json()
    assert [row["customer_id"] for row in body["rows"]] == ["ACME\nWest"]
    # The fake champion's uplift is f0 + f1, so it is 0.075 only if both features
    # reached the model unchanged.
    assert body["rows"][0]["uplift_score"] == pytest.approx(0.075)
    assert body["rows"][0]["decile"] == 1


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
