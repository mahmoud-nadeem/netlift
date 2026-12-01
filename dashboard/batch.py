"""Prepare customer uploads and verify scoring results before rendering them."""

import csv
import io
import json
import math
import zipfile
import zlib
from collections import Counter
from typing import Annotated, Any

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError

from dashboard.api_client import post
from netlift.api.schema import FIELDS, ScoringResponse, Verdict
from netlift.data.contracts import validate_features

ECONOMICS_FIELDS = ("contact_cost", "conversion_margin")
NonNegativeCount = Annotated[int, Field(ge=0)]
PositiveAmount = Annotated[FiniteFloat, Field(gt=0)]


class CampaignEconomics(BaseModel):
    """Economics reported for the batch."""

    model_config = ConfigDict(strict=True)

    contact_cost: PositiveAmount
    conversion_margin: PositiveAmount
    profit_formula: str


class BatchSummary(BaseModel):
    """The documented summary accompanying scores.csv."""

    model_config = ConfigDict(strict=True)

    row_count: Annotated[int, Field(gt=0)]
    model_version: Annotated[str, Field(min_length=1)]
    verdict_counts: dict[Verdict, NonNegativeCount]
    campaign_economics: CampaignEconomics
    total_expected_incremental_profit: FiniteFloat
    is_mock: bool
    message: str


def make_batch_csv(
    upload: bytes, cost: float, margin: float
) -> tuple[bytes, list[str]]:
    """Validate the whole upload and apply one set of economics to every row."""
    try:
        content = upload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(
            "Save your customer CSV as UTF-8 and upload it again."
        ) from exc

    reader = csv.reader(io.StringIO(content, newline=""), strict=True)
    headers = [field.strip() for field in next(reader, [])]
    if not all(headers) or len(headers) != len({field.casefold() for field in headers}):
        raise ValueError("Use unique, non-empty CSV column names.")

    reserved = ("customer_id", *ECONOMICS_FIELDS)
    features = [name for name in headers if name not in reserved]
    if "customer_id" not in headers or not features:
        raise ValueError("Include customer_id and at least one numeric feature column.")
    if any(name.casefold() == "outcome" for name in features):
        raise ValueError("Remove the outcome column from the scoring CSV.")
    validate_features(pd.DataFrame(columns=features, dtype=float))

    ids: dict[str, None] = {}
    feature_indexes = {name: headers.index(name) for name in features}
    id_index = headers.index("customer_id")
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["customer_id", *features, *ECONOMICS_FIELDS])
    for row in reader:
        if not row:
            continue
        line = reader.line_num
        if len(row) != len(headers):
            raise ValueError(f"CSV line {line} has the wrong number of fields.")
        raw_id = row[id_index]
        customer_id = raw_id.strip()
        if not customer_id or any(
            ord(char) < 32 or ord(char) == 127 for char in raw_id
        ):
            raise ValueError(f"CSV line {line} has an invalid customer ID.")
        if customer_id in ids:
            raise ValueError(f"CSV line {line} has a duplicate customer ID.")
        ids[customer_id] = None

        numbers = []
        for name, index in feature_indexes.items():
            try:
                number = float(row[index])
            except ValueError as exc:
                raise ValueError(f"CSV line {line}: {name} must be numeric.") from exc
            if not math.isfinite(number):
                raise ValueError(f"CSV line {line}: {name} must be finite.")
            numbers.append(number)
        writer.writerow([customer_id, *numbers, cost, margin])

    if not ids:
        raise ValueError("Add at least one customer row.")
    return output.getvalue().encode("utf-8"), list(ids)


def score_batch(
    payload: bytes, expected_ids: list[str]
) -> tuple[pd.DataFrame, BatchSummary]:
    """Submit a validated batch and verify the returned archive and customer rows."""
    response = post(
        "/score/batch", payload, content_type="text/csv", accept="application/zip"
    )
    try:
        with zipfile.ZipFile(io.BytesIO(response)) as archive:
            names = archive.namelist()
            if any(names.count(name) != 1 for name in ("scores.csv", "summary.json")):
                raise ValueError(
                    "The batch archive needs one copy of each result file."
                )
            scores_csv = archive.read("scores.csv").decode("utf-8-sig")
            summary = BatchSummary.model_validate_json(archive.read("summary.json"))
    except ValidationError as exc:
        raise RuntimeError("The scoring API returned an invalid summary.json.") from exc
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError, zlib.error) as exc:
        raise RuntimeError(
            "The scoring API returned an unreadable or incomplete batch ZIP."
        ) from exc

    try:
        rows = _read_scores(scores_csv)
    except (csv.Error, ValueError, OverflowError) as exc:
        raise RuntimeError("The scoring API returned an invalid scores.csv.") from exc
    if (
        len(rows) != summary.row_count
        or [row.customer_id for row in rows] != expected_ids
        or any(row.model_version != summary.model_version for row in rows)
        or Counter(row.verdict for row in rows) != Counter(summary.verdict_counts)
    ):
        raise RuntimeError(
            "The scoring API results do not match the submitted customers or summary."
        )
    return pd.DataFrame.from_records([row.to_dict() for row in rows]), summary


def _read_scores(content: str) -> list[ScoringResponse]:
    reader = csv.reader(io.StringIO(content, newline=""), strict=True)
    headers = next(reader, [])
    if len(headers) != len(FIELDS) or set(headers) != set(FIELDS):
        raise ValueError("The score columns do not match the scoring contract.")
    rows = []
    for values in reader:
        fields = dict(zip(headers, values, strict=True))
        row: dict[str, Any] = dict(fields)
        row["uplift_score"] = float(fields["uplift_score"])
        row["expected_incremental_profit"] = float(
            fields["expected_incremental_profit"]
        )
        row["decile"] = int(fields["decile"])
        row["uplift_ci_95"] = json.loads(fields["uplift_ci_95"])
        row["top_drivers"] = json.loads(fields["top_drivers"])
        rows.append(ScoringResponse.from_dict(row))
    return rows
