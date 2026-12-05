"""Tests for scripts/run_k1_comparison.py (T44)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import numpy as np
import pandas as pd
import pytest

from netlift.evaluation.contracts import paired_difference
from netlift.utils.errors import ContractError

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "run_k1_comparison.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_k1_comparison", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["run_k1_comparison"] = module
    spec.loader.exec_module(module)
    return module


k1 = _load()

GOOD_MANIFEST = {
    "dataset": "criteo",
    "target": "conversion",
    "split_name": "validation",
    "tuned": True,
    "test_split_opened": False,
}


def _bundle(
    score: np.ndarray, y: np.ndarray, t: np.ndarray, label: str = "m"
) -> object:
    ids = np.arange(len(y), dtype=np.int64)
    return k1.Bundle(label, ids, score.astype(np.float64), y, t, GOOD_MANIFEST)


def test_incremental_conversions_hand_computed() -> None:
    # n=10, k=0.4 -> 4 contacts: rows 0..3. Treated: rows 0,1 (y=1,0); control: 2,3 (y=0,0).
    score = np.arange(10, 0, -1, dtype=np.float64)
    t = np.array([1, 1, 0, 0, 1, 0, 1, 0, 1, 0], dtype=np.int64)
    y = np.array([1, 0, 0, 0, 1, 1, 0, 0, 0, 0], dtype=np.int64)
    # treated rate 1/2, control rate 0/2 -> 0.5 * 4 contacts = 2.0
    conversions = k1.incremental_conversions_at_k(y, score, t, k=0.4)
    assert conversions == pytest.approx(2.0)
    assert k1.crosscheck_gap(_bundle(score, y, t), conversions, k=0.4) == 0.0


def test_single_arm_selection_is_rejected() -> None:
    score = np.array([3.0, 2.0, 1.0, 0.5])
    t = np.array([1, 1, 0, 0], dtype=np.int64)
    y = np.array([1, 0, 0, 1], dtype=np.int64)
    with pytest.raises(ContractError):
        k1.incremental_conversions_at_k(y, score, t, k=0.5)  # top 2 are both treated


@pytest.mark.parametrize("swap", [False, True])
def test_cutoff_tie_shares_the_last_contact(swap: bool) -> None:
    # One of two equally scored treated rows fits. Their combined outcome is 0.5.
    score = np.array([5.0, 4.0, 3.0, 3.0, 2.0, 1.0])
    t = np.array([1, 0, 1, 1, 0, 0])
    y = np.array([1, 0, 1, 0, 0, 1])
    if swap:
        y[[2, 3]] = y[[3, 2]]
    bundle = _bundle(score, y, t)
    conversions = k1.incremental_conversions_at_k(y, score, t, k=0.5)
    assert conversions == pytest.approx(2.25)
    assert k1.crosscheck_gap(bundle, conversions, k=0.5) == pytest.approx(0.0)
    assert k1.crosscheck_gap(bundle, conversions + 3, k=0.5) == pytest.approx(1.0)


@pytest.mark.parametrize("swap", [False, True])
def test_cutoff_tie_provides_control_arm(swap: bool) -> None:
    score = np.array([3.0, 2.0, 2.0, 1.0])
    t = np.array([1, 0, 1, 0])
    if swap:
        t[[1, 2]] = t[[2, 1]]
    y = t.copy()
    assert k1.incremental_conversions_at_k(y, score, t, k=0.5) == pytest.approx(2.0)


def test_response_manifest_rejects_uplift_bundle() -> None:
    uplift_like = {**GOOD_MANIFEST, "score_kind": "uplift", "family": "x_learner"}
    with pytest.raises(ContractError, match="score_kind='uplift'"):
        k1.check_response_manifest(uplift_like)

    # The original test for 'score_kind: response'
    k1.check_response_manifest({**GOOD_MANIFEST, "score_kind": "response"})

    # New test: accepts a response model identified by 'baseline'
    k1.check_response_manifest({**GOOD_MANIFEST, "baseline": "response-model-tuned"})


def test_manifest_rejects_opened_test_split() -> None:
    with pytest.raises(ContractError):
        k1.check_response_manifest(
            {**GOOD_MANIFEST, "score_kind": "response", "test_split_opened": True}
        )


def test_align_rejects_missing_row_and_sorts() -> None:
    outcomes = pd.DataFrame(
        {"row_id": [2, 0, 1, 3], "y": [0, 1, 0, 1], "t": [0, 1, 1, 0]}
    )
    scores = pd.DataFrame({"row_id": [3, 1, 0, 2], "score": [0.1, 0.2, 0.3, 0.4]})
    bundle = k1.align_bundle("m", scores, outcomes, GOOD_MANIFEST)
    assert bundle.row_id.tolist() == [0, 1, 2, 3]
    assert bundle.score.tolist() == [0.3, 0.2, 0.4, 0.1]
    with pytest.raises(ContractError):
        k1.align_bundle("m", scores.iloc[:3], outcomes, GOOD_MANIFEST)


def test_paired_comparison_same_scores_gives_zero_difference() -> None:
    rng = np.random.default_rng(0)
    n = 4000
    t = rng.integers(0, 2, n).astype(np.int64)
    y = (rng.random(n) < 0.05 + 0.03 * t).astype(np.int64)
    score = rng.random(n)
    a = k1.policy_metric(_bundle(score, y, t), n_resamples=50)
    b = k1.policy_metric(_bundle(score, y, t), n_resamples=50)
    diff = paired_difference(a, b)
    assert diff.value == 0.0 and diff.ci_low == 0.0 and diff.ci_high == 0.0
    assert a.resample_fingerprint == b.resample_fingerprint


def test_informative_scores_beat_random_scores() -> None:
    rng = np.random.default_rng(1)
    n = 20000
    t = rng.integers(0, 2, n).astype(np.int64)
    persuadable = rng.random(n) < 0.2
    y = (rng.random(n) < 0.02 + 0.30 * persuadable * t).astype(np.int64)
    good = persuadable + rng.normal(0, 0.1, n)
    noise = rng.random(n)
    a = k1.policy_metric(_bundle(good, y, t), n_resamples=100)
    b = k1.policy_metric(_bundle(noise, y, t), n_resamples=100)
    diff = paired_difference(a, b)
    assert diff.ci_low > 0.0
    assert k1.verdict(diff).startswith("UPLIFT_BETTER")


def test_response_manifest_rejects_uplift_with_baseline() -> None:
    bad = {**GOOD_MANIFEST, "score_kind": "uplift", "baseline": "response_model"}
    with pytest.raises(ContractError):
        k1.check_response_manifest(bad)


def test_response_manifest_rejects_explicit_null_score_kind() -> None:
    bad = {**GOOD_MANIFEST, "score_kind": None, "baseline": "response-model-tuned"}
    with pytest.raises(ContractError):
        k1.check_response_manifest(bad)


def test_response_manifest_accepts_missing_score_kind_with_legacy_baseline() -> None:
    legacy = {**GOOD_MANIFEST, "baseline": "response-model-tuned"}
    k1.check_response_manifest(legacy)  # Should not raise
