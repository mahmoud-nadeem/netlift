"""Tests for the website (T77): the static mount, its files, and the API it calls."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path
from types import ModuleType

import pytest
from fastapi.testclient import TestClient

from netlift.api.app import WEB_DIR, create_app
from netlift.api.service import MockNetLiftService
from netlift.utils.errors import ContractError

ROOT = Path(__file__).resolve().parents[1]
PAGES = ("index.html", "evidence.html", "how.html", "campaign.html")


def client() -> TestClient:
    """The app with the mock service."""
    return TestClient(create_app(MockNetLiftService()))


def load_script() -> ModuleType:
    """Import scripts/build_web_evidence.py as a module."""
    path = ROOT / "scripts" / "build_web_evidence.py"
    spec = importlib.util.spec_from_file_location("build_web_evidence", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_planner_is_served_at_the_root() -> None:
    response = client().get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Campaign planner" in response.text


@pytest.mark.parametrize("page", PAGES)
def test_every_page_and_its_local_files_are_served(page: str) -> None:
    api = client()
    response = api.get(f"/{page}")
    assert response.status_code == 200
    for target in re.findall(r'(?:src|href)="([^"#:]+)"', response.text):
        assert api.get(f"/{target}").status_code == 200, target


@pytest.mark.parametrize("page", PAGES)
def test_pages_load_nothing_from_outside(page: str) -> None:
    text = (WEB_DIR / page).read_text(encoding="utf-8")
    assert not re.search(r'(?:src|href)="(?:https?:)?//', text)


@pytest.mark.parametrize("page", PAGES)
def test_the_footer_carries_only_the_product_line(page: str) -> None:
    """The site is the product's: no Team page, no course or team-number line."""
    text = (WEB_DIR / page).read_text(encoding="utf-8")
    footer = re.search(r"<footer>(.*?)</footer>", text, re.DOTALL)
    assert footer is not None
    plain = " ".join(re.sub(r"<[^>]+>", " ", footer.group(1)).split())
    assert plain == "NetLift · Measure what you cause"
    assert "team.html" not in text
    assert not (WEB_DIR / "team.html").exists()


def test_the_api_routes_still_win_over_the_site() -> None:
    api = client()
    assert api.get("/health").json()["mode"] == "mock"
    assert api.get("/model/info").json()["is_mock"] is True
    assert api.get("/openapi.json").status_code == 200


def test_the_planner_calls_the_batch_endpoint_as_it_expects() -> None:
    """The exact request planner.js sends, against the mock."""
    body = (
        "customer_id,contact_cost,conversion_margin,f0,f1\n"
        "synthetic-0001,0.10,50,12.5,10.1\n"
    )
    response = client().post(
        "/score/batch?policy_mode=fixed_budget&offer_cost=0&budget=100",
        content=body.encode(),
        headers={"Content-Type": "text/csv", "Accept": "application/json"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"summary", "rows", "plan"}
    row = payload["rows"][0]
    for key in ("customer_id", "uplift_score", "decile", "recommendation", "reason"):
        assert key in row
    assert payload["summary"]["is_mock"] is True


def test_the_evidence_file_holds_aggregates_only() -> None:
    data = json.loads((WEB_DIR / "evidence.json").read_text(encoding="utf-8"))
    assert data["split"] == "validation"
    assert set(data["metrics"]) == {
        "uplift_forest",
        "t_learner",
        "x_learner",
        "response_model",
    }
    for metrics in data["metrics"].values():
        for values in metrics.values():
            assert set(values) == {"value", "ci_low", "ci_high"}
            assert values["ci_low"] <= values["value"] <= values["ci_high"]


@pytest.mark.skipif(
    not (ROOT / "reports" / "t57-champion-challenger.json").exists(),
    reason="the table report arrives with #122",
)
def test_the_evidence_file_matches_the_report() -> None:
    report = json.loads(
        (ROOT / "reports" / "t57-champion-challenger.json").read_text(encoding="utf-8")
    )
    built = load_script().evidence(report, "reports/t57-champion-challenger.json", "x")
    shipped = json.loads((WEB_DIR / "evidence.json").read_text(encoding="utf-8"))
    assert built["metrics"] == shipped["metrics"]
    assert built["differences_vs_forest"] == shipped["differences_vs_forest"]


LOCKED = ROOT / "reports" / "t70" / "locked-test-result.json"


@pytest.mark.skipif(
    not LOCKED.exists(), reason="the locked test result arrives with #163"
)
def test_the_evidence_file_carries_the_locked_test_result() -> None:
    """The locked test block is copied by script from the T70 result and holds aggregates only."""
    result = json.loads(LOCKED.read_text(encoding="utf-8"))
    built = load_script().locked_test(
        result, "reports/t70/locked-test-result.json", "x"
    )
    shipped = json.loads((WEB_DIR / "evidence.json").read_text(encoding="utf-8"))[
        "locked_test"
    ]
    for key in (
        "metrics",
        "response_minus_champion_qini",
        "K1",
        "K1_other_k",
        "K2",
        "deciles",
        "profit",
    ):
        assert built[key] == shipped[key]
    assert shipped["split"] == "test"
    assert shipped["K1"]["verdict"] == result["K1"]["verdict"]
    assert len(shipped["deciles"]) == len(result["deciles"]["measured_on_test"])
    for row in shipped["deciles"]:
        assert set(row) == {
            "decile",
            "validation",
            "test",
            "validation_inside_test_interval",
        }
        test = row["test"]
        assert row["validation_inside_test_interval"] == (
            test["ci_low"] <= row["validation"]["value"] <= test["ci_high"]
        )


def test_a_result_that_is_not_the_locked_test_is_refused() -> None:
    with pytest.raises(ContractError):
        load_script().locked_test({"split": "validation"}, "x", "y")


def test_a_report_without_metrics_is_refused() -> None:
    with pytest.raises(ContractError):
        load_script().evidence({}, "x", "y")


def test_the_planner_states_what_its_numbers_are() -> None:
    """The spec asks the simulator's output to be stated without overclaiming."""
    page = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert (
        "Estimates: each customer is given the validation results of their score "
        "decile. Cost, offer cost and margin are your assumptions. This is not "
        "realised money."
    ) in " ".join(page.split())


def test_the_campaign_page_calls_only_endpoints_the_api_has() -> None:
    """Every /campaigns path in campaign.js matches a route of the app."""
    script = (WEB_DIR / "campaign.js").read_text(encoding="utf-8")
    found = re.findall(r"`(/campaigns[^`]*)`|\"(/campaigns[^\"]*)\"", script)
    called = {re.sub(r"\$\{[^}]+\}", "X", a or b) for a, b in found}
    routes = [
        re.compile(re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(path)) + "$")
        for path in client().get("/openapi.json").json()["paths"]
    ]
    for path in called:
        assert any(route.match(path) for route in routes), path
    assert "/campaigns/X/next-list" in called
    assert "/campaigns/builtin/simulated" in called


def test_the_campaign_page_says_the_truth_block_needs_a_simulation() -> None:
    page = " ".join((WEB_DIR / "campaign.html").read_text(encoding="utf-8").split())
    assert "possible only because this campaign is simulated" in page
    assert "Hillstrom" not in page and "hillstrom" not in page
    assert "Save: no proven benefit" in page


@pytest.mark.skipif(
    shutil.which("node") is None, reason="needs Node.js (present in CI)"
)
def test_campaign_core_javascript() -> None:
    """Runs tests/js/campaign-core.test.js: labels, money, curve geometry and plan body."""
    result = subprocess.run(
        ["node", str(ROOT / "tests" / "js" / "campaign-core.test.js")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
