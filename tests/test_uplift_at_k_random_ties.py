"""Tests for the ADR 0007 evidence script that compares random tie orders."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest

from netlift.utils.errors import ContractError

ROOT = Path(__file__).resolve().parents[1]


def load_script() -> ModuleType:
    """Import scripts/uplift_at_k_random_ties.py as a module."""
    path = ROOT / "scripts" / "uplift_at_k_random_ties.py"
    spec = importlib.util.spec_from_file_location("uplift_at_k_random_ties", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def synthetic(n: int, *, tied: bool) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Outcomes, scores and arms; ``tied`` rounds the scores into a few values."""
    rng = np.random.default_rng(0)
    t = rng.integers(0, 2, n)
    y = (rng.random(n) < 0.2 + 0.1 * t).astype(np.int64)
    score = rng.normal(size=n)
    return y, (np.round(score) if tied else score), t


def test_without_ties_every_order_equals_the_tie_aware_value() -> None:
    y, score, t = synthetic(2000, tied=False)
    result = load_script().compare(y, score, t, orders=5, seed=1)
    for row in result.values():
        assert row["random_order_sd"] == 0.0
        assert row["mean_minus_tie_aware"] == pytest.approx(0.0, abs=1e-15)


def test_with_ties_the_orders_spread_around_the_tie_aware_value() -> None:
    y, score, t = synthetic(2000, tied=True)
    result = load_script().compare(y, score, t, orders=50, seed=1)
    for row in result.values():
        assert row["random_order_sd"] > 0.0
        assert row["random_order_min"] <= row["random_order_mean"]
        assert row["random_order_mean"] <= row["random_order_max"]


def test_fewer_than_two_orders_is_refused() -> None:
    y, score, t = synthetic(100, tied=False)
    with pytest.raises(ContractError, match="at least 2"):
        load_script().compare(y, score, t, orders=1, seed=1)
