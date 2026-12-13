"""T65: behavioural and invariance tests on the synthetic campaign (FR-04, NFR-07).

These tests check that the uplift models behave like effect estimators and not like
relabelled classifiers (Specification, Behavioural and Invariance Tests). They use the
synthetic campaign only: the true uplift is known there, no real data is read and the
locked test split is never touched.

The thresholds below are fixed here, before the first run. If one fails, that is a
finding for the error analysis report (docs/final-report/09-error-analysis.md), not a
reason to loosen the number silently.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import pandas as pd
import pytest
from scipy.stats import spearmanr
from sklift.metrics import qini_auc_score, qini_curve

from netlift.data.contracts import (
    SYNTHETIC_TREATMENT,
    FeatureMatrix,
    FeatureMatrixMeta,
)
from netlift.data.synthetic_campaign import CATEGORIES, CHANNELS, make_campaign
from netlift.evaluation.contracts import within_arm_bootstrap_indices
from netlift.models.meta_learners import TLearner, fit_t_learner
from netlift.utils.errors import ContractError

SEED = 42
N_ROWS = 80_000
N_TRAIN = 50_000
TOP_FRACTION = 0.10
N_DIAGNOSTIC_RESAMPLES = 200  # a diagnostic, below the 1,000 needed to report a KPI

# Pre-set thresholds.
MIN_TOP_DECILE_OVERLAP = 0.30  # random overlap would be 0.10
MIN_NOISE_RANK_CORRELATION = 0.80
MAX_UPLIFT_RESPONSE_CORRELATION = 0.95

FloatArray = npt.NDArray[np.float64]


def _params(seed: int) -> dict[str, object]:
    """Small deterministic LightGBM settings; bagging makes the seed matter."""
    return {
        "n_estimators": 60,
        "learning_rate": 0.1,
        "num_leaves": 8,
        "min_child_samples": 100,
        "subsample": 0.8,
        "subsample_freq": 1,
        "colsample_bytree": 0.8,
        "n_jobs": 1,
        "deterministic": True,
        "force_col_wise": True,
        "verbosity": -1,
        "random_state": seed,
    }


def _features(campaign: pd.DataFrame) -> pd.DataFrame:
    """Numeric feature frame: no id, treatment, outcome or truth columns."""
    columns = [
        "days_since_last_order",
        "orders_last_12m",
        "avg_basket",
        "tenure_months",
        "is_new_customer",
        "site_visits_30d",
    ]
    X = campaign[columns].astype("float64").reset_index(drop=True)
    for channel in CHANNELS:
        X[f"channel_{channel}"] = (campaign["channel"] == channel).to_numpy(float)
    codes = {name: float(i) for i, name in enumerate(CATEGORIES)}
    X["preferred_category_code"] = campaign["preferred_category"].map(codes).to_numpy()
    return X


def _matrix(
    X: pd.DataFrame,
    t: npt.ArrayLike,
    y: npt.ArrayLike,
    row_id: npt.ArrayLike,
    split: str,
) -> FeatureMatrix:
    return FeatureMatrix(
        X=X.reset_index(drop=True),
        t=np.asarray(t),
        y=np.asarray(y),
        fold=np.zeros(len(X), dtype=np.int64),
        row_id=np.asarray(row_id),
        meta=FeatureMatrixMeta(
            "synthetic",
            "conversion",
            SYNTHETIC_TREATMENT,
            SEED,
            split,  # type: ignore[arg-type]
        ),
    )


@dataclass(frozen=True)
class Bench:
    train: FeatureMatrix
    valid: FeatureMatrix
    truth_valid: pd.DataFrame
    model: TLearner
    scores: FloatArray


@pytest.fixture(scope="module")
def bench() -> Bench:
    campaign, truth = make_campaign(N_ROWS, seed=SEED)
    order = np.random.default_rng(SEED).permutation(N_ROWS)
    tr, va = order[:N_TRAIN], order[N_TRAIN:]
    X = _features(campaign)
    t = campaign["treatment"].to_numpy()
    y = campaign["conversion"].to_numpy()
    train = _matrix(X.iloc[tr], t[tr], y[tr], tr, "train")
    valid = _matrix(X.iloc[va], t[va], y[va], va, "validation")
    model = fit_t_learner(train, _params(SEED))
    return Bench(
        train=train,
        valid=valid,
        truth_valid=truth.iloc[va].reset_index(drop=True),
        model=model,
        scores=model.predict_uplift(valid.X),
    )


def _top_k(scores: FloatArray, fraction: float) -> npt.NDArray[np.intp]:
    k = int(len(scores) * fraction)
    return np.argsort(-scores, kind="stable")[:k]


def _qini_interval(
    y: npt.NDArray[np.int8],
    scores: FloatArray,
    t: npt.NDArray[np.int8],
) -> tuple[float, float]:
    """Diagnostic 95% percentile interval of the Qini coefficient, within-arm."""
    values = [
        qini_auc_score(y[i], scores[i], t[i], negative_effect=True)
        for i in within_arm_bootstrap_indices(t, N_DIAGNOSTIC_RESAMPLES, SEED)
    ]
    low, high = np.percentile(values, [2.5, 97.5])
    return float(low), float(high)


# ---------------------------------------------------------------- FR-04: outcome-blind
def test_shuffling_the_outcome_changes_no_score_and_no_allocation(bench: Bench) -> None:
    shuffled_y = np.random.default_rng(0).permutation(bench.valid.y)
    assert not np.array_equal(shuffled_y, bench.valid.y)
    shuffled = _matrix(
        bench.valid.X, bench.valid.t, shuffled_y, bench.valid.row_id, "validation"
    )
    again = bench.model.predict_uplift(shuffled.X)
    np.testing.assert_array_equal(again, bench.scores)
    np.testing.assert_array_equal(
        _top_k(again, TOP_FRACTION), _top_k(bench.scores, TOP_FRACTION)
    )


@pytest.mark.parametrize("leaked", ["conversion", "treatment", "visit", "exposure"])
def test_scoring_refuses_a_frame_that_carries_an_outcome_or_treatment_column(
    bench: Bench, leaked: str
) -> None:
    with pytest.raises(ContractError):
        bench.model.predict_uplift(bench.valid.X.assign(**{leaked: 0}))


# --------------------------------------------------------- invariance to a noise column
def _rank_correlation_after_permuting(bench: Bench, column: str) -> float:
    permuted = bench.valid.X.copy()
    permuted[column] = np.random.default_rng(1).permutation(permuted[column].to_numpy())
    changed = bench.model.predict_uplift(permuted)
    return float(spearmanr(bench.scores, changed).statistic)


def test_permuting_a_pure_noise_column_barely_moves_the_ranking(bench: Bench) -> None:
    noise = _rank_correlation_after_permuting(bench, "preferred_category_code")
    driver = _rank_correlation_after_permuting(bench, "days_since_last_order")
    assert noise >= MIN_NOISE_RANK_CORRELATION
    assert noise > driver  # the test can tell a noise column from a real driver


# --------------------------------------------------------------- rank stability, NFR-07
def test_top_decile_overlaps_after_reseeding(bench: Bench) -> None:
    other = fit_t_learner(bench.train, _params(SEED + 1)).predict_uplift(bench.valid.X)
    first = set(_top_k(bench.scores, TOP_FRACTION).tolist())
    second = set(_top_k(other, TOP_FRACTION).tolist())
    overlap = len(first & second) / len(first)
    assert overlap >= MIN_TOP_DECILE_OVERLAP


def test_same_seed_gives_identical_scores(bench: Bench) -> None:
    again = fit_t_learner(bench.train, _params(SEED)).predict_uplift(bench.valid.X)
    np.testing.assert_array_equal(again, bench.scores)


# ------------------------------------------------------ permuted treatment: zero uplift
def test_permuted_treatment_gives_an_interval_that_contains_zero(bench: Bench) -> None:
    rng = np.random.default_rng(SEED)
    train = _matrix(
        bench.train.X,
        rng.permutation(bench.train.t),
        bench.train.y,
        bench.train.row_id,
        "train",
    )
    t_valid = rng.permutation(bench.valid.t)
    scores = fit_t_learner(train, _params(SEED)).predict_uplift(bench.valid.X)
    low, high = _qini_interval(bench.valid.y, scores, t_valid)
    assert low <= 0.0 <= high


# ---------------------------------------------------------- uplift is not response
def test_uplift_ranking_is_not_the_response_ranking(bench: Bench) -> None:
    response = np.asarray(
        bench.model.treated_model.predict_proba(bench.valid.X), dtype=np.float64
    )[:, 1]
    assert spearmanr(bench.scores, response).statistic < MAX_UPLIFT_RESPONSE_CORRELATION
    # site_visits_30d raises purchase but never uplift (synthetic_campaign.py)
    visits = bench.valid.X["site_visits_30d"].to_numpy()
    assert abs(spearmanr(response, visits).statistic) > abs(
        spearmanr(bench.scores, visits).statistic
    )


# --------------------------------------------------- segment sanity against known truth
def test_persuadables_score_above_sleeping_dogs(bench: Bench) -> None:
    segment = bench.truth_valid["segment"].to_numpy()
    by_segment = pd.Series(bench.scores).groupby(segment).mean()
    assert by_segment["persuadable"] > by_segment["sleeping_dog"]


# ------------------------------------------------------------- the curve (spec item 4)
def test_qini_curve_never_falls_when_every_effect_is_positive() -> None:
    n = 1000
    t = np.arange(n) % 2
    y = t.copy()  # only treated customers convert
    uplift = np.random.default_rng(0).random(n)
    _, curve = qini_curve(y, uplift, t)
    assert np.all(np.diff(curve) >= -1e-9)


def test_qini_curve_falls_when_the_contact_hurts() -> None:
    # Spec section 30 item 4 holds only without negative effects: with sleeping
    # dogs the cumulative curve must be able to go down.
    n = 1000
    t = np.arange(n) % 2
    y = 1 - t  # only control customers convert
    uplift = np.random.default_rng(0).random(n)
    _, curve = qini_curve(y, uplift, t)
    assert np.all(np.diff(curve) <= 1e-9)
    assert curve[-1] < 0.0


# ------------------------------------------------------------------ fail loudly, NFR-07
def test_scoring_fails_loudly_on_a_missing_value(bench: Bench) -> None:
    broken = bench.valid.X.copy()
    broken.iloc[0, 0] = np.nan
    with pytest.raises(ContractError):
        bench.model.predict_uplift(broken)


def test_scoring_fails_loudly_on_a_missing_feature_column(bench: Bench) -> None:
    with pytest.raises(KeyError):
        bench.model.predict_uplift(bench.valid.X.drop(columns=["avg_basket"]))
