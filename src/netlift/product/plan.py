"""Scoring a new customer list and planning a campaign budget.

The plan selects customers with the calibration decile table (what the model knew
before the holdout) and totals the selection on the holdout decile table, so the
expected profit and its interval come from customers the selection never saw.
``netlift.decision.costs`` does both steps: ``select`` with the calibration values,
then ``plan_campaign`` in its ``suppression_only`` mode with every unselected customer
marked ``suppress``, which contacts exactly the selection.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd

from netlift.decision.costs import Economics, customer_values, plan_campaign, select
from netlift.product.explain import action_label, customer_reason
from netlift.product.pipeline import CampaignResult
from netlift.product.schema import ID_COLUMN, UploadError

PlanMode = Literal["profit_maximising", "fixed_budget"]


def score_customers(result: CampaignResult, frame: pd.DataFrame) -> pd.DataFrame:
    """Uplift, decile, recommendation and a one-line reason for each customer."""
    if ID_COLUMN not in frame.columns:
        raise UploadError([f"missing required column '{ID_COLUMN}'"])
    if frame.empty:
        raise UploadError(["the list has no customers"])
    X = result.encoder.transform(frame)
    uplift = result.uplift_model.predict_uplift(X)
    deciles = result.calibration_table.decile_of(uplift)
    decisions = result.decision_of(deciles)
    rows = result.calibration_table.rows
    label = result.campaign.outcome_label
    return pd.DataFrame(
        {
            ID_COLUMN: frame[ID_COLUMN].astype(str).to_numpy(),
            "uplift": uplift,
            "decile": deciles,
            "recommendation": [d.recommendation for d in decisions],
            "action_label": [action_label(d.recommendation) for d in decisions],
            "verdict": [d.verdict for d in decisions],
            "reason": [
                customer_reason(d, rows[int(n) - 1], label)
                for d, n in zip(decisions, deciles, strict=True)
            ],
        }
    )


@dataclass(frozen=True)
class PlanRequest:
    """The user's economics: what a contact costs and what a conversion is worth."""

    cost_per_contact: float
    margin: float
    offer_cost: float = 0.0
    budget: float | None = None
    mode: PlanMode = "profit_maximising"


def make_plan(result: CampaignResult, request: PlanRequest) -> dict[str, Any]:
    """Select on calibration, total on holdout, and state the break-even uplift."""
    economics = Economics(
        contact_cost=request.cost_per_contact,
        offer_cost=request.offer_cost,
        margin=request.margin,
        budget=request.budget,
    )
    score_array = result.holdout_scores["uplift_model"]
    decile_array = result.calibration_table.decile_of(score_array)
    recommendations = [d.recommendation for d in result.decision_of(decile_array)]
    scores: list[float] = score_array.tolist()
    deciles: list[int] = decile_array.tolist()
    chosen = select(
        request.mode,
        scores,
        recommendations,
        customer_values(deciles, result.calibration_table, economics),
        economics,
    )
    plan = plan_campaign(
        "suppression_only",
        scores,
        deciles,
        np.where(chosen, "contact", "suppress").tolist(),
        result.holdout_table,
        economics,
    ).to_dict()
    plan["mode"] = request.mode
    customers = len(scores)
    contacts = int(plan["contacts"])
    conversions = plan["incremental_conversions"]["value"]
    return {
        "customers": customers,
        "population": "holdout customers (never used to train or to set the verdicts)",
        "economics": {
            "cost_per_contact": request.cost_per_contact,
            "margin": request.margin,
            "offer_cost": request.offer_cost,
            "budget": request.budget,
        },
        "plan": plan,
        "break_even_uplift": (
            request.cost_per_contact / request.margin if request.margin > 0 else None
        ),
        "max_cost_per_contact": (
            request.margin * conversions / contacts if contacts else None
        ),
        "contacted_share": contacts / customers if customers else 0.0,
    }
