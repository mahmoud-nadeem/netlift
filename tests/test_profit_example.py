"""The profit example and the test-split decile measurement (ADR 0010)."""

from __future__ import annotations

import numpy as np
import pytest

from netlift.decision.config import DecisionSettings
from netlift.decision.deciles import fit_decile_table, measure_with_edges
from netlift.decision.profit import (
    ProfitExample,
    profit_comparison,
    recommendations,
    subset_conversions,
)
from netlift.evaluation.metrics import uplift_at_k
from netlift.utils.errors import ContractError

SETTINGS = DecisionSettings(min_control_events_per_decile=10, n_resamples=200)
EXAMPLE = ProfitExample(
    median_order_value=61.22,
    gross_margin=0.40,
    cpm=11.66,
    impressions_per_contact=10,
    sensitivity_impressions=(5, 20),
    k=0.2,
)


def synthetic(n: int = 40_000) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Outcomes, arms, a champion score that ranks the effect, and a response score."""
    rng = np.random.default_rng(3)
    t = (rng.random(n) < 0.85).astype(np.int64)
    x = rng.normal(size=n)
    y = (rng.random(n) < 0.03 + 0.04 * t * (x > 0.5)).astype(np.int64)
    champion = 0.02 * x + rng.normal(scale=0.005, size=n)
    response = 0.5 * x + rng.normal(size=n)
    return y, t, champion, response


def test_the_margin_and_the_cost_follow_the_stated_inputs() -> None:
    assert EXAMPLE.margin == pytest.approx(24.488)
    assert EXAMPLE.cost(10) == pytest.approx(0.1166)
    assert EXAMPLE.impressions() == (10, 5, 20)


def test_inputs_that_make_the_example_meaningless_are_refused() -> None:
    with pytest.raises(ContractError):
        ProfitExample(61.22, 1.5, 11.66, 10, (5, 20), 0.2)
    with pytest.raises(ContractError):
        ProfitExample(61.22, 0.4, 11.66, 0, (5, 20), 0.2)


def test_subset_conversions_by_hand() -> None:
    y = np.array([1, 0, 1, 0, 0, 1])
    t = np.array([1, 1, 1, 0, 0, 0])
    mask = np.array([True, True, False, True, True, False])
    # treated rate 1/2, control rate 0/2, four rows: 0.5 x 4 = 2
    assert subset_conversions(y, t, mask) == (2.0, 4)
    assert subset_conversions(y, t, np.zeros(6, dtype=bool)) == (0.0, 0)


def test_the_frozen_edges_reproduce_the_validation_table_on_the_same_rows() -> None:
    y, t, champion, _ = synthetic()
    table = fit_decile_table(champion, y, t, SETTINGS)
    again = measure_with_edges(table, champion, y, t, split_name="validation")
    assert again == table


def test_another_split_keeps_the_edges_and_is_labelled() -> None:
    y, t, champion, _ = synthetic()
    table = fit_decile_table(champion[:20_000], y[:20_000], t[:20_000], SETTINGS)
    other = measure_with_edges(
        table, champion[20_000:], y[20_000:], t[20_000:], split_name="test"
    )
    assert other.edges == table.edges and other.split_name == "test"
    assert sum(row.rows for row in other.rows) == 20_000


def test_profit_max_contacts_only_contact_deciles_above_cost_over_margin() -> None:
    y, t, champion, _ = synthetic()
    table = fit_decile_table(champion, y, t, SETTINGS)
    action = recommendations(table, champion, 10)
    result = profit_comparison(
        y,
        t,
        champion,
        table,
        10,
        EXAMPLE,
        *(
            uplift_at_k(
                y,
                s,
                t,
                k=0.2,
                strategy="overall",
                n_resamples=200,
                seed=42,
                split_name="validation",
                dataset="synthetic",
                confidence_level=0.95,
                row_ids=np.arange(len(y), dtype=np.int64),
            )
            for s in (champion, synthetic()[3])
        ),
    )
    for n in EXAMPLE.impressions():
        chosen = (action == "contact") & (champion > EXAMPLE.cost(n) / EXAMPLE.margin)
        scenario = result["scenarios"][f"{n}_impressions"]
        assert scenario["policies"]["champion_profit_max"]["contacts"] == int(
            chosen.sum()
        )
        policies = scenario["policies"]
        point = scenario["paired_differences"][
            "champion_profit_max_minus_response_top_k"
        ][0]
        assert point == pytest.approx(
            policies["champion_profit_max"]["incremental_profit"][0]
            - policies["response_top_k"]["incremental_profit"][0]
        )


def test_top_k_results_on_other_resamples_are_refused() -> None:
    y, t, champion, response = synthetic()
    table = fit_decile_table(champion, y, t, SETTINGS)
    common = {
        "k": 0.2,
        "strategy": "overall",
        "n_resamples": 200,
        "split_name": "validation",
        "dataset": "synthetic",
        "confidence_level": 0.95,
        "row_ids": np.arange(40_000, dtype=np.int64),
    }
    with pytest.raises(ContractError, match="different resamples"):
        profit_comparison(
            y,
            t,
            champion,
            table,
            10,
            EXAMPLE,
            uplift_at_k(y, champion, t, seed=42, **common),
            uplift_at_k(y, response, t, seed=7, **common),
        )
