"""Tests for the evaluation metrics (T39): hand-computed values first, then the bootstrap.

Hand-computed fixtures
----------------------
Fixture A (Qini, AUUC). Eight rows, listed here in score order (best first)::

    row  uplift  t  y
     0    0.8    1  1
     1    0.7    0  0
     2    0.6    1  1
     3    0.5    0  1
     4    0.4    1  0
     5    0.3    0  0
     6    0.2    1  0
     7    0.1    0  0

Cumulative counts after the top m rows (T treated, C control, Y1 treated
conversions, Y0 control conversions)::

    m   T  C  Y1  Y0   Qini = Y1 - Y0*T/C      Uplift = (Y1/T - Y0/C)*m
    1   1  0  1   0    1                        1
    2   1  1  1   0    1                        2
    3   2  1  2   0    2                        3
    4   2  2  2   1    2 - 1*1     = 1          (1 - 1/2)*4 = 2
    5   3  2  2   1    2 - 3/2     = 1/2        (2/3 - 1/2)*5 = 5/6
    6   3  3  2   1    2 - 1       = 1          (2/3 - 1/3)*6 = 2
    7   4  3  2   1    2 - 4/3     = 2/3        (1/2 - 1/3)*7 = 7/6
    8   4  4  2   1    2 - 1       = 1          (1/2 - 1/4)*8 = 2

Qini curve points (0..8): 0, 1, 1, 2, 1, 1/2, 1, 2/3, 1. Trapezoid area = 23/3.
Random line: (0, 0) to (8, 1), area 4.
Perfect Qini curve: score +1 for a treated converter, -1 for a control converter,
0 otherwise. Blocks: rows {0, 2} (+1) end at m=2 with value 2; rows {1,4,5,6,7} (0)
end at m=7 with T=4, C=3, Y1=2, Y0=0, value 2; row {3} (-1) ends at m=8 with
value 1. Points (0,0), (2,2), (7,2), (8,1): area 2 + 10 + 3/2 = 13.5.
Qini coefficient = (23/3 - 4) / (13.5 - 4) = (11/3) / (19/2) = 22/57.

Uplift curve points (0..8): 0, 1, 2, 3, 2, 5/6, 2, 7/6, 2. Trapezoid area = 13.
Random line: (0, 0) to (8, 2), area 8.
Perfect uplift curve (scikit-uplift): control responders (y=1, t=0) = 1 (row 3),
treated non-responders (y=0, t=1) = 2 (rows 4, 6). Since 1 > 2 is false, the
ideal score is 2*(y == t) + t: rows {0, 2} -> 3, rows {1, 5, 7} -> 2,
rows {4, 6} -> 1, row {3} -> 0. Block ends: m=2 -> (2/2)*2 = 2;
m=5 (T=2, C=3, Y1=2, Y0=0) -> 5; m=7 (T=4, C=3, Y1=2, Y0=0) -> (2/4)*7 = 3.5;
m=8 -> (1/2 - 1/4)*8 = 2. Points (0,0), (2,2), (5,5), (7,3.5), (8,2):
area 2 + 10.5 + 8.5 + 2.75 = 23.75.
AUUC = (13 - 8) / (23.75 - 8) = 5 / 15.75 = 20/63.

The perfect-curve rule above is scikit-uplift 0.5.1's; it was confirmed because the
hand derivation reproduces the library's value, not assumed.

Fixture B (uplift@k). Eight rows in score order, t/y: (1,1) (1,1) (1,0) (0,1)
(0,0) (1,0) (0,0) (0,0). Four treated (y = 1, 1, 0, 0) and four control
(y = 1, 0, 0, 0).

  overall,  k=0.5: top 4 rows = (1,1) (1,1) (1,0) (0,1): treated 2/3, control 1/1 -> -1/3.
  by_group, k=0.5: top 2 treated = 1, 1 -> 1; top 2 control = 1, 0 -> 1/2     -> +1/2.

k must lie strictly between 0 and 1 (scikit-uplift 0.5.1 rejects a float k of 1.0
and reads an int as a row count), so there is no k = 1 fixture: the harness
refuses it with a ContractError instead of translating it.
"""

from __future__ import annotations

from importlib import metadata
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest
import sklift.metrics as sk_metrics  # type: ignore[import-untyped]

from netlift.evaluation import metrics as metrics_module
from netlift.evaluation.contracts import (
    MetricResult,
    fingerprint_evaluation_set,
    fingerprint_indices,
    paired_difference,
    within_arm_bootstrap_indices,
)
from netlift.evaluation.metrics import (
    auuc,
    point_auuc,
    point_qini_coefficient,
    point_uplift_at_k,
    qini_coefficient,
    uplift_at_k,
)
from netlift.utils.errors import ContractError

# Fixture A, deliberately NOT in score order so the sort is exercised.
_A_ORDER = [3, 6, 0, 7, 2, 5, 1, 4]
_A_UPLIFT = np.array([0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1])
_A_T = np.array([1, 0, 1, 0, 1, 0, 1, 0])
_A_Y = np.array([1, 0, 1, 1, 0, 0, 0, 0])
A_UPLIFT = _A_UPLIFT[_A_ORDER]
A_T = _A_T[_A_ORDER]
A_Y = _A_Y[_A_ORDER]

_B_ORDER = [5, 2, 7, 0, 3, 6, 1, 4]
_B_UPLIFT = np.array([0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2])
_B_T = np.array([1, 1, 1, 0, 0, 1, 0, 0])
_B_Y = np.array([1, 1, 0, 1, 0, 0, 0, 0])
B_UPLIFT = _B_UPLIFT[_B_ORDER]
B_T = _B_T[_B_ORDER]
B_Y = _B_Y[_B_ORDER]

N_RESAMPLES = 50  # unit tests only; a reported result needs 1,000 (log_metric_result).
N_ROWS = 600
# Interface 1 row ids: positions in a raw file, deliberately not 0..n-1.
ROW_IDS = np.arange(N_ROWS, dtype=np.int64) + 100


def _data(
    n: int = 600, seed: int = 0
) -> tuple[npt.NDArray[np.int64], npt.NDArray[np.float64], npt.NDArray[np.int64]]:
    rng = np.random.default_rng(seed)
    t = rng.integers(0, 2, n)
    x = rng.normal(size=n)
    y = (rng.random(n) < 0.15 + 0.15 * t * (x > 0)).astype(np.int64)
    uplift = x + rng.normal(0.0, 0.5, n)
    return y, uplift, t


def _arguments(**overrides: Any) -> dict[str, Any]:
    """Every keyword a metric needs; ``split_name``, ``row_ids`` and ``dataset`` are required."""
    arguments: dict[str, Any] = {
        "n_resamples": N_RESAMPLES,
        "confidence_level": 0.95,
        "seed": 7,
        "split_name": "validation",
        "row_ids": ROW_IDS,
        "dataset": "synthetic",
    }
    arguments.update(overrides)
    return arguments


def _run(metric: Any, **overrides: Any) -> MetricResult:
    y, uplift, t = _data()
    result: MetricResult = metric(y, uplift, t, **_arguments(**overrides))
    return result


METRICS = [qini_coefficient, auuc, uplift_at_k]


# --------------------------------------------------------------------------- #
# Hand-computed point estimates (independent of scikit-uplift's own output)
# --------------------------------------------------------------------------- #


def test_hand_computed_qini_coefficient() -> None:
    assert point_qini_coefficient(A_Y, A_UPLIFT, A_T) == pytest.approx(22 / 57)


def test_hand_computed_auuc() -> None:
    """20/63: derivation in the module docstring (perfect-curve area 23.75)."""
    assert point_auuc(A_Y, A_UPLIFT, A_T) == pytest.approx(20 / 63)


@pytest.mark.parametrize(
    ("k", "strategy", "expected"),
    [
        (0.5, "overall", -1 / 3),
        (0.5, "by_group", 1 / 2),
    ],
)
def test_hand_computed_uplift_at_k(k: float, strategy: str, expected: float) -> None:
    value = point_uplift_at_k(B_Y, B_UPLIFT, B_T, k=k, strategy=strategy)
    assert value == pytest.approx(expected)


def test_the_two_uplift_at_k_strategies_differ_on_fixture_b() -> None:
    overall = point_uplift_at_k(B_Y, B_UPLIFT, B_T, k=0.5, strategy="overall")
    by_group = point_uplift_at_k(B_Y, B_UPLIFT, B_T, k=0.5, strategy="by_group")
    assert overall != pytest.approx(by_group)


# --------------------------------------------------------------------------- #
# Cross-check of the wrapper's point estimate against scikit-uplift itself
# --------------------------------------------------------------------------- #


def test_point_estimates_match_scikit_uplift() -> None:
    y, uplift, t = _data()
    assert _run(qini_coefficient).value == pytest.approx(
        sk_metrics.qini_auc_score(y, uplift, t, negative_effect=True)
    )
    assert _run(auuc).value == pytest.approx(sk_metrics.uplift_auc_score(y, uplift, t))
    for strategy in ("overall", "by_group"):
        wrapped = _run(uplift_at_k, k=0.2, strategy=strategy).value
        direct = sk_metrics.uplift_at_k(y, uplift, t, strategy=strategy, k=0.2)
        assert wrapped == pytest.approx(direct)


def test_library_fields_come_from_the_installed_package() -> None:
    result = _run(qini_coefficient)
    assert result.library == "scikit-uplift"
    assert result.library_version == metadata.version("scikit-uplift")
    assert result.settings == {"negative_effect": "true"}


# --------------------------------------------------------------------------- #
# Determinism, interval, fingerprints, split name
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("metric", METRICS)
def test_same_inputs_and_seed_give_identical_results(metric: Any) -> None:
    assert _run(metric) == _run(metric)


@pytest.mark.parametrize("metric", METRICS)
def test_a_different_seed_changes_the_resamples_and_fingerprint(metric: Any) -> None:
    first, second = _run(metric, seed=1), _run(metric, seed=2)
    assert first.value == second.value
    assert first.resample_fingerprint != second.resample_fingerprint
    assert first.resamples != second.resamples


@pytest.mark.parametrize("metric", METRICS)
def test_interval_is_the_percentile_interval_of_the_resamples(metric: Any) -> None:
    result = _run(metric)
    low, high = np.percentile(result.resamples, [2.5, 97.5])
    assert result.n_resamples == N_RESAMPLES == len(result.resamples)
    assert result.ci_low == pytest.approx(low)
    assert result.ci_high == pytest.approx(high)
    assert result.ci_low <= result.ci_high
    assert result.confidence_level == 0.95


@pytest.mark.parametrize("metric", METRICS)
def test_a_lower_confidence_level_gives_a_nested_interval(metric: Any) -> None:
    wide = _run(metric, confidence_level=0.95)
    narrow = _run(metric, confidence_level=0.80)
    assert wide.ci_low <= narrow.ci_low <= narrow.ci_high <= wide.ci_high


@pytest.mark.parametrize("metric", METRICS)
def test_fingerprints_match_the_frozen_contract(metric: Any) -> None:
    y, _, t = _data()
    result = _run(metric)
    assert result.resample_fingerprint == fingerprint_indices(
        within_arm_bootstrap_indices(t, N_RESAMPLES, 7)
    )
    assert result.evaluation_fingerprint == fingerprint_evaluation_set(
        y, t, row_ids=ROW_IDS, dataset="synthetic"
    )


@pytest.mark.parametrize("metric", METRICS)
def test_split_name_is_recorded_and_validated(metric: Any) -> None:
    assert _run(metric, split_name="validation").split_name == "validation"
    assert _run(metric, split_name="train").split_name == "train"
    assert _run(metric, split_name="test").split_name == "test"
    with pytest.raises(ContractError, match="split_name"):
        _run(metric, split_name="holdout")


@pytest.mark.parametrize("metric", METRICS)
@pytest.mark.parametrize("missing", ["split_name", "row_ids", "dataset"])
def test_split_name_row_ids_and_dataset_have_no_default(
    metric: Any, missing: str
) -> None:
    y, uplift, t = _data()
    arguments = _arguments()
    del arguments[missing]
    with pytest.raises(TypeError, match=missing):
        metric(y, uplift, t, **arguments)


@pytest.mark.parametrize("metric", METRICS)
def test_the_evaluation_fingerprint_binds_row_ids_and_dataset(metric: Any) -> None:
    base = _run(metric)
    shifted = _run(metric, row_ids=ROW_IDS + 1)
    reordered = _run(metric, row_ids=ROW_IDS[::-1])
    other_dataset = _run(metric, dataset="criteo")
    fingerprints = {
        base.evaluation_fingerprint,
        shifted.evaluation_fingerprint,
        reordered.evaluation_fingerprint,
        other_dataset.evaluation_fingerprint,
    }
    assert len(fingerprints) == 4
    # The resamples depend on t only, so they are unchanged.
    assert other_dataset.resamples == base.resamples


@pytest.mark.parametrize("metric", METRICS)
@pytest.mark.parametrize(
    ("override", "match"),
    [
        ({"row_ids": ROW_IDS[:-1]}, "same length"),
        ({"row_ids": ROW_IDS - 101}, "non-negative integers"),
        ({"row_ids": ROW_IDS.astype(np.float64)}, "non-negative integers"),
        ({"row_ids": ROW_IDS.reshape(2, -1)}, "one-dimensional"),
        ({"dataset": "movielens"}, "dataset must be one of"),
    ],
)
def test_invalid_row_ids_and_dataset_are_rejected(
    metric: Any, override: dict[str, Any], match: str
) -> None:
    with pytest.raises(ContractError, match=match):
        _run(metric, **override)


def test_bad_row_ids_fail_before_any_resampling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def must_not_run(*args: Any, **kwargs: Any) -> float:
        raise AssertionError("the bootstrap started before row_ids were validated")

    monkeypatch.setattr(metrics_module.sk_metrics, "qini_auc_score", must_not_run)
    with pytest.raises(ContractError, match="same length"):
        _run(qini_coefficient, row_ids=ROW_IDS[:-1])


def test_resamples_are_the_metric_on_the_contract_indices() -> None:
    """The first resample value is the point metric on the first contract resample."""
    y, uplift, t = _data()
    first = next(within_arm_bootstrap_indices(t, N_RESAMPLES, 7))
    expected = point_qini_coefficient(y[first], uplift[first], t[first])
    assert _run(qini_coefficient).resamples[0] == pytest.approx(expected)


# --------------------------------------------------------------------------- #
# uplift@k keys and settings
# --------------------------------------------------------------------------- #


def test_metric_keys_differ_for_different_k_and_strategy() -> None:
    keys = {
        _run(uplift_at_k, k=0.1).metric_key,
        _run(uplift_at_k, k=0.3).metric_key,
        _run(uplift_at_k, k=0.3, strategy="by_group").metric_key,
    }
    assert keys == {
        "uplift_at_10pct_overall",
        "uplift_at_30pct_overall",
        "uplift_at_30pct_by_group",
    }


# --------------------------------------------------------------------------- #
# Paired difference
# --------------------------------------------------------------------------- #


def test_paired_difference_of_two_scorers_on_the_same_resamples() -> None:
    y, uplift, t = _data()
    noise = np.random.default_rng(3).normal(size=uplift.size)
    good = qini_coefficient(y, uplift, t, **_arguments())
    random_scores = qini_coefficient(y, noise, t, **_arguments())
    difference = paired_difference(good, random_scores)
    per_resample = np.asarray(good.resamples) - np.asarray(random_scores.resamples)
    assert difference.name == "qini_coefficient_difference"
    assert difference.value == pytest.approx(good.value - random_scores.value)
    assert difference.ci_low == pytest.approx(np.percentile(per_resample, 2.5))
    assert good.resample_fingerprint == random_scores.resample_fingerprint


def test_paired_difference_refuses_different_splits_k_rows_or_outcomes() -> None:
    with pytest.raises(ContractError, match="split_name"):
        paired_difference(_run(auuc), _run(auuc, split_name="train"))
    with pytest.raises(ContractError, match="settings"):
        paired_difference(_run(uplift_at_k, k=0.1), _run(uplift_at_k, k=0.3))
    y, uplift, t = _data()
    other_y = np.where(np.arange(y.size) % 7 == 0, 1 - y, y)
    with pytest.raises(ContractError, match="evaluation_fingerprint"):
        paired_difference(
            qini_coefficient(y, uplift, t, **_arguments()),
            qini_coefficient(other_y, uplift, t, **_arguments()),
        )
    # Same y and t, different rows (ADR 0004): a different row order or dataset.
    with pytest.raises(ContractError, match="evaluation_fingerprint"):
        paired_difference(_run(auuc), _run(auuc, row_ids=ROW_IDS[::-1]))
    with pytest.raises(ContractError, match="evaluation_fingerprint"):
        paired_difference(_run(auuc), _run(auuc, dataset="criteo"))


# --------------------------------------------------------------------------- #
# Invalid input and undefined results
# --------------------------------------------------------------------------- #


def _call(metric: Any, y: Any, uplift: Any, t: Any, **extra: Any) -> MetricResult:
    arguments = _arguments(n_resamples=5, seed=0, row_ids=np.arange(np.size(y)))
    arguments.update(extra)
    result: MetricResult = metric(y, uplift, t, **arguments)
    return result


@pytest.mark.parametrize("metric", METRICS)
@pytest.mark.parametrize(
    ("y", "uplift", "t", "match"),
    [
        ([], [], [], "empty|both arms"),
        ([0, 1, 1], [0.1, 0.2], [0, 1, 1], "same length"),
        ([0, 2, 1, 1], [0.1, 0.2, 0.3, 0.4], [0, 1, 0, 1], "only 0 and 1"),
        ([0, 1, 1, 0.5], [0.1, 0.2, 0.3, 0.4], [0, 1, 0, 1], "only 0 and 1"),
        ([0, 1, 1, 0], [0.1, 0.2, 0.3, 0.4], [0, 1, 2, 1], "only 0 and 1"),
        ([0, 1, 1, 0], [0.1, 0.2, 0.3, 0.4], [0, 1, np.nan, 1], "only 0 and 1"),
        ([0, 1, 1, 0], [0.1, 0.2, 0.3, 0.4], [1, 1, 1, 1], "both arms"),
        ([0, 1, 1, 0], [0.1, 0.2, 0.3, 0.4], [0, 0, 0, 0], "both arms"),
        ([0, 1, 1, 0], [0.1, np.nan, 0.3, 0.4], [0, 1, 0, 1], "NaN or infinite"),
        ([0, 1, 1, 0], [0.1, np.inf, 0.3, 0.4], [0, 1, 0, 1], "NaN or infinite"),
        ([[0, 1]], [[0.1, 0.2]], [[0, 1]], "one-dimensional"),
        (["a", "b"], [0.1, 0.2], [0, 1], "only 0 and 1"),
    ],
)
def test_invalid_inputs_are_rejected(
    metric: Any, y: Any, uplift: Any, t: Any, match: str
) -> None:
    with pytest.raises(ContractError, match=match):
        _call(metric, y, uplift, t)


@pytest.mark.parametrize("metric", [qini_coefficient, auuc])
def test_no_positive_outcome_is_rejected_not_zeroed(metric: Any) -> None:
    with pytest.raises(ContractError, match="no positive outcome"):
        _call(metric, [0, 0, 0, 0], [0.1, 0.2, 0.3, 0.4], [0, 1, 0, 1])


@pytest.mark.parametrize("k", [0, 0.0, -0.1, 1, 1.0, 1.5, True, "0.3", None])
def test_invalid_k_is_rejected(k: Any) -> None:
    """k >= 1 is refused, not translated: float 1.0 is rejected by scikit-uplift 0.5.1."""
    with pytest.raises(ContractError, match="k must be"):
        _run(uplift_at_k, k=k)


def test_unsupported_strategy_is_rejected() -> None:
    with pytest.raises(ContractError, match="strategy"):
        _run(uplift_at_k, strategy="top")


@pytest.mark.parametrize("metric", METRICS)
@pytest.mark.parametrize(
    "override",
    [
        {"n_resamples": 0},
        {"n_resamples": True},
        {"n_resamples": 10.0},
        {"confidence_level": 0.0},
        {"confidence_level": 1.0},
        {"confidence_level": 95},
        {"seed": 1.5},
        {"seed": True},
    ],
)
def test_invalid_bootstrap_arguments_are_rejected(
    metric: Any, override: dict[str, Any]
) -> None:
    with pytest.raises(ContractError):
        _run(metric, **override)


def test_a_slice_without_one_arm_is_undefined_not_zero() -> None:
    """k so small that the top slice holds no control row: uplift@k is undefined."""
    with pytest.raises(ContractError, match="undefined"):
        _run(uplift_at_k, k=0.001)


def test_an_undefined_resample_raises_and_names_the_resample(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = metrics_module.sk_metrics.qini_auc_score
    calls = {"n": 0}

    def sometimes_nan(*args: Any, **kwargs: Any) -> float:
        calls["n"] += 1
        return float("nan") if calls["n"] == 4 else float(real(*args, **kwargs))

    monkeypatch.setattr(metrics_module.sk_metrics, "qini_auc_score", sometimes_nan)
    with pytest.raises(ContractError, match=r"resample 2.*undefined"):
        _run(qini_coefficient)
<<<<<<< HEAD
=======


# --------------------------------------------------------------------------- #
# Tie-aware uplift@k (ADR 0007)
# --------------------------------------------------------------------------- #

# Ten rows, k = 0.3 (three places). One row above the cut, four tied at the cut, so
# each tied row weighs (3 - 1) / 4 = 1/2. Treated: (1 + 1/2) / (1 + 1/2 + 1/2) = 3/4;
# control: (1/2) / (1/2 + 1/2) = 1/2; uplift@30% = 1/4.
# by_group with k = 0.5 (two places per arm of five): treated has row 0 above and
# rows 1-2 tied, each weighing 1/2, so (1 + 1/2) / 2 = 3/4; control's top two are
# rows 3-4, the whole tie block, so (1 + 0) / 2 = 1/2; uplift = 1/4.
TIE_UPLIFT = np.array([0.9, 0.5, 0.5, 0.5, 0.5, 0.1, 0.1, 0.1, 0.1, 0.1])
TIE_T = np.array([1, 1, 1, 0, 0, 1, 0, 1, 0, 0])
TIE_Y = np.array([1, 1, 0, 1, 0, 0, 0, 0, 0, 0])


@pytest.mark.parametrize(("k", "strategy"), [(0.3, "overall"), (0.5, "by_group")])
def test_hand_computed_uplift_at_k_with_a_tie_at_the_cut(
    k: float, strategy: str
) -> None:
    rng = np.random.default_rng(3)
    for _ in range(20):
        order = rng.permutation(len(TIE_Y))
        value = point_uplift_at_k(
            TIE_Y[order], TIE_UPLIFT[order], TIE_T[order], k=k, strategy=strategy
        )
        assert value == pytest.approx(1 / 4)


@pytest.mark.parametrize("strategy", ["overall", "by_group"])
@pytest.mark.parametrize("k", [0.1, 0.2, 0.3, 0.5])
def test_uplift_at_k_equals_scikit_uplift_exactly_without_ties(
    k: float, strategy: str
) -> None:
    y, uplift, t = _data()
    assert len(np.unique(uplift)) == len(uplift)
    ours = point_uplift_at_k(y, uplift, t, k=k, strategy=strategy)
    assert ours == float(sk_metrics.uplift_at_k(y, uplift, t, strategy=strategy, k=k))


def test_uplift_at_k_equals_scikit_uplift_when_ties_do_not_cross_the_cut() -> None:
    y, uplift, t = _data()
    rounded = np.round(uplift, 1)
    assert len(np.unique(rounded)) < 100  # 600 rows, so ties everywhere
    n_size = int((rounded >= 0.8).sum())  # the cut sits between two tie blocks
    k = (n_size + 0.5) / len(y)
    assert int(len(y) * k) == n_size
    ours = point_uplift_at_k(y, rounded, t, k=k, strategy="overall")
    direct = float(sk_metrics.uplift_at_k(y, rounded, t, strategy="overall", k=k))
    assert ours == direct


@pytest.mark.parametrize("strategy", ["overall", "by_group"])
def test_uplift_at_k_does_not_depend_on_row_order(strategy: str) -> None:
    y, uplift, t = _data(n=2000, seed=5)
    tied = np.round(uplift, 0)  # a few large tie blocks, so every cut falls in one
    rng = np.random.default_rng(11)
    values, scikit = [], []
    for _ in range(10):
        order = rng.permutation(len(y))
        values.append(
            point_uplift_at_k(y[order], tied[order], t[order], k=0.3, strategy=strategy)
        )
        scikit.append(
            sk_metrics.uplift_at_k(
                y[order], tied[order], t[order], strategy=strategy, k=0.3
            )
        )
    assert max(values) == pytest.approx(min(values), rel=1e-12, abs=1e-15)
    assert max(scikit) - min(scikit) > 1e-3  # scikit-uplift's value does depend on it


def test_top_weights_fill_exactly_n_places() -> None:
    score = np.array([3.0, 2.0, 2.0, 2.0, 1.0, 1.0])
    weights = metrics_module.top_weights(score, 3)
    assert weights.tolist() == pytest.approx([1.0, 2 / 3, 2 / 3, 2 / 3, 0.0, 0.0])
    assert weights.sum() == pytest.approx(3.0)
    assert metrics_module.top_weights(score, 4).tolist() == [
        1.0,
        1.0,
        1.0,
        1.0,
        0.0,
        0.0,
    ]
    assert metrics_module.top_weights(score, 0).sum() == 0.0


def test_uplift_at_k_records_fractional_ties() -> None:
    assert _run(uplift_at_k, k=0.2).settings["ties"] == "fractional"


@pytest.mark.parametrize("strategy", ["group", "Overall", ""])
def test_point_uplift_at_k_refuses_an_unknown_strategy(strategy: str) -> None:
    """Regression (#130 review): a direct call must not fall back to by_group."""
    y = np.array([1, 0, 0, 1])
    t = np.array([0, 1, 0, 1])
    score = np.array([0.1, 0.2, 0.3, 0.4])
    with pytest.raises(ContractError, match="strategy must be one of"):
        point_uplift_at_k(y, score, t, k=0.5, strategy=strategy)


def test_tie_aware_value_is_not_the_mean_over_random_tie_orders() -> None:
    """Mohammed's case (#130 review): a mixed-arm tie at the cut gives 1/3 against 1/2.

    Rows 2 (control, y=0) and 3 (treated, y=1) are above the cut; rows 0 (control,
    y=1) and 1 (treated, y=0) tie at it, and k = 0.75 leaves one place for them.
    Either tie order gives 1/2: picking row 0 gives 1 - 1/2, picking row 1 gives
    1/2 - 0. The tie-aware value weighs each tied row 1/2, so the treated rate is
    (1 + 0) / 1.5 = 2/3 and the control rate (0 + 0.5) / 1.5 = 1/3: their
    difference is 1/3, a ratio of expected counts, not the mean of the two orders.
    """
    y = np.array([1, 0, 0, 1])
    t = np.array([0, 1, 0, 1])
    score = np.array([0.0, 0.0, 1.0, 1.0])
    by_order = [
        sk_metrics.uplift_at_k(y[o], score[o], t[o], strategy="overall", k=0.75)
        for o in (np.array([0, 1, 2, 3]), np.array([1, 0, 2, 3]))
    ]
    assert by_order == [pytest.approx(0.5), pytest.approx(0.5)]
    tie_aware = point_uplift_at_k(y, score, t, k=0.75, strategy="overall")
    assert tie_aware == pytest.approx(1 / 3)
>>>>>>> b093d9e04ac0b7d6d302585f2b11e69a543f2fd6
