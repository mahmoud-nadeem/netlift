"""Uplift@k rates turned into incremental conversions, as #135/#140 compute K1.

Shared by ``scripts/t70_open_and_confirm.py`` and ``scripts/validation_comparisons.py``.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import numpy as np

from netlift.evaluation.contracts import MetricResult, paired_difference


def as_conversions(rate: MetricResult, contacts: int) -> MetricResult:
    """An uplift@k rate result turned into incremental conversions, resample by resample.

    Each resample's rate is multiplied by the contacts first, and the interval is read
    from those counts, as #135/#140 compute K1. Scaling the interval afterwards gives
    the same numbers only up to floating-point rounding.
    """
    counts = np.asarray(rate.resamples, dtype=np.float64) * contacts
    tail = (1.0 - rate.confidence_level) / 2.0 * 100.0
    low, high = np.percentile(counts, [tail, 100.0 - tail])
    return replace(
        rate,
        value=rate.value * contacts,
        ci_low=float(low),
        ci_high=float(high),
        resamples=tuple(float(c) for c in counts),
    )


def k1_conversions(
    uplift: MetricResult, response: MetricResult, contacts: int
) -> dict[str, dict[str, Any]]:
    """K1 in incremental conversions: each policy, and uplift minus response, as #140.

    The difference is taken between the two policies' conversion counts on the same
    resamples (``paired_difference``), not between their rates.
    """
    uplift_n, response_n = (
        as_conversions(uplift, contacts),
        as_conversions(response, contacts),
    )
    difference = paired_difference(uplift_n, response_n)
    return {
        name: {"value": r.value, "ci": [r.ci_low, r.ci_high]}
        for name, r in (
            ("uplift", uplift_n),
            ("response", response_n),
            ("difference", difference),
        )
    }
