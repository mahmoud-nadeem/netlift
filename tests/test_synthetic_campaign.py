"""Tests for the synthetic campaign generator (src/netlift/data/synthetic_campaign.py)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from netlift.data import synthetic_campaign as sc
from netlift.utils.errors import ContractError

N_LARGE = 200_000  # enough rows for the statistical checks
Z = 4.0  # tolerance in standard errors: a chance failure has probability below 1e-4


@pytest.fixture(scope="module")
def campaign() -> pd.DataFrame:
    """One large campaign joined to its truth, shared by the statistical tests."""
    training, truth = sc.make_campaign(N_LARGE, seed=11)
    return training.merge(truth, on="customer_id", validate="one_to_one")


def difference_and_se(y: pd.Series, treated: pd.Series) -> tuple[float, float]:
    """Treated minus control mean of ``y``, with its standard error."""
    a, b = y[treated == 1], y[treated == 0]
    difference = float(a.mean() - b.mean())
    se = float(np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b)))
    return difference, se


def test_same_seed_writes_byte_identical_csv(tmp_path: Path) -> None:
    first = sc.generate_to_file(tmp_path / "a" / "campaign.csv", 5_000, seed=3)
    second = sc.generate_to_file(tmp_path / "b" / "campaign.csv", 5_000, seed=3)
    for one, two in zip(first, second, strict=True):
        assert one.read_bytes() == two.read_bytes()


def test_same_seed_writes_the_same_parquet_content(tmp_path: Path) -> None:
    first = sc.generate_to_file(tmp_path / "a" / "campaign.parquet", 5_000, seed=3)
    second = sc.generate_to_file(tmp_path / "b" / "campaign.parquet", 5_000, seed=3)
    for one, two in zip(first, second, strict=True):
        pd.testing.assert_frame_equal(pd.read_parquet(one), pd.read_parquet(two))
    training, _ = sc.make_campaign(5_000, seed=3)
    pd.testing.assert_frame_equal(
        pd.read_parquet(first[0]), training, check_dtype=False
    )


def test_another_seed_gives_another_campaign() -> None:
    one, _ = sc.make_campaign(2_000, seed=1)
    two, _ = sc.make_campaign(2_000, seed=2)
    assert not one.equals(two)


def test_the_treated_share_is_exact() -> None:
    training, _ = sc.make_campaign(1_001, seed=5, treated_share=0.3)
    assert int(training["treatment"].sum()) == round(0.3 * 1_001)


def test_the_truth_never_reaches_the_training_file(tmp_path: Path) -> None:
    path, truth_file = sc.generate_to_file(tmp_path / "campaign.csv", 2_000, seed=4)
    assert truth_file != path
    assert truth_file.name == "campaign-truth.csv"
    training = pd.read_csv(path)
    truth = pd.read_csv(truth_file)
    assert tuple(training.columns) == sc.TRAINING_COLUMNS
    assert tuple(truth.columns) == sc.TRUTH_COLUMNS
    assert training["customer_id"].tolist() == truth["customer_id"].tolist()


def test_write_refuses_a_training_frame_holding_the_truth(tmp_path: Path) -> None:
    training, truth = sc.make_campaign(100, seed=4)
    leaky = training.assign(true_uplift=truth["true_uplift"])
    with pytest.raises(ContractError, match="must not hold"):
        sc.write_campaign(leaky, truth, tmp_path / "campaign.csv")


def test_the_measured_ate_matches_the_mean_true_uplift(campaign: pd.DataFrame) -> None:
    ate, se = difference_and_se(campaign["conversion"], campaign["treatment"])
    assert abs(ate - campaign["true_uplift"].mean()) < Z * se


def test_each_segment_measures_its_true_uplift(campaign: pd.DataFrame) -> None:
    for name, rows in campaign.groupby("segment"):
        estimate, se = difference_and_se(rows["conversion"], rows["treatment"])
        assert abs(estimate - sc.SEGMENT_UPLIFT[str(name)]) < Z * se, name


def test_persuadables_gain_and_sleeping_dogs_lose(campaign: pd.DataFrame) -> None:
    by_segment = campaign.groupby("segment")["true_uplift"]
    assert set(by_segment.groups) == set(sc.SEGMENT_UPLIFT)
    assert by_segment.max()["sleeping_dog"] < 0
    assert by_segment.min()["persuadable"] > 0
    persuadables = campaign[campaign["segment"] == "persuadable"]
    estimate, se = difference_and_se(
        persuadables["conversion"], persuadables["treatment"]
    )
    assert estimate - Z * se > 0


def test_the_segment_shares_suit_the_demo(campaign: pd.DataFrame) -> None:
    """About 10% sleeping dogs, 20% persuadables, 15% sure things, 15% lost causes."""
    targets = {
        "sleeping_dog": 0.10,
        "persuadable": 0.20,
        "sure_thing": 0.15,
        "lost_cause": 0.15,
        "steady": 0.40,
    }
    shares = campaign["segment"].value_counts(normalize=True)
    for name, target in targets.items():
        assert abs(shares[name] - target) < 0.02, name


def test_randomisation_balances_the_covariates(campaign: pd.DataFrame) -> None:
    columns = {
        name: campaign[name].astype(float)
        for name in sc.CUSTOMER_COLUMNS
        if name not in {"customer_id", "channel", "preferred_category"}
    }
    for channel in sc.CHANNELS:
        columns[f"channel={channel}"] = (campaign["channel"] == channel).astype(float)
    for category in sc.CATEGORIES:
        columns[f"category={category}"] = (
            campaign["preferred_category"] == category
        ).astype(float)
    for name, values in columns.items():
        difference, se = difference_and_se(values, campaign["treatment"])
        assert abs(difference) < Z * se, name


def test_the_noise_column_affects_nothing() -> None:
    customers = sc.generate_customers(5_000, np.random.default_rng(0))
    shuffled = customers.assign(
        preferred_category=customers["preferred_category"].sample(frac=1.0).to_numpy()
    )
    np.testing.assert_array_equal(sc.true_uplift(customers), sc.true_uplift(shuffled))
    np.testing.assert_array_equal(
        sc.baseline_probability(customers), sc.baseline_probability(shuffled)
    )


def test_site_visits_drive_purchase_but_not_uplift() -> None:
    customers = sc.generate_customers(5_000, np.random.default_rng(0))
    busier = customers.assign(site_visits_30d=customers["site_visits_30d"] + 3)
    np.testing.assert_array_equal(sc.true_uplift(customers), sc.true_uplift(busier))
    assert np.all(sc.baseline_probability(busier) > sc.baseline_probability(customers))


def test_the_size_cap_refuses_before_generating(tmp_path: Path) -> None:
    path = tmp_path / "campaign.csv"
    with pytest.raises(ContractError, match="cap"):
        sc.generate_to_file(path, 50_000_000)
    assert not path.exists()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"n_rows": 5}, "at least"),
        ({"n_rows": 100, "treated_share": 0.0}, "treated_share"),
        ({"n_rows": 100, "treated_share": 1.0}, "treated_share"),
        ({"n_rows": 10, "treated_share": 0.01}, "empty arm"),
    ],
)
def test_invalid_settings_are_refused(kwargs: dict[str, Any], message: str) -> None:
    with pytest.raises(ContractError, match=message):
        sc.make_campaign(**kwargs)


def test_only_csv_and_parquet_are_written(tmp_path: Path) -> None:
    with pytest.raises(ContractError, match="CSV or Parquet"):
        sc.generate_to_file(tmp_path / "campaign.xlsx", 100)


def test_the_command_line_writes_both_files(tmp_path: Path) -> None:
    out = tmp_path / "campaign.parquet"
    assert sc.main(["--rows", "500", "--seed", "9", "--out", str(out)]) == 0
    assert out.exists()
    assert sc.truth_path(out).exists()
