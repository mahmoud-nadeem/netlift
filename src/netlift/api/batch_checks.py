"""Batch input checks and the planner's per-row fields (T77, Mohammed's item 1).

Checks on every uploaded batch, before any row is scored:

- a feature column the model needs is missing: the batch is refused (422), naming
  the missing columns; nothing is imputed;
- a column the model does not use: it is dropped, and the response says so in
  ``warnings``;
- a feature value that is empty, not a number or not finite: the batch is refused
  (422), listing every bad cell by row number (1 is the first data row) and column.

When the service does not declare its feature columns (the T45 mock), only the value
check applies.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from fastapi import HTTPException

from netlift.api.schema import ScoringResponse
from netlift.decision.deciles import DecileTable

RESERVED = {"customer_id", "features", "contact_cost", "conversion_margin"}
MAX_LISTED_CELLS = 50


def nest_features(row: dict[str, Any]) -> dict[str, Any]:
    """Move flat feature columns of a JSON row under ``features``."""
    data = dict(row)
    nested = data.get("features")
    features = dict(nested) if isinstance(nested, dict) else {}
    for name in [key for key in data if key not in RESERVED]:
        features[name] = data.pop(name)
    data["features"] = features
    return data


def _rows_text(numbers: Sequence[int]) -> str:
    """Row numbers for a message, shortened after the first fifty."""
    shown = ", ".join(str(n) for n in numbers[:MAX_LISTED_CELLS])
    more = len(numbers) - MAX_LISTED_CELLS
    return f"{shown} and {more} more" if more > 0 else shown


def _is_number(value: Any) -> bool:
    """A finite int or float, not a bool."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    return math.isfinite(value)


def check_features(
    rows: list[dict[str, Any]], feature_columns: Sequence[str] | None
) -> tuple[list[dict[str, Any]], list[str]]:
    """Refuse missing columns and bad values; drop unused columns with a warning."""
    warnings: list[str] = []
    if feature_columns is not None:
        required = list(feature_columns)
        missing: dict[str, list[int]] = {}
        for number, row in enumerate(rows, start=1):
            for column in required:
                if column not in row["features"]:
                    missing.setdefault(column, []).append(number)
        if missing:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": (
                        f"Missing feature columns: {sorted(missing)}. The model needs "
                        "every one of them, and nothing is imputed. No rows were scored."
                    ),
                    "details": [
                        {
                            "location": [column],
                            "message": (
                                "Missing in every row."
                                if len(numbers) == len(rows)
                                else f"Missing in rows {_rows_text(numbers)}."
                            ),
                            "type": "missing_column",
                        }
                        for column, numbers in sorted(missing.items())
                    ],
                },
            )
        extra = sorted({c for row in rows for c in row["features"]} - set(required))
        if extra:
            warnings.append(f"Ignored columns the model does not use: {extra}.")
            for row in rows:
                row["features"] = {
                    c: v for c, v in row["features"].items() if c in set(required)
                }
    bad: list[dict[str, Any]] = []
    for number, row in enumerate(rows, start=1):
        for column, value in row["features"].items():
            if not _is_number(value):
                bad.append({"row": number, "column": column, "value": repr(value)})
    if bad:
        numbers = sorted({cell["row"] for cell in bad})
        raise HTTPException(
            status_code=422,
            detail={
                "message": (
                    f"{len(bad)} feature value(s) in rows {_rows_text(numbers)} are "
                    "empty, not numbers or not finite. No rows were scored."
                ),
                "details": [
                    {
                        "location": [f"row {cell['row']}", cell["column"]],
                        "message": f"Got {cell['value']}; expected a finite number.",
                        "type": "invalid_value",
                    }
                    for cell in bad[:MAX_LISTED_CELLS]
                ],
            },
        )
    return rows, warnings


def reason(
    result: ScoringResponse, table: DecileTable | None, min_control_events: int | None
) -> str:
    """Why the customer got their recommendation, in plain words."""
    low, high = result.uplift_ci_95
    interval = f"[{low:.6f}, {high:.6f}]"
    if result.verdict == "insufficient_control_data":
        if table is not None and min_control_events is not None:
            events = table.row(result.decile).control_events
            return (
                f"Too few control conversions in decile {result.decile}: {events}, "
                f"fewer than the minimum of {min_control_events}."
            )
        return "Too few control conversions in this decile."
    if result.verdict == "insufficient_evidence":
        return f"The decile's uplift interval {interval} contains zero."
    if result.recommendation == "suppress":
        return (
            f"The decile's uplift interval {interval} lies below zero: contact "
            "lowers conversion (sleeping dog)."
        )
    return f"The decile's uplift interval {interval} lies above zero."
