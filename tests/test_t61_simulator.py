"""Regression tests for the T61 prototype's fixed-target selection."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

from netlift.utils.errors import ContractError

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "t61_policy_simulator.py"
_spec = importlib.util.spec_from_file_location("t61_policy_simulator", SCRIPT)
assert _spec is not None and _spec.loader is not None
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
fixed_target_mask = _module.fixed_target_mask

SCORE = np.array([0.5, 0.25, 0.25, -0.1])
RECS = np.array(["contact", "contact", "contact", "suppress"])


def test_zero_target_contacts_nobody() -> None:
    """A target of zero needs no contacts (regression: it used to select one)."""
    chosen, goal, reachable = fixed_target_mask(SCORE, RECS, 0.0)
    assert not chosen.any()
    assert goal == 0.0
    assert reachable


@pytest.mark.parametrize("target", [-0.001, -1.0, float("nan"), float("inf")])
def test_negative_or_non_finite_target_is_rejected(target: float) -> None:
    """Negative, NaN and infinite targets raise instead of selecting anyone."""
    with pytest.raises(ContractError):
        fixed_target_mask(SCORE, RECS, target)


def test_smallest_top_scored_prefix_reaches_the_target() -> None:
    """The chosen set is the shortest top-scored prefix whose uplift sum reaches it."""
    chosen, goal, reachable = fixed_target_mask(SCORE, RECS, 0.75)
    assert chosen.tolist() == [True, True, False, False]
    assert goal == 0.75
    assert reachable


def test_small_positive_target_selects_one_customer() -> None:
    """A tiny positive target still needs the single best customer."""
    chosen, _, reachable = fixed_target_mask(SCORE, RECS, 0.01)
    assert chosen.tolist() == [True, False, False, False]
    assert reachable


def test_unreachable_target_takes_every_eligible_customer() -> None:
    """When the target is out of reach, all eligible customers are contacted."""
    chosen, _, reachable = fixed_target_mask(SCORE, RECS, 5.0)
    assert chosen.tolist() == [True, True, True, False]
    assert not reachable


def test_default_target_is_half_of_the_eligible_uplift() -> None:
    """With no target, the prototype default is half the summed eligible uplift."""
    chosen, goal, reachable = fixed_target_mask(SCORE, RECS, None)
    assert goal == 0.5
    assert chosen.tolist() == [True, False, False, False]
    assert reachable


def test_customers_without_a_contact_recommendation_are_never_chosen() -> None:
    """Only 'contact' recommendations with positive uplift are eligible."""
    recs = np.array(["no_action", "contact", "contact", "suppress"])
    chosen, _, _ = fixed_target_mask(SCORE, recs, 0.4)
    assert chosen.tolist() == [False, True, True, False]
