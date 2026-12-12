"""Tests for the targeting-model choice and the three-policy comparison (netlift.product)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest

from netlift.decision.costs import Economics
from netlift.product import pipeline
from netlift.product.builtin import simulated_campaign
from netlift.product.pipeline import (
    CampaignResult,
    Part,
    ProductSettings,
    run_campaign,
)
from netlift.product.plan import (
    PlanRequest,
    compare_policies,
    make_plan,
    policy_profit,
    score_customers,
)

FAST = ProductSettings(n_resamples=20)


class ReversedResponse:
    """A stand-in uplift model that ranks customers in reverse purchase likelihood."""

    def __init__(self, part: Part) -> None:
        """Fit a response model on the training part."""
        self.model = pipeline.fit_response_model(part)

    def predict_uplift(self, X: pd.DataFrame) -> np.ndarray:
        """Minus the probability of the outcome: a ranking worse than random."""
        return -pipeline.response_scores(self.model, X)


@pytest.fixture(scope="module")
def uplift_kept() -> CampaignResult:
    """The simulated store, where the uplift model has the higher calibration Qini."""
    return run_campaign(simulated_campaign(n_rows=40_000, seed=3), FAST)


@pytest.fixture(scope="module")
def response_kept() -> CampaignResult:
    """The same campaign with an uplift model whose ranking is reversed purchase
    likelihood, so purchase likelihood has the higher calibration Qini."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pipeline, "fit_uplift_model", ReversedResponse)
        return run_campaign(simulated_campaign(n_rows=40_000, seed=3), FAST)


def test_the_simulated_store_keeps_the_uplift_model(
    uplift_kept: CampaignResult,
) -> None:
    block = uplift_kept.report["targeting_model"]
    qini = block["calibration_qini"]
    assert uplift_kept.targeting_model == block["kept"] == "uplift_model"
    assert qini["uplift_model"] >= qini["response_model"]
    assert block["rule"] == pipeline.TARGETING_RULE
    assert "NetLift targets with the uplift model" in uplift_kept.report["summary"]
    assert uplift_kept.report["campaign_label"] == "Sample campaign: online shoe store"
    np.testing.assert_array_equal(
        uplift_kept.holdout_targeting_scores, uplift_kept.holdout_scores["uplift_model"]
    )


def test_purchase_likelihood_is_kept_when_its_calibration_qini_is_higher(
    response_kept: CampaignResult,
) -> None:
    block = response_kept.report["targeting_model"]
    qini = block["calibration_qini"]
    assert response_kept.targeting_model == block["kept"] == "response_model"
    assert qini["response_model"] > qini["uplift_model"]
    # The deciles, verdicts and plan follow purchase likelihood's ranking.
    scores = response_kept.holdout_scores["response_model"]
    np.testing.assert_array_equal(response_kept.holdout_targeting_scores, scores)
    holdout_rows = sum(row.rows for row in response_kept.holdout_table.rows)
    assert holdout_rows == scores.size
    summary = response_kept.report["summary"]
    assert "NetLift targets with purchase likelihood" in summary
    assert "beat" not in summary and "better" not in summary
    # Both models' holdout metrics and curves stay in the report.
    assert set(response_kept.report["models"]) == set(pipeline.MODEL_NAMES)
    plan = make_plan(response_kept, PlanRequest(cost_per_contact=0.5, margin=40.0))
    assert plan["comparison"]["policies"][2]["policy"] == "netlift_plan"


def test_with_purchase_likelihood_kept_a_customers_effect_is_their_deciles(
    response_kept: CampaignResult,
) -> None:
    customers = response_kept.campaign.frame.drop(columns=["treatment", "outcome"])
    scored = score_customers(response_kept, customers.head(300))
    rows = response_kept.calibration_table.rows
    assert (scored["uplift_source"] == "decile").all()
    for row in scored.itertuples():
        assert row.uplift == rows[int(row.decile) - 1].uplift


# --------------------------------------------------------------------------- #
# The three-policy comparison on a tiny fixed dataset, checked by hand
# --------------------------------------------------------------------------- #

T = np.array([1, 1, 1, 1, 0, 0, 0, 0], dtype=np.int64)
Y = np.array([1, 1, 0, 0, 1, 0, 0, 0], dtype=np.int64)
RESPONSE = np.array([0.9, 0.1, 0.8, 0.2, 0.7, 0.3, 0.6, 0.4])
NETLIFT = np.array([1, 1, 0, 0, 1, 1, 0, 0], dtype=bool)
TRUE_UPLIFT = np.array([0.2, 0.05, 0.0, 0.0, -0.1, 0.2, 0.0, -0.05])
ECONOMICS = Economics(contact_cost=1.0, offer_cost=0.0, margin=10.0)


def tiny_result() -> Any:
    """Eight held-out customers of a 40-customer campaign, with a known truth."""
    ids = [f"C{i}" for i in range(40)]
    true_uplift = np.zeros(40)
    true_uplift[:8] = TRUE_UPLIFT
    campaign = SimpleNamespace(
        frame=pd.DataFrame({"customer_id": ids}),
        truth=pd.DataFrame({"customer_id": ids, "true_uplift": true_uplift}),
    )
    holdout = Part("holdout", np.arange(8, dtype=np.int64), pd.DataFrame(), T, Y)
    return SimpleNamespace(
        campaign=campaign,
        holdout=holdout,
        holdout_scores={"response_model": RESPONSE},
        settings=ProductSettings(n_resamples=20, top_k=0.5),
    )


def test_policy_profit_is_contacts_times_the_measured_effect() -> None:
    everyone = np.ones(8, dtype=bool)
    # Treated rate 2/4, control rate 1/4: 8 x 0.25 = 2 extra; 2 x 10 - 8 x 1 = 12.
    assert policy_profit(Y, T, everyone, 8, ECONOMICS) == pytest.approx((2.0, 12.0))
    # NetLift's four: treated 2/2, control 1/2: 4 x 0.5 = 2 extra; 20 - 4 = 16.
    assert policy_profit(Y, T, NETLIFT, 4, ECONOMICS) == pytest.approx((2.0, 16.0))
    no_control = np.array([1, 1, 0, 0, 0, 0, 0, 0], dtype=bool)
    assert all(np.isnan(policy_profit(Y, T, no_control, 2, ECONOMICS)))


def test_the_three_policies_on_a_tiny_campaign() -> None:
    comparison = compare_policies(tiny_result(), ECONOMICS, NETLIFT)
    by_name = {p["policy"]: p for p in comparison["policies"]}
    assert [p["policy"] for p in comparison["policies"]] == [
        "contact_everyone",
        "response_top_k",
        "netlift_plan",
    ]
    # The top 50% by purchase likelihood are customers 0, 2, 4 and 6: treated rate
    # 1/2, control rate 1/2, so no extra conversions and a profit of -4.
    expected = {
        "contact_everyone": (8, 12.0),
        "response_top_k": (4, -4.0),
        "netlift_plan": (4, 16.0),
    }
    for name, (contacts, profit) in expected.items():
        assert by_name[name]["contacts"] == contacts
        assert by_name[name]["profit"]["value"] == pytest.approx(profit)
        # Scaled from 8 held-out customers to the campaign's 40: x 5.
        assert by_name[name]["scaled"]["profit"]["value"] == pytest.approx(5 * profit)
        assert by_name[name]["scaled"]["contacts"] == 5 * contacts
    assert comparison["scale"]["factor"] == pytest.approx(5.0)
    differences = comparison["differences"]
    assert differences["netlift_plan_minus_contact_everyone"]["profit"][
        "value"
    ] == pytest.approx(4.0)
    assert differences["netlift_plan_minus_response_top_k"]["profit"][
        "value"
    ] == pytest.approx(20.0)


def test_the_truth_counts_waste_and_sleeping_dogs() -> None:
    truth = compare_policies(tiny_result(), ECONOMICS, NETLIFT)["truth"]
    # A contact cannot pay when 10 x true uplift < 1, i.e. true uplift below 0.1:
    # customers 1, 2, 3, 4, 6 and 7 of the eight; NetLift contacts 1 and 4 of them.
    assert truth["contact_everyone"][
        "spend_on_contacts_that_could_not_pay"
    ] == pytest.approx(6.0)
    assert truth["netlift_plan"][
        "spend_on_contacts_that_could_not_pay"
    ] == pytest.approx(2.0)
    # Sleeping dogs: customers 4 (-0.1) and 7 (-0.05); NetLift contacts customer 4.
    assert truth["contact_everyone"]["margin_lost_to_sleeping_dogs"] == pytest.approx(
        1.5
    )
    assert truth["netlift_plan"]["margin_lost_to_sleeping_dogs"] == pytest.approx(1.0)
    assert truth["netlift_plan"]["scaled"][
        "margin_lost_to_sleeping_dogs"
    ] == pytest.approx(5.0)


def test_no_sleeping_dog_contacted_is_zero_not_minus_zero() -> None:
    chosen = np.array([1, 1, 0, 0, 0, 1, 0, 0], dtype=bool)
    lost = compare_policies(tiny_result(), ECONOMICS, chosen)["truth"]["netlift_plan"]
    assert np.copysign(1.0, lost["margin_lost_to_sleeping_dogs"]) == 1.0


def test_an_upload_has_no_truth_costs() -> None:
    result = tiny_result()
    result.campaign.truth = None
    assert compare_policies(result, ECONOMICS, NETLIFT)["truth"] is None
