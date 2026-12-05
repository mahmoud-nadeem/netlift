"""Tests for the planner's cost accounting (netlift.decision.costs, T77)."""

from __future__ import annotations

import numpy as np
import pytest

from netlift.decision.config import DecisionSettings
from netlift.decision.costs import Economics, customer_values, plan_campaign, select
from netlift.decision.deciles import DecileRow, DecileTable, fit_decile_table
from netlift.utils.errors import ContractError


def hand_table() -> DecileTable:
    """Deciles with round rates: treated 10%, control 6% in decile 1, and so on."""
    rows = []
    for number in range(1, 11):
        treated_events = 11 - number  # 10%, 9%, ..., 1% of 100 treated rows
        control_events = max(0, 7 - number)  # 6%, 5%, ..., 0% of 100 control rows
        rows.append(
            DecileRow(
                decile=number,
                rows=200,
                treated=100,
                control=100,
                treated_events=treated_events,
                control_events=control_events,
                uplift=(treated_events - control_events) / 100,
                ci_low=0.0,
                ci_high=0.1,
            )
        )
    edges = tuple(float(x) for x in np.linspace(0.9, 0.1, 9))
    return DecileTable(
        edges=edges,
        rows=tuple(rows),
        split_name="validation",
        n_resamples=200,
        confidence_level=0.95,
        seed=7,
    )


def test_customer_values_by_hand() -> None:
    economics = Economics(contact_cost=0.5, offer_cost=2.0, margin=40.0)
    values = customer_values([1, 7], hand_table(), economics)
    # Decile 1: uplift 0.10 - 0.06 = 0.04, treated rate 0.10.
    assert values["uplift"][0] == pytest.approx(0.04)
    assert values["treated_rate"][0] == pytest.approx(0.10)
    assert values["expected_cost"][0] == pytest.approx(0.5 + 2.0 * 0.10)
    assert values["expected_profit"][0] == pytest.approx(40 * 0.04 - 0.7)
    # Decile 7: treated 4%, control 0%.
    assert values["uplift"][1] == pytest.approx(0.04)
    assert values["expected_cost"][1] == pytest.approx(0.5 + 2.0 * 0.04)


def test_the_totals_add_up_by_hand() -> None:
    economics = Economics(contact_cost=0.5, offer_cost=2.0, margin=40.0)
    plan = plan_campaign(
        "profit_maximising",
        scores=[0.9, 0.8, 0.1],
        deciles=[1, 1, 7],
        recommendations=["contact", "contact", "contact"],
        table=hand_table(),
        economics=economics,
    )
    assert plan.contacts == 3
    assert plan.contact_cost_total == pytest.approx(1.5)
    assert plan.expected_redemptions.value == pytest.approx(0.10 + 0.10 + 0.04)
    assert plan.offer_cost_total.value == pytest.approx(2.0 * 0.24)
    assert plan.total_cost.value == pytest.approx(1.5 + 0.48)
    assert plan.incremental_conversions.value == pytest.approx(0.12)
    assert plan.incremental_revenue.value == pytest.approx(40 * 0.12)
    assert plan.profit.value == pytest.approx(40 * 0.12 - 1.5 - 0.48)
    for estimate in (plan.total_cost, plan.incremental_conversions, plan.profit):
        assert estimate.ci_low <= estimate.ci_high


def test_the_budget_limits_the_expected_total_cost_including_offers() -> None:
    economics = Economics(contact_cost=1.0, offer_cost=10.0, margin=50.0, budget=4.0)
    values = customer_values([1, 1, 1, 1], hand_table(), economics)
    # Each customer costs 1 + 10 * 0.10 = 2.0, so a budget of 4 buys two, not four.
    chosen = select(
        "fixed_budget", [0.4, 0.9, 0.1, 0.7], ["contact"] * 4, values, economics
    )
    assert chosen.tolist() == [False, True, False, True]


def test_fixed_budget_contacts_only_contact_recommendations() -> None:
    economics = Economics(contact_cost=1.0, offer_cost=0.0, margin=50.0, budget=100.0)
    values = customer_values([1, 1, 1], hand_table(), economics)
    chosen = select(
        "fixed_budget",
        [0.9, 0.8, 0.7],
        ["contact", "no_action", "suppress"],
        values,
        economics,
    )
    assert chosen.tolist() == [True, False, False]


def test_profit_maximising_drops_customers_with_negative_expected_profit() -> None:
    economics = Economics(contact_cost=0.5, offer_cost=0.0, margin=10.0)
    # Decile 1: 10 * 0.04 - 0.5 = -0.1 (dropped); with margin 20 it would be +0.3.
    values = customer_values([1], hand_table(), economics)
    assert select(
        "profit_maximising", [0.9], ["contact"], values, economics
    ).tolist() == [False]
    richer = Economics(contact_cost=0.5, offer_cost=0.0, margin=20.0)
    values = customer_values([1], hand_table(), richer)
    assert select("profit_maximising", [0.9], ["contact"], values, richer).tolist() == [
        True
    ]


def test_suppression_only_contacts_everyone_but_suppress() -> None:
    economics = Economics(contact_cost=0.1, offer_cost=0.0, margin=1.0)
    values = customer_values([1, 2, 3], hand_table(), economics)
    chosen = select(
        "suppression_only",
        [0.3, 0.2, 0.1],
        ["contact", "no_action", "suppress"],
        values,
        economics,
    )
    assert chosen.tolist() == [True, True, False]


def test_one_customer_reproduces_the_decile_tables_interval() -> None:
    """The planner's draws are the decile table's own within-arm bootstrap."""
    rng = np.random.default_rng(0)
    n = 20_000
    score = rng.normal(size=n)
    t = rng.integers(0, 2, n)
    y = (rng.random(n) < 0.1 + 0.05 * t * (score > 0)).astype(int)
    settings = DecisionSettings(min_control_events_per_decile=10, n_resamples=500)
    table = fit_decile_table(score, y, t, settings)
    plan = plan_campaign(
        "suppression_only",
        scores=[0.0],
        deciles=[3],
        recommendations=["contact"],
        table=table,
        economics=Economics(contact_cost=0.0, offer_cost=0.0, margin=1.0),
    )
    row = table.row(3)
    assert plan.incremental_conversions.value == pytest.approx(row.uplift)
    assert plan.incremental_conversions.ci_low == pytest.approx(row.ci_low)
    assert plan.incremental_conversions.ci_high == pytest.approx(row.ci_high)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"contact_cost": -1.0, "offer_cost": 0.0, "margin": 1.0},
        {"contact_cost": 1.0, "offer_cost": float("nan"), "margin": 1.0},
        {"contact_cost": 1.0, "offer_cost": 0.0, "margin": 1.0, "budget": -5.0},
    ],
)
def test_invalid_assumptions_are_refused(kwargs: dict[str, float]) -> None:
    with pytest.raises(ContractError):
        Economics(**kwargs)


def test_fixed_budget_without_a_budget_and_unknown_modes_are_refused() -> None:
    economics = Economics(contact_cost=1.0, offer_cost=0.0, margin=1.0)
    values = customer_values([1], hand_table(), economics)
    with pytest.raises(ContractError, match="needs a budget"):
        select("fixed_budget", [0.1], ["contact"], values, economics)
    with pytest.raises(ContractError, match="policy mode"):
        select("fixed_target", [0.1], ["contact"], values, economics)
