"""Plain-language explanations from templates, filled with the report's own numbers.

No language model: every sentence is a fixed template, so the words can never claim
more than the numbers next to them.
"""

from __future__ import annotations

from typing import Any

from netlift.decision.deciles import DecileRow
from netlift.decision.verdict import Decision

# Display labels only: the decision layer's names (contact, suppress, no_action) stay as
# they are in every JSON field; these are the words people read.
ACTION_LABELS = {
    "contact": "Contact",
    "suppress": "Do not contact",
    "no_action": "Save: no proven benefit",
}


def action_label(recommendation: str) -> str:
    """The display label of a decision-layer recommendation."""
    return ACTION_LABELS[recommendation]


def points(value: float) -> str:
    """A probability difference in percentage points, e.g. ``+1.2``."""
    return f"{100 * value:+.1f}"


def summary_sentence(report: dict[str, Any]) -> str:
    """The report's opening sentences, true whichever model NetLift kept.

    Both models' effects are stated with their intervals, and the kept model is named
    with the reason it was kept; the sentence never says which one won on holdout.
    """
    k = report["top_k"]
    uplift = report["models"]["uplift_model"]["uplift_at_k"]
    response = report["models"]["response_model"]["uplift_at_k"]
    shares = report["decisions"]
    holdout = report["split"]["rows"]["holdout"]
    kept = {
        "uplift_model": "the uplift model",
        "response_model": "purchase likelihood",
    }[report["targeting_model"]["kept"]]

    def effect(at_k: dict[str, float]) -> str:
        """An effect in points with its interval."""
        return (
            f"{points(at_k['value'])} points (95% interval {points(at_k['ci_low'])} "
            f"to {points(at_k['ci_high'])})"
        )

    return (
        f"On {holdout:,} held-out customers, contacting the top {k:.0%} ranked by the "
        f"uplift model changed {report['outcome_label']} by {effect(uplift)}, and the "
        f"top {k:.0%} by purchase likelihood by {effect(response)}. NetLift targets "
        f"with {kept}, which had the higher Qini on the calibration customers. "
        f"NetLift's advice: {ACTION_LABELS['contact']} {shares['contact']:.0%}, "
        f"{ACTION_LABELS['suppress']} {shares['suppress']:.0%}, "
        f"{ACTION_LABELS['no_action']} {shares['no_action']:.0%}."
    )


def customer_reason(decision: Decision, row: DecileRow, outcome_label: str) -> str:
    """One line for a scored customer, from their decile's verdict."""
    interval = f"(95% interval {points(row.ci_low)} to {points(row.ci_high)})"
    effect = f"{points(row.uplift)} points of {outcome_label}"
    if decision.verdict == "insufficient_control_data":
        return (
            f"Decile {row.decile}: too few control-group outcomes in similar customers "
            f"to judge the effect of a contact. {ACTION_LABELS['no_action']}."
        )
    if decision.recommendation == "contact":
        return (
            f"Decile {row.decile}: contacting similar customers added {effect} "
            f"{interval}. {ACTION_LABELS['contact']}."
        )
    if decision.recommendation == "suppress":
        return (
            f"Decile {row.decile}: contacting similar customers lowered "
            f"{outcome_label} by {100 * abs(row.uplift):.1f} points {interval}. "
            f"{ACTION_LABELS['suppress']}."
        )
    return (
        f"Decile {row.decile}: the effect on similar customers was {effect} "
        f"{interval}, which could be zero. {ACTION_LABELS['no_action']}."
    )
