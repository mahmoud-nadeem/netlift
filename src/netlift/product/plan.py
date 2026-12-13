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
import numpy.typing as npt
import pandas as pd

from netlift.decision.costs import Economics, customer_values, plan_campaign, select
from netlift.evaluation.contracts import within_arm_bootstrap_indices
from netlift.product.explain import action_label, customer_reason
from netlift.product.pipeline import CampaignResult
from netlift.product.schema import ID_COLUMN, UploadError

PlanMode = Literal["profit_maximising", "fixed_budget"]
BoolArray = npt.NDArray[np.bool_]
FloatArray = npt.NDArray[np.float64]

POLICIES = ("contact_everyone", "response_top_k", "netlift_plan")
COMPARISON_METHOD = (
    "Each policy is measured on the held-out customers it would contact: contacts x "
    "(contacted rate - control rate among them) x margin, minus the contacts' cost. "
    "All three use the same within-arm resamples, so their differences are paired. "
    "NetLift's plan above values its customers by decile, so its total there can "
    "differ slightly from this row."
)


def score_customers(result: CampaignResult, frame: pd.DataFrame) -> pd.DataFrame:
    """Effect of contact, decile, recommendation and a one-line reason per customer.

    Customers are ranked by the kept targeting model. With the uplift model kept, the
    effect is its estimate for the customer; with purchase likelihood kept, which
    estimates no effect, it is the effect measured in the customer's calibration decile.
    """
    if ID_COLUMN not in frame.columns:
        raise UploadError([f"missing required column '{ID_COLUMN}'"])
    if frame.empty:
        raise UploadError(["the list has no customers"])
    X = result.encoder.transform(frame)
    scores = result.targeting_scores(X)
    deciles = result.calibration_table.decile_of(scores)
    decisions = result.decision_of(deciles)
    rows = result.calibration_table.rows
    label = result.campaign.outcome_label
    if result.targeting_model == "uplift_model":
        uplift = scores
        source = "uplift model"
    else:
        uplift = np.array([rows[int(d) - 1].uplift for d in deciles], dtype=np.float64)
        source = "decile"
    return pd.DataFrame(
        {
            ID_COLUMN: frame[ID_COLUMN].astype(str).to_numpy(),
            "uplift": uplift,
            "uplift_source": source,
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
    score_array = result.holdout_targeting_scores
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
        "comparison": compare_policies(
            result, economics, np.asarray(chosen, dtype=bool)
        ),
    }


def policy_masks(result: CampaignResult, chosen: BoolArray) -> dict[str, BoolArray]:
    """Which holdout customers each of the three policies contacts."""
    n = int(result.holdout.y.size)
    top = np.zeros(n, dtype=bool)
    n_top = int(result.settings.top_k * n)
    order = np.argsort(-result.holdout_scores["response_model"], kind="stable")
    top[order[:n_top]] = True
    return {
        "contact_everyone": np.ones(n, dtype=bool),
        "response_top_k": top,
        "netlift_plan": chosen,
    }


def policy_profit(
    y: npt.NDArray[np.int64],
    t: npt.NDArray[np.int64],
    mask: BoolArray,
    contacts: int,
    economics: Economics,
) -> tuple[float, float]:
    """Incremental conversions and profit of contacting ``contacts`` customers like ``mask``.

    The effect is the contacted rate minus the control rate among the customers the
    policy picks; undefined (NaN) when either arm has none of them.
    """
    treated = mask & (t == 1)
    control = mask & (t == 0)
    n_treated, n_control = int(treated.sum()), int(control.sum())
    if contacts == 0:
        return 0.0, 0.0
    if n_treated == 0 or n_control == 0:
        return float("nan"), float("nan")
    rate_treated = float(y[treated].sum()) / n_treated
    rate_control = float(y[control].sum()) / n_control
    conversions = contacts * (rate_treated - rate_control)
    profit = (
        economics.margin * conversions
        - economics.contact_cost * contacts
        - economics.offer_cost * contacts * rate_treated
    )
    return conversions, profit


def estimate(
    point: float, draws: FloatArray, level: float, factor: float = 1.0
) -> dict[str, float | None]:
    """A point value and its percentile interval, optionally scaled."""
    finite = draws[np.isfinite(draws)]
    if not np.isfinite(point) or finite.size == 0:
        return {"value": None, "ci_low": None, "ci_high": None}
    tail = (1.0 - level) / 2.0 * 100.0
    low, high = np.percentile(finite, [tail, 100.0 - tail])
    return {
        "value": float(point) * factor,
        "ci_low": float(low) * factor,
        "ci_high": float(high) * factor,
    }


def compare_policies(
    result: CampaignResult, economics: Economics, chosen: BoolArray
) -> dict[str, Any]:
    """Three policies' expected profit on holdout, with paired intervals.

    Contact everyone, the top k by purchase likelihood, and NetLift's plan, each with
    totals scaled to the whole campaign; for a simulated campaign, the truth's view of
    the money each wastes.
    """
    holdout = result.holdout
    y, t = holdout.y, holdout.t
    settings = result.settings
    masks = policy_masks(result, chosen)
    contacts = {name: int(mask.sum()) for name, mask in masks.items()}
    point_values = {
        name: policy_profit(y, t, mask, contacts[name], economics)
        for name, mask in masks.items()
    }
    draws = {name: np.empty((settings.n_resamples, 2)) for name in POLICIES}
    for number, idx in enumerate(
        within_arm_bootstrap_indices(t, settings.n_resamples, settings.bootstrap_seed)
    ):
        y_r, t_r = y[idx], t[idx]
        for name, mask in masks.items():
            draws[name][number] = policy_profit(
                y_r, t_r, mask[idx], contacts[name], economics
            )
    customers = len(result.campaign.frame)
    factor = customers / y.size
    level = settings.confidence_level
    k = settings.top_k
    labels = {
        "contact_everyone": "Contact everyone",
        "response_top_k": f"Top {k:.0%} by purchase likelihood",
        "netlift_plan": "NetLift's plan",
    }
    policies = []
    for name in POLICIES:
        conversions, profit = point_values[name]
        policies.append(
            {
                "policy": name,
                "label": labels[name],
                "contacts": contacts[name],
                "incremental_conversions": estimate(
                    conversions, draws[name][:, 0], level
                ),
                "profit": estimate(profit, draws[name][:, 1], level),
                "scaled": {
                    "contacts": round(contacts[name] * factor),
                    "incremental_conversions": estimate(
                        conversions, draws[name][:, 0], level, factor
                    ),
                    "profit": estimate(profit, draws[name][:, 1], level, factor),
                },
            }
        )
    differences = {}
    for other in ("contact_everyone", "response_top_k"):
        point = point_values["netlift_plan"][1] - point_values[other][1]
        paired = draws["netlift_plan"][:, 1] - draws[other][:, 1]
        differences[f"netlift_plan_minus_{other}"] = {
            "profit": estimate(point, paired, level),
            "scaled_profit": estimate(point, paired, level, factor),
        }
    return {
        "population": f"{y.size:,} holdout customers",
        "method": COMPARISON_METHOD,
        "scale": {
            "customers": customers,
            "factor": factor,
            "note": (
                f"Scaled from the {y.size:,} held-out customers to all {customers:,} "
                f"customers (x {factor:g})."
            ),
        },
        "policies": policies,
        "differences": differences,
        "truth": truth_costs(result, economics, masks, factor),
    }


def truth_costs(
    result: CampaignResult,
    economics: Economics,
    masks: dict[str, BoolArray],
    factor: float,
) -> dict[str, Any] | None:
    """Spend that could not pay and margin lost to sleeping dogs; simulated campaigns only.

    For contacting everyone and for NetLift's plan. A contact could not pay when the customer's true extra margin (margin x true
    uplift) was below the cost per contact. Sleeping dogs are customers whose true
    uplift is negative; the margin lost is margin x their true uplift, summed.
    """
    truth = result.campaign.truth
    if truth is None:
        return None
    ids = result.campaign.frame[ID_COLUMN].to_numpy()[result.holdout.positions]
    true_uplift = (
        truth.set_index(ID_COLUMN).loc[ids, "true_uplift"].to_numpy(dtype=np.float64)
    )
    cannot_pay = economics.margin * true_uplift < economics.contact_cost
    harmed = true_uplift < 0
    out: dict[str, Any] = {
        "definition": (
            "From the truth known for the sample campaign: a contact could not pay when the customer's true "
            "extra margin was below the cost per contact; sleeping dogs are customers "
            "the contact makes less likely to buy."
        )
    }
    for name in ("contact_everyone", "netlift_plan"):
        mask = masks[name]
        wasted = economics.contact_cost * float((mask & cannot_pay).sum())
        lost = (
            economics.margin * float(-true_uplift[mask & harmed].sum()) + 0.0
        )  # no -0.0
        out[name] = {
            "contacts_that_could_not_pay": int((mask & cannot_pay).sum()),
            "spend_on_contacts_that_could_not_pay": wasted,
            "sleeping_dogs_contacted": int((mask & harmed).sum()),
            "margin_lost_to_sleeping_dogs": lost,
            "scaled": {
                "contacts_that_could_not_pay": round(
                    int((mask & cannot_pay).sum()) * factor
                ),
                "spend_on_contacts_that_could_not_pay": wasted * factor,
                "sleeping_dogs_contacted": round(int((mask & harmed).sum()) * factor),
                "margin_lost_to_sleeping_dogs": lost * factor,
            },
        }
    return out
