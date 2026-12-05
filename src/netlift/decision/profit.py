"""The profit example: incremental profit of three policies under stated assumptions (ADR 0010).

The margin per conversion is ``m = median order value x gross margin``; the cost per
contact is ``c = impressions per contacted customer x CPM / 1000``. Both are fixed in
``config/t70.yaml`` before the freeze and are assumptions, not measurements. K3's
break-even value ``q`` stays the assumption-free figure.

Three policies are compared on the same within-arm resamples, so their differences are
paired:

- the champion with the decision layer in profit-maximising mode: customers whose decile
  is recommended ``contact`` (ADR 0009, verdicts from the validation table) and whose
  score is above ``c / m``;
- the top ``k`` by the response model's score;
- the top ``k`` by the champion's score.

Incremental profit is ``m x incremental conversions - c x contacts``. A fixed subset's
incremental conversions are its treated rate minus its control rate, times its size; a
top-``k`` policy's are its tie-aware uplift@k times ``int(k N)``, read from an
``uplift_at_k`` result so the resamples are those of the table and of K1.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt

from netlift.decision.deciles import DecileTable
from netlift.decision.policy import select_contacts
from netlift.decision.verdict import decide
from netlift.evaluation.contracts import MetricResult
from netlift.evaluation.metrics import evaluate_on_resamples
from netlift.utils.errors import ContractError

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]


@dataclass(frozen=True)
class ProfitExample:
    """The example's inputs, as fixed in ``config/t70.yaml``."""

    median_order_value: float
    gross_margin: float
    cpm: float
    impressions_per_contact: int
    sensitivity_impressions: tuple[int, ...]
    k: float

    def __post_init__(self) -> None:
        """Refuse inputs that make the example meaningless."""
        if not self.median_order_value > 0 or not self.cpm > 0:
            raise ContractError("The order value and the CPM must be positive.")
        if not 0.0 < self.gross_margin < 1.0:
            raise ContractError(
                f"gross_margin must be in (0, 1), got {self.gross_margin}."
            )
        if not 0.0 < self.k < 1.0:
            raise ContractError(f"k must be in (0, 1), got {self.k}.")
        if any(
            n < 1 for n in (self.impressions_per_contact, *self.sensitivity_impressions)
        ):
            raise ContractError("Impressions per contact must be at least 1.")

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> ProfitExample:
        """Build the example from the ``profit_example`` block of ``config/t70.yaml``."""
        return cls(
            median_order_value=float(data["median_order_value"]),
            gross_margin=float(data["gross_margin"]),
            cpm=float(data["cpm"]),
            impressions_per_contact=int(data["impressions_per_contact"]),
            sensitivity_impressions=tuple(
                int(n) for n in data["sensitivity_impressions"]
            ),
            k=float(data["k"]),
        )

    @property
    def margin(self) -> float:
        """Margin per incremental conversion, ``m``."""
        return self.median_order_value * self.gross_margin

    def cost(self, impressions: int) -> float:
        """Cost per contacted customer, ``c``, at a number of impressions."""
        return impressions * self.cpm / 1000.0

    def impressions(self) -> tuple[int, ...]:
        """The base number of impressions first, then the sensitivity values."""
        return (self.impressions_per_contact, *self.sensitivity_impressions)


def recommendations(
    table: DecileTable, score: npt.ArrayLike, min_control_events: int
) -> npt.NDArray[np.str_]:
    """Each customer's recommendation from their decile's validation verdict (ADR 0009)."""
    by_decile = {
        row.decile: decide(
            row.ci_low, row.ci_high, row.control_events, min_control_events
        ).recommendation
        for row in table.rows
    }
    return np.array([by_decile[int(d)] for d in table.decile_of(score)])


def subset_conversions(
    y: npt.ArrayLike, t: npt.ArrayLike, mask: npt.ArrayLike
) -> tuple[float, int]:
    """Incremental conversions of a fixed subset: (treated rate - control rate) x size."""
    outcome, arm, chosen = np.asarray(y), np.asarray(t), np.asarray(mask, dtype=bool)
    size = int(chosen.sum())
    if size == 0:
        return 0.0, 0
    treated, control = chosen & (arm == 1), chosen & (arm == 0)
    if not treated.any() or not control.any():
        raise ContractError("A contacted subset needs rows in both arms.")
    return float((outcome[treated].mean() - outcome[control].mean()) * size), size


def _interval(values: FloatArray, level: float) -> list[float]:
    """Percentile interval of resampled values."""
    tail = (1.0 - level) / 2.0 * 100.0
    low, high = np.percentile(values, [tail, 100.0 - tail])
    return [float(low), float(high)]


def profit_comparison(
    y: npt.ArrayLike,
    t: npt.ArrayLike,
    champion_score: npt.ArrayLike,
    table: DecileTable,
    min_control_events: int,
    example: ProfitExample,
    champion_top_k: MetricResult,
    response_top_k: MetricResult,
) -> dict[str, Any]:
    """The three policies' incremental profit at each cost, with paired differences."""
    outcome, arm = np.asarray(y), np.asarray(t)
    score = np.asarray(champion_score, dtype=np.float64)
    for result in (champion_top_k, response_top_k):
        if result.settings.get("k") != example.k:
            raise ContractError(f"The top-k results must be at k = {example.k}.")
    if champion_top_k.resample_fingerprint != response_top_k.resample_fingerprint:
        raise ContractError("The two top-k results were drawn on different resamples.")
    level = champion_top_k.confidence_level
    contacts_k = int(example.k * len(outcome))
    margin = example.margin
    action = recommendations(table, score, min_control_events)
    selected = {
        n: select_contacts(
            score,
            action,
            "profit_maximising",
            contact_cost=example.cost(n),
            conversion_margin=margin,
        )
        for n in example.impressions()
    }
    per_resample: dict[int, list[tuple[float, int]]] = {n: [] for n in selected}

    def evaluate(_number: int, indices: npt.NDArray[np.int64]) -> float:
        for n, mask in selected.items():
            per_resample[n].append(
                subset_conversions(outcome[indices], arm[indices], mask[indices])
            )
        return 0.0

    _, fingerprint = evaluate_on_resamples(
        arm, champion_top_k.n_resamples, champion_top_k.seed, evaluate
    )
    if fingerprint != champion_top_k.resample_fingerprint:
        raise ContractError(
            "The profit-maximising policy was evaluated on other resamples than the "
            "top-k results; the differences would not be paired."
        )
    top_k = {
        "response_top_k": response_top_k,
        "champion_top_k": champion_top_k,
    }
    scenarios: dict[str, Any] = {}
    for n, mask in selected.items():
        cost = example.cost(n)
        point_conv, point_size = subset_conversions(outcome, arm, mask)
        conv = np.array([c for c, _ in per_resample[n]], dtype=np.float64)
        size = np.array([s for _, s in per_resample[n]], dtype=np.float64)
        profits: dict[str, FloatArray] = {
            "champion_profit_max": margin * conv - cost * size
        }
        policies: dict[str, Any] = {
            "champion_profit_max": {
                "contacts": point_size,
                "incremental_conversions": [point_conv, *_interval(conv, level)],
                "incremental_profit": [
                    margin * point_conv - cost * point_size,
                    *_interval(profits["champion_profit_max"], level),
                ],
            }
        }
        for name, result in top_k.items():
            counts = np.asarray(result.resamples, dtype=np.float64) * contacts_k
            profits[name] = margin * counts - cost * contacts_k
            value = result.value * contacts_k
            policies[name] = {
                "contacts": contacts_k,
                "incremental_conversions": [value, *_interval(counts, level)],
                "incremental_profit": [
                    margin * value - cost * contacts_k,
                    *_interval(profits[name], level),
                ],
            }
        differences = {
            f"{a}_minus_{b}": [
                policies[a]["incremental_profit"][0]
                - policies[b]["incremental_profit"][0],
                *_interval(profits[a] - profits[b], level),
            ]
            for a, b in (
                ("champion_profit_max", "response_top_k"),
                ("champion_profit_max", "champion_top_k"),
                ("champion_top_k", "response_top_k"),
            )
        }
        scenarios[f"{n}_impressions"] = {
            "cost_per_contact": cost,
            "cost_over_margin": cost / margin,
            "policies": policies,
            "paired_differences": differences,
        }
    return {
        "margin_per_conversion": margin,
        "k": example.k,
        "recommendation_by_decile": {
            str(row.decile): decide(
                row.ci_low, row.ci_high, row.control_events, min_control_events
            ).recommendation
            for row in table.rows
        },
        "resample_fingerprint": fingerprint,
        "evaluation_fingerprint": champion_top_k.evaluation_fingerprint,
        "scenarios": scenarios,
    }
