"""Tests for the golden path's pipeline, plan and scoring (netlift.product)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from netlift.data.schema import (
    HILLSTROM_CHANNEL,
    HILLSTROM_HISTORY_SEGMENTS,
    HILLSTROM_ZIP,
)
from netlift.product import builtin, pipeline
from netlift.product.builtin import Campaign, hillstrom_campaign, simulated_campaign
from netlift.product.explain import ACTION_LABELS
from netlift.product.pipeline import (
    CampaignResult,
    ProductSettings,
    lgbm_params,
    run_campaign,
    split_three_ways,
)
from netlift.product.plan import PlanRequest, make_plan, score_customers
from netlift.product.schema import MAX_ROWS, validate_campaign
from netlift.utils.errors import ContractError

FAST = ProductSettings(n_resamples=20)


@pytest.fixture(scope="module")
def simulated() -> CampaignResult:
    """A small simulated campaign, trained once for the module."""
    return run_campaign(simulated_campaign(n_rows=40_000, seed=3), FAST)


def test_the_split_is_60_20_20_and_stratified() -> None:
    rng = np.random.default_rng(0)
    t = (rng.random(10_000) < 0.5).astype(np.int64)
    y = (rng.random(10_000) < 0.1).astype(np.int64)
    parts = split_three_ways(t, y, seed=42)
    assert set(parts) == {"train", "calibration", "holdout"}
    sizes = {name: len(rows) for name, rows in parts.items()}
    assert sizes == {"train": 6_000, "calibration": 2_000, "holdout": 2_000}
    every = np.concatenate(list(parts.values()))
    assert np.array_equal(np.sort(every), np.arange(10_000))
    cell = t * 2 + y
    overall = np.bincount(cell, minlength=4) / len(cell)
    for rows in parts.values():
        share = np.bincount(cell[rows], minlength=4) / len(rows)
        assert np.abs(share - overall).max() < 0.002


def test_no_part_is_called_test(simulated: CampaignResult) -> None:
    assert simulated.calibration_table.split_name == "calibration"
    assert simulated.holdout_table.split_name == "holdout"
    assert simulated.holdout.name == "holdout"


def test_the_report_has_every_section(simulated: CampaignResult) -> None:
    report = simulated.report
    assert {
        "summary",
        "data",
        "split",
        "bootstrap",
        "targeting_model",
        "models",
        "uplift_curve",
        "deciles",
        "decisions",
        "decision_labels",
        "truth",
        "timings_seconds",
    } <= set(report)
    assert report["bootstrap"]["n_resamples"] == 20
    assert set(report["models"]) == {"uplift_model", "response_model"}
    for metrics in report["models"].values():
        for result in metrics.values():
            assert result["ci_low"] <= result["value"] <= result["ci_high"]
    assert len(report["deciles"]) == 10
    assert sum(report["decisions"].values()) == pytest.approx(1.0)
    labels = {d["action_label"] for d in report["deciles"]}
    assert labels <= set(ACTION_LABELS.values())
    assert report["split"]["rows"]["holdout"] == 8_000


def test_the_summary_uses_the_report_numbers(simulated: CampaignResult) -> None:
    report = simulated.report
    summary = report["summary"]
    at_k = report["models"]["uplift_model"]["uplift_at_k"]
    assert "8,000 held-out customers" in summary
    assert f"{100 * at_k['value']:+.1f}" in summary
    assert "Save: no proven benefit" in summary
    assert "no_action" not in summary


def test_the_truth_block_is_there_for_the_simulated_campaign_only(
    simulated: CampaignResult,
) -> None:
    truth = simulated.report["truth"]
    assert truth is not None
    segments = {s["segment"] for s in truth["segments"]}
    assert segments == {
        "sleeping_dog",
        "lost_cause",
        "sure_thing",
        "persuadable",
        "steady",
    }
    assert set(truth["rank_correlation_with_true_uplift"]) == set(pipeline.MODEL_NAMES)
    upload = Campaign("upload", "campaign", "the outcome", simulated.campaign.frame)
    assert run_campaign(upload, FAST).report["truth"] is None


def test_small_campaigns_scale_the_leaf_size_down() -> None:
    assert lgbm_params(100_000)["min_child_samples"] == 1_000
    assert lgbm_params(4_000)["min_child_samples"] == 200
    assert lgbm_params(100)["min_child_samples"] == 20


def test_a_small_upload_still_trains() -> None:
    small = simulated_campaign(n_rows=3_000, seed=5)
    upload = Campaign("upload", "campaign", "the outcome", small.frame)
    report = run_campaign(upload, FAST).report
    assert sum(report["decisions"].values()) == pytest.approx(1.0)


def test_the_plan_selects_on_calibration_and_totals_on_holdout(
    simulated: CampaignResult,
) -> None:
    plan = make_plan(simulated, PlanRequest(cost_per_contact=0.5, margin=40.0))
    assert plan["customers"] == 8_000
    assert plan["break_even_uplift"] == pytest.approx(0.5 / 40.0)
    totals = plan["plan"]
    assert totals["mode"] == "profit_maximising"
    assert totals["contacts"] == round(plan["contacted_share"] * 8_000)
    profit = totals["profit"]
    assert profit["ci_low"] <= profit["ci_high"]
    # Only deciles the calibration table recommends for contact can be selected.
    scores = simulated.holdout_targeting_scores
    deciles = simulated.calibration_table.decile_of(scores)
    contact = [d.recommendation == "contact" for d in simulated.decision_of(deciles)]
    assert totals["contacts"] <= sum(contact)


def test_a_fixed_budget_plan_needs_a_budget(simulated: CampaignResult) -> None:
    with pytest.raises(ContractError, match="budget"):
        make_plan(
            simulated,
            PlanRequest(cost_per_contact=0.5, margin=40.0, mode="fixed_budget"),
        )
    plan = make_plan(
        simulated,
        PlanRequest(
            cost_per_contact=0.5, margin=40.0, budget=100.0, mode="fixed_budget"
        ),
    )
    assert plan["plan"]["contact_cost_total"] <= 100.0


def test_scoring_gives_a_reason_and_a_display_label(simulated: CampaignResult) -> None:
    customers = simulated.campaign.frame.drop(columns=["treatment", "outcome"])
    scored = score_customers(simulated, customers.head(200))
    assert list(scored.columns) == [
        "customer_id",
        "uplift",
        "uplift_source",
        "decile",
        "recommendation",
        "action_label",
        "verdict",
        "reason",
    ]
    for row in scored.itertuples():
        assert row.action_label == ACTION_LABELS[row.recommendation]
        assert row.reason.startswith(f"Decile {row.decile}:")
        assert row.reason.endswith(f"{row.action_label}.")


def write_fake_hillstrom(path: Path, rows: int = 3_000) -> None:
    """A Hillstrom-shaped CSV with random values (tests never read the real file)."""
    rng = np.random.default_rng(1)
    segment = rng.choice(["Mens E-Mail", "Womens E-Mail", "No E-Mail"], rows)
    visit = (rng.random(rows) < np.where(segment == "No E-Mail", 0.1, 0.18)).astype(int)
    pd.DataFrame(
        {
            "recency": rng.integers(1, 13, rows),
            "history_segment": rng.choice(HILLSTROM_HISTORY_SEGMENTS, rows),
            "history": rng.uniform(30, 3000, rows).round(2),
            "mens": rng.integers(0, 2, rows),
            "womens": rng.integers(0, 2, rows),
            "zip_code": rng.choice(HILLSTROM_ZIP, rows),
            "newbie": rng.integers(0, 2, rows),
            "channel": rng.choice(HILLSTROM_CHANNEL, rows),
            "segment": segment,
            "visit": visit,
            "conversion": visit * (rng.random(rows) < 0.1),
            "spend": 0.0,
        }
    ).to_csv(path, index=False)


def test_hillstrom_keeps_mens_against_no_email_and_drops_outcomes(
    tmp_path: Path,
) -> None:
    path = tmp_path / "hillstrom.csv"
    write_fake_hillstrom(path)
    raw = pd.read_csv(path)
    campaign = hillstrom_campaign(path)
    kept = raw["segment"].isin(["Mens E-Mail", "No E-Mail"])
    assert len(campaign.frame) == int(kept.sum())
    assert campaign.frame["treatment"].sum() == (raw["segment"] == "Mens E-Mail").sum()
    assert campaign.frame["outcome"].tolist() == raw.loc[kept, "visit"].tolist()
    assert not {"segment", "visit", "conversion", "spend"} & set(campaign.frame.columns)
    assert campaign.truth is None
    assert run_campaign(campaign, FAST).report["truth"] is None


def test_a_missing_hillstrom_file_is_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(ContractError, match="download.py"):
        hillstrom_campaign(tmp_path / "absent.csv")


def test_built_in_campaigns_are_not_limited_by_the_upload_row_cap() -> None:
    campaign = simulated_campaign(n_rows=5_000, seed=2)
    with pytest.raises(ContractError, match="at most 1000"):
        validate_campaign(campaign.frame, max_rows=1_000)
    assert builtin.SIMULATED_ROWS > MAX_ROWS  # the demo campaign is above the cap
    assert run_campaign(campaign, FAST).report["data"]["rows"] == 5_000


def test_an_unknown_built_in_campaign_is_refused() -> None:
    with pytest.raises(ContractError, match="Unknown built-in"):
        builtin.builtin_campaign("criteo")


def test_the_uplift_curves_share_a_grid_and_an_end_point(
    simulated: CampaignResult,
) -> None:
    curve = simulated.report["uplift_curve"]
    grid = curve["share_contacted"]
    assert len(grid) == pipeline.CURVE_POINTS + 1
    assert grid[0] == 0.0 and grid[-1] == 1.0
    for name in (*pipeline.MODEL_NAMES, "random"):
        assert len(curve[name]) == len(grid)
        assert curve[name][0] == 0.0
    ends = {curve[name][-1] for name in (*pipeline.MODEL_NAMES, "random")}
    assert max(ends) - min(ends) < 1e-3  # contacting everyone is the same for all
    holdout = simulated.holdout
    ate = holdout.y[holdout.t == 1].mean() - holdout.y[holdout.t == 0].mean()
    assert curve["random"][-1] == pytest.approx(ate * pipeline.CURVE_SCALE, abs=1e-3)


def test_the_next_list_is_new_customers_without_treatment_or_outcome(
    simulated: CampaignResult,
) -> None:
    frame = builtin.next_customer_list("simulated", n_rows=500)
    assert len(frame) == 500
    assert frame["customer_id"].str.startswith(builtin.NEXT_LIST_ID_PREFIX).all()
    assert {"treatment", "outcome", "conversion"}.isdisjoint(frame.columns)
    scored = score_customers(simulated, frame)
    assert len(scored) == 500
    pd.testing.assert_frame_equal(frame, builtin.next_customer_list("simulated", 500))
    with pytest.raises(ContractError, match="Only the simulated campaign"):
        builtin.next_customer_list("upload")
