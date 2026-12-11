"""The campaign upload: three fixed columns, any customer features, and their encoding.

An upload is a CSV with ``customer_id``, ``treatment`` (0/1) and ``outcome`` (0/1).
Every other column is a customer feature: numeric columns are used as they are, text
columns are one-hot encoded, keeping their most frequent values up to a cap and pooling
the rest. Validation collects every problem before refusing, so one round trip shows the
user all of them.
"""

from __future__ import annotations

import csv
import io
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from netlift.data.contracts import FORBIDDEN_COLUMNS
from netlift.utils.errors import ContractError

logger = logging.getLogger(__name__)

ID_COLUMN = "customer_id"
TREATMENT_COLUMN = "treatment"
OUTCOME_COLUMN = "outcome"
REQUIRED_COLUMNS = (ID_COLUMN, TREATMENT_COLUMN, OUTCOME_COLUMN)
MIN_ROWS = 1_000  # fewer rows cannot fill three splits and ten deciles
MAX_ROWS = 500_000  # largest uploaded campaign; built-in campaigns are not limited
MAX_FEATURES = 100  # largest number of customer feature columns in an upload
MAX_CATEGORIES = 20  # values kept per text column; the rest are pooled
OTHER = "other"  # the pooled value of a text column
MISSING_TEXT = "missing"  # the value of an empty text cell
LIGHTGBM_UNSAFE = re.compile(r'[\[\]{}":,]')  # characters LightGBM refuses in names


class UploadError(ContractError):
    """A campaign file that cannot be used, with every problem found."""

    def __init__(self, problems: Sequence[str]) -> None:
        """Keep the list of problems and a readable message."""
        self.problems = list(problems)
        super().__init__(
            "The campaign file cannot be used: " + "; ".join(self.problems)
        )


def read_csv(payload: bytes) -> pd.DataFrame:
    """Parse an uploaded CSV, refusing duplicate or empty column names."""
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise UploadError(["the file is not UTF-8 text"]) from error
    header = next(csv.reader(io.StringIO(text)), None)
    if not header:
        raise UploadError(["the file is empty"])
    problems = []
    names = [name.strip() for name in header]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        problems.append(f"duplicate column names {duplicates}")
    if any(not name for name in names):
        problems.append("a column has no name")
    if problems:
        raise UploadError(problems)
    try:
        frame = pd.read_csv(io.StringIO(text), dtype={ID_COLUMN: str})
    except (pd.errors.ParserError, ValueError) as error:
        raise UploadError([f"the CSV cannot be parsed ({error})"]) from error
    frame.columns = names
    return frame


def _binary_problems(frame: pd.DataFrame, column: str) -> list[str]:
    """Problems with a column that must hold only 0 and 1."""
    values = frame[column]
    if values.isna().any():
        return [f"'{column}' has {int(values.isna().sum())} empty cells"]
    if not values.isin([0, 1]).all():
        bad = sorted({str(v) for v in values[~values.isin([0, 1])].unique()[:5]})
        return [f"'{column}' must be 0 or 1; found {bad}"]
    return []


def feature_columns(frame: pd.DataFrame) -> list[str]:
    """Every column that is not one of the three fixed columns."""
    return [str(c) for c in frame.columns if c not in REQUIRED_COLUMNS]


def validate_campaign(frame: pd.DataFrame, max_rows: int | None = MAX_ROWS) -> None:
    """Refuse a campaign frame with every problem listed, or return quietly.

    ``max_rows`` is the upload limit; built-in campaigns pass ``None``.
    """
    problems: list[str] = []
    missing = [c for c in REQUIRED_COLUMNS if c not in frame.columns]
    if missing:
        problems.append(f"missing required columns {missing}")
    rows = len(frame)
    if rows < MIN_ROWS:
        problems.append(f"{rows} rows; at least {MIN_ROWS} are needed")
    if max_rows is not None and rows > max_rows:
        problems.append(f"{rows} rows; at most {max_rows} are accepted")
    if ID_COLUMN in frame.columns:
        ids = frame[ID_COLUMN]
        if ids.isna().any():
            problems.append(f"'{ID_COLUMN}' has {int(ids.isna().sum())} empty cells")
        if ids.duplicated().any():
            problems.append(
                f"'{ID_COLUMN}' has {int(ids.duplicated().sum())} repeated values"
            )
    binary_ok = True
    for column in (TREATMENT_COLUMN, OUTCOME_COLUMN):
        if column in frame.columns:
            found = _binary_problems(frame, column)
            problems.extend(found)
            binary_ok = binary_ok and not found
        else:
            binary_ok = False
    if binary_ok:
        for arm, label in ((1, "treated"), (0, "control")):
            outcomes = frame.loc[frame[TREATMENT_COLUMN] == arm, OUTCOME_COLUMN]
            if outcomes.empty:
                problems.append(f"no {label} customers (treatment = {arm})")
            elif outcomes.nunique() < 2:
                problems.append(
                    f"the {label} customers all have outcome {int(outcomes.iloc[0])}; "
                    "both 0 and 1 are needed in each arm"
                )
    features = feature_columns(frame)
    if not features:
        problems.append("no customer feature columns besides the three fixed ones")
    if len(features) > MAX_FEATURES:
        problems.append(
            f"{len(features)} feature columns; at most {MAX_FEATURES} are accepted"
        )
    forbidden = sorted(c for c in features if c.strip().lower() in FORBIDDEN_COLUMNS)
    if forbidden:
        problems.append(
            f"columns {forbidden} look like outcomes or the treatment; a feature must "
            "be known before the campaign, so remove them"
        )
    for column in features:
        values = frame[column]
        if pd.api.types.is_numeric_dtype(values) and not pd.api.types.is_bool_dtype(
            values
        ):
            numeric = values.astype("float64")
            if numeric.isna().any():
                problems.append(
                    f"numeric column '{column}' has {int(numeric.isna().sum())} "
                    "empty cells"
                )
            elif not np.isfinite(numeric.to_numpy()).all():
                problems.append(f"numeric column '{column}' has infinite values")
    if problems:
        raise UploadError(problems)


def _safe_name(name: str, taken: set[str]) -> str:
    """A column name LightGBM accepts and that is not taken yet."""
    safe = LIGHTGBM_UNSAFE.sub("_", name)
    candidate, number = safe, 2
    while candidate in taken:
        candidate, number = f"{safe}_{number}", number + 1
    taken.add(candidate)
    return candidate


@dataclass
class FeatureEncoder:
    """Numeric columns as they are, text columns one-hot over their kept values."""

    numeric: list[str] = field(default_factory=list)
    categories: dict[str, list[str]] = field(default_factory=dict)
    output_columns: list[str] = field(default_factory=list)
    _names: dict[tuple[str, str], str] = field(default_factory=dict)

    @classmethod
    def fit(cls, frame: pd.DataFrame) -> FeatureEncoder:
        """Learn the columns and the kept text values; outcomes play no part."""
        encoder = cls()
        taken: set[str] = set()
        for column in feature_columns(frame):
            values = frame[column]
            if pd.api.types.is_bool_dtype(values) or (
                pd.api.types.is_numeric_dtype(values)
            ):
                encoder.numeric.append(column)
                encoder.output_columns.append(_safe_name(column, taken))
                encoder._names[(column, "")] = encoder.output_columns[-1]
                continue
            text = values.astype("string").fillna(MISSING_TEXT)
            counts = text.value_counts()
            kept = [str(v) for v in counts.index[:MAX_CATEGORIES]]
            if len(counts) > MAX_CATEGORIES:
                kept.append(OTHER)
                logger.info(
                    "%s: %d values, the %d most frequent kept, the rest pooled",
                    column,
                    len(counts),
                    MAX_CATEGORIES,
                )
            encoder.categories[column] = kept
            for value in kept:
                name = _safe_name(f"{column}={value}", taken)
                encoder._names[(column, value)] = name
                encoder.output_columns.append(name)
        return encoder

    @property
    def input_columns(self) -> list[str]:
        """The upload columns the encoder reads."""
        return [*self.numeric, *self.categories]

    def transform(self, frame: pd.DataFrame) -> pd.DataFrame:
        """The numeric feature matrix; unseen text values count as ``other``."""
        missing = [c for c in self.input_columns if c not in frame.columns]
        if missing:
            raise UploadError([f"missing feature columns {missing}"])
        parts: dict[str, np.ndarray] = {}
        for column in self.numeric:
            values = frame[column].astype("float64").to_numpy()
            if not np.isfinite(values).all():
                raise UploadError([f"numeric column '{column}' has empty cells"])
            parts[self._names[(column, "")]] = values
        for column, kept in self.categories.items():
            text = frame[column].astype("string").fillna(MISSING_TEXT)
            known = text.isin(kept)
            for value in kept:
                hit = (text == value) & known
                if value == OTHER:
                    hit = hit | ~known
                parts[self._names[(column, value)]] = hit.to_numpy(dtype=np.float64)
        return pd.DataFrame(parts, index=frame.index)[self.output_columns]
