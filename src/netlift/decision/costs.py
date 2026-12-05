"""Campaign cost accounting for the planner (T77, Mohammed's item 2).

Every contacted customer is valued with the validation numbers of their score decile
(``DecileTable``, ADR 0009):

- expected incremental conversions: the decile's ITT uplift, treated rate minus
  control rate;
- expected redemptions: the decile's treated conversion rate, because a contacted
  customer who converts redeems the offer;
- expected cost: ``contact_cost + offer_cost * treated rate``;
- expected incremental profit: ``margin * uplift - expected cost``.

Totals over the selected customers come with a percentile interval. Each resample
redraws every decile's treated and control conversion counts from Binomial
distributions with the decile's observed rates and arm sizes, which is the same
within-arm bootstrap that produced the decile table's intervals. With the table's seed
and resample count, the draws are exactly those behind the table's intervals.

``contact_cost``, ``offer_cost`` and ``margin`` are the user's assumptions, never
estimated here. Three policy modes:

- ``fixed_budget``: customers recommended ``contact``, in descending score order,
  until the next customer's expected cost would take the expected total cost over
  the budget;
- ``profit_maximising``: customers recommended ``contact`` whose expected
  incremental profit is positive, best first;
- ``suppression_only``: everyone except customers recommended ``suppress``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal, get_args

import numpy as np
import numpy.typing as npt

from netlift.decision.deciles import DecileTable
from netlift.utils.errors import ContractError

PolicyMode = Literal["fixed_budget", "profit_maximising", "suppression_only"]
POLICY_MODES: tuple[str, ...] = get_args(PolicyMode)


@dataclass(frozen=True)
class Economics:
    """The user's campaign assumptions."""

    contact_cost: float
    offer_cost: float
    margin: float
    budget: float | None = None

    def __post_init__(self) -> None:
        """Refuse negative or non-finite assumptions."""
        for name in ("contact_cost", "offer_cost", "margin"):
            value = getattr(self, name)
            if not np.isfinite(value) or value < 0:
                raise ContractError(
                    f"{name} must be a finite number >= 0, got {value}."
                )
        if self.budget is not None and (
            not np.isfinite(self.budget) or self.budget < 0
        ):
            raise ContractError(
                f"budget must be a finite number >= 0, got {self.budget}."
            )


@dataclass(frozen=True)
class Estimate:
    """A point value with its percentile interval."""

    value: float
    ci_low: float
    ci_high: float


@dataclass(frozen=True)
class CampaignPlan:
    """Which customers to contact and what the campaign is expected to return."""

    mode: str
    selected: tuple[bool, ...]
    contacts: int
    contact_cost_total: float
    expected_redemptions: Estimate
    offer_cost_total: Estimate
    total_cost: Estimate
    incremental_conversions: Estimate
    incremental_revenue: Estimate
    profit: Estimate
    confidence_level: float
    n_resamples: int

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready form, without the per-customer selection."""
        data = asdict(self)
        data.pop("selected")
        return data


def customer_values(
    deciles: Sequence[int], table: DecileTable, economics: Economics
) -> dict[str, npt.NDArray[np.float64]]:
    """Expected uplift, redemption rate, cost and profit of contacting each customer."""
    index = np.asarray(deciles, dtype=np.int64) - 1
    if index.size and (index.min() < 0 or index.max() > 9):
        raise ContractError("Deciles must be between 1 and 10.")
    uplift = np.array([row.uplift for row in table.rows])[index]
    treated_rate = np.array([row.treated_events / row.treated for row in table.rows])[
        index
    ]
    cost = economics.contact_cost + economics.offer_cost * treated_rate
    return {
        "uplift": uplift,
        "treated_rate": treated_rate,
        "expected_cost": cost,
        "expected_profit": economics.margin * uplift - cost,
    }


def select(
    mode: str,
    scores: Sequence[float],
    recommendations: Sequence[str],
    values: dict[str, npt.NDArray[np.float64]],
    economics: Economics,
) -> npt.NDArray[np.bool_]:
    """The customers each policy mode contacts."""
    if mode not in POLICY_MODES:
        raise ContractError(f"policy mode must be one of {POLICY_MODES}, got {mode!r}.")
    score = np.asarray(scores, dtype=np.float64)
    recommendation = np.asarray(recommendations)
    if not len(score) == len(recommendation) == len(values["uplift"]):
        raise ContractError("scores, recommendations and deciles must align.")
    chosen = np.zeros(len(score), dtype=bool)
    if mode == "suppression_only":
        return recommendation != "suppress"
    eligible = np.flatnonzero(recommendation == "contact")
    if mode == "profit_maximising":
        profit = values["expected_profit"]
        keep = eligible[profit[eligible] > 0]
        chosen[keep] = True
        return chosen
    if economics.budget is None:
        raise ContractError("fixed_budget needs a budget.")
    order = eligible[np.argsort(-score[eligible], kind="stable")]
    spent = 0.0
    for customer in order:
        cost = float(values["expected_cost"][customer])
        if spent + cost > economics.budget + 1e-9:
            break
        spent += cost
        chosen[customer] = True
    return chosen


def plan_campaign(
    mode: str,
    scores: Sequence[float],
    deciles: Sequence[int],
    recommendations: Sequence[str],
    table: DecileTable,
    economics: Economics,
) -> CampaignPlan:
    """Select customers and total the campaign's costs, revenue and profit."""
    values = customer_values(deciles, table, economics)
    chosen = select(mode, scores, recommendations, values, economics)
    per_decile = np.bincount(
        np.asarray(deciles, dtype=np.int64)[chosen] - 1, minlength=10
    ).astype(np.float64)
    rng = np.random.default_rng(table.seed)
    r = table.n_resamples
    treated_draws = np.empty((10, r))
    uplift_draws = np.empty((10, r))
    for number, row in enumerate(table.rows):
        rate_t = row.treated_events / row.treated
        rate_c = row.control_events / row.control
        treated = rng.binomial(row.treated, rate_t, r) / row.treated
        control = rng.binomial(row.control, rate_c, r) / row.control
        treated_draws[number] = treated
        uplift_draws[number] = treated - control
    tail = (1.0 - table.confidence_level) / 2.0 * 100.0

    def estimate(point: float, draws: npt.NDArray[np.float64]) -> Estimate:
        low, high = np.percentile(draws, [tail, 100.0 - tail])
        return Estimate(value=float(point), ci_low=float(low), ci_high=float(high))

    contacts = int(chosen.sum())
    contact_cost = contacts * economics.contact_cost
    redemptions = float(values["treated_rate"][chosen].sum())
    redemption_draws = per_decile @ treated_draws
    conversions = float(values["uplift"][chosen].sum())
    conversion_draws = per_decile @ uplift_draws
    offer = economics.offer_cost
    margin = economics.margin
    return CampaignPlan(
        mode=mode,
        selected=tuple(bool(x) for x in chosen),
        contacts=contacts,
        contact_cost_total=float(contact_cost),
        expected_redemptions=estimate(redemptions, redemption_draws),
        offer_cost_total=estimate(offer * redemptions, offer * redemption_draws),
        total_cost=estimate(
            contact_cost + offer * redemptions, contact_cost + offer * redemption_draws
        ),
        incremental_conversions=estimate(conversions, conversion_draws),
        incremental_revenue=estimate(margin * conversions, margin * conversion_draws),
        profit=estimate(
            margin * conversions - contact_cost - offer * redemptions,
            margin * conversion_draws - contact_cost - offer * redemption_draws,
        ),
        confidence_level=table.confidence_level,
        n_resamples=r,
    )
