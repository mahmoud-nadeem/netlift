"""Population Stability Index (PSI) for model input-feature drift.

The reference distribution is always the training feature matrix. Bins are fitted
from that reference and reused for each current scoring batch; current data never
influences the reference bins. A saved reference profile contains only bin counts,
boundaries and training dtypes, not the training rows.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd
import yaml

from netlift.data.contracts import validate_features
from netlift.utils.errors import ContractError

DriftLevel = Literal["stable", "warning", "alert"]
BinningMethod = Literal["discrete", "quantile"]
REFERENCE_PROFILE_SCHEMA_VERSION = 2


class DriftConfigError(ValueError):
    """Raised when drift configuration or a saved PSI reference is invalid."""


@dataclass(frozen=True)
class PSISettings:
    """Settings for PSI binning, smoothing and configurable alert levels."""

    bins: int = 10
    smoothing: float = 0.5
    warning_threshold: float = 0.10
    alert_threshold: float = 0.25

    def __post_init__(self) -> None:
        if (
            isinstance(self.bins, bool)
            or not isinstance(self.bins, int)
            or self.bins < 2
        ):
            raise DriftConfigError("psi.bins must be an integer >= 2.")
        for name, value in (
            ("psi.smoothing", self.smoothing),
            ("psi.warning_threshold", self.warning_threshold),
            ("psi.alert_threshold", self.alert_threshold),
        ):
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise DriftConfigError(f"{name} must be a finite number.")
            if not math.isfinite(float(value)):
                raise DriftConfigError(f"{name} must be finite; got {value!r}.")
        if self.smoothing <= 0:
            raise DriftConfigError("psi.smoothing must be > 0.")
        if self.warning_threshold < 0:
            raise DriftConfigError("psi.warning_threshold must be >= 0.")
        if self.alert_threshold <= self.warning_threshold:
            raise DriftConfigError(
                "psi.alert_threshold must be greater than psi.warning_threshold."
            )


@dataclass(frozen=True)
class PSIReferenceFeature:
    """Compact, row-free reference distribution for one numeric feature."""

    feature: str
    binning: BinningMethod
    reference_min: float
    reference_max: float
    reference_counts: tuple[int, ...]
    reference_dtype: str
    categories: tuple[float, ...] = ()
    internal_edges: tuple[float, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return this feature's compact, JSON-serializable reference profile."""
        return {
            "feature": self.feature,
            "binning": self.binning,
            "reference_min": self.reference_min,
            "reference_max": self.reference_max,
            "reference_counts": list(self.reference_counts),
            "reference_dtype": self.reference_dtype,
            "categories": list(self.categories),
            "internal_edges": list(self.internal_edges),
        }


@dataclass(frozen=True)
class PSIReferenceProfile:
    """Training-only bin distributions reusable across current scoring batches."""

    source: str
    rows: int
    settings: PSISettings
    features: tuple[PSIReferenceFeature, ...]

    def to_dict(self) -> dict[str, Any]:
        """Return the complete versioned profile without including training rows."""
        return {
            "schema_version": REFERENCE_PROFILE_SCHEMA_VERSION,
            "method": "population_stability_index",
            "reference_split": "train",
            "source": self.source,
            "rows": self.rows,
            "settings": asdict(self.settings),
            "features": [feature.to_dict() for feature in self.features],
        }


@dataclass(frozen=True)
class FeaturePSI:
    """PSI result for one feature."""

    feature: str
    psi: float
    level: DriftLevel
    binning: BinningMethod
    bin_count: int
    reference_min: float
    reference_max: float
    current_min: float
    current_max: float

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable result."""
        return asdict(self)


def load_psi_settings(path: Path) -> PSISettings:
    """Load and validate the ``psi`` settings from a YAML file."""
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise DriftConfigError(f"Invalid YAML in {path}: {exc}") from exc
    except OSError as exc:
        raise DriftConfigError(
            f"Cannot read drift configuration {path}: {exc}"
        ) from exc

    if not isinstance(document, dict):
        raise DriftConfigError(f"{path} must contain a YAML mapping.")
    section = document.get("psi")
    if not isinstance(section, dict):
        raise DriftConfigError(f"{path}: 'psi' must be a mapping.")

    allowed = {"bins", "smoothing", "warning_threshold", "alert_threshold"}
    unknown = sorted(set(section) - allowed)
    if unknown:
        raise DriftConfigError(f"{path}: unknown psi setting(s): {unknown}.")
    missing = sorted(allowed - set(section))
    if missing:
        raise DriftConfigError(f"{path}: missing psi setting(s): {missing}.")

    try:
        return PSISettings(**section)
    except TypeError as exc:
        raise DriftConfigError(f"Invalid settings in {path}: {exc}") from exc


def _validate_feature_frame(frame: pd.DataFrame, name: str) -> None:
    """Validate frame shape, column names and the frozen numeric-feature contract."""
    if not isinstance(frame, pd.DataFrame):
        raise ContractError(f"{name} must be a pandas DataFrame.")
    if frame.empty:
        raise ContractError(f"{name} must contain at least one row.")
    if not frame.columns.is_unique:
        raise ContractError(f"{name} contains duplicate feature column names.")
    if not all(isinstance(column, str) and column.strip() for column in frame.columns):
        raise ContractError(f"{name} feature names must be non-empty strings.")
    if frame.shape[1] == 0:
        raise ContractError(f"{name} must contain at least one feature column.")
    validate_features(frame)


def _fit_reference_feature(
    feature: str, values: np.ndarray, bins: int, reference_dtype: str
) -> PSIReferenceFeature:
    """Fit one feature's bins using reference values only."""
    unique_values = np.unique(values)
    reference_min = float(values.min())
    reference_max = float(values.max())

    if unique_values.size <= bins:
        categories = tuple(float(value) for value in unique_values)
        indices = np.searchsorted(unique_values, values)
        counts = np.bincount(indices, minlength=unique_values.size + 1)
        return PSIReferenceFeature(
            feature=feature,
            binning="discrete",
            reference_min=reference_min,
            reference_max=reference_max,
            reference_counts=tuple(int(value) for value in counts),
            reference_dtype=reference_dtype,
            categories=categories,
        )

    quantiles = np.quantile(values, np.linspace(0.0, 1.0, bins + 1))
    internal_edges = np.unique(quantiles[1:-1])
    core_bin_count = internal_edges.size + 1
    indices = 1 + np.searchsorted(internal_edges, values, side="right")
    counts = np.bincount(indices, minlength=core_bin_count + 2)
    return PSIReferenceFeature(
        feature=feature,
        binning="quantile",
        reference_min=reference_min,
        reference_max=reference_max,
        reference_counts=tuple(int(value) for value in counts),
        reference_dtype=reference_dtype,
        internal_edges=tuple(float(value) for value in internal_edges),
    )


def build_reference_profile(
    reference: pd.DataFrame,
    settings: PSISettings,
    *,
    source: str,
) -> PSIReferenceProfile:
    """Fit a compact PSI reference profile from the training-only feature matrix."""
    _validate_feature_frame(reference, "reference")
    if not isinstance(source, str) or not source.strip():
        raise ContractError("reference source must be a non-empty string.")
    features = tuple(
        _fit_reference_feature(
            str(feature),
            reference[feature].to_numpy(dtype=np.float64, copy=False),
            settings.bins,
            str(reference[feature].dtype),
        )
        for feature in reference.columns
    )
    return PSIReferenceProfile(
        source=source,
        rows=len(reference),
        settings=settings,
        features=features,
    )


def save_reference_profile(path: Path, profile: PSIReferenceProfile) -> None:
    """Save the compact reference profile; no training rows are written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(
        json.dumps(profile.to_dict(), indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _load_reference_dtype(raw_dtype: Any, path: Path, feature: str) -> str:
    """Validate and normalize a saved NumPy-compatible numeric dtype."""
    if not isinstance(raw_dtype, str) or not raw_dtype.strip():
        raise DriftConfigError(
            f"{path}: missing or invalid reference_dtype for {feature!r}."
        )
    try:
        dtype = np.dtype(raw_dtype)
    except (TypeError, ValueError) as exc:
        raise DriftConfigError(
            f"{path}: invalid reference_dtype for {feature!r}: {raw_dtype!r}."
        ) from exc
    if dtype.kind not in "biuf":
        raise DriftConfigError(
            f"{path}: reference_dtype for {feature!r} must be numeric, "
            f"got {raw_dtype!r}."
        )
    return dtype.name


def load_reference_profile(path: Path) -> PSIReferenceProfile:
    """Read and validate a previously generated training-only PSI profile."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DriftConfigError(
            f"Cannot read PSI reference profile {path}: {exc}"
        ) from exc

    if (
        not isinstance(document, dict)
        or document.get("schema_version") != REFERENCE_PROFILE_SCHEMA_VERSION
    ):
        raise DriftConfigError(
            f"{path} is not a supported PSI reference profile "
            f"(schema {REFERENCE_PROFILE_SCHEMA_VERSION}); rebuild it from train.X."
        )
    if document.get("method") != "population_stability_index":
        raise DriftConfigError(
            f"{path} is not a population-stability reference profile."
        )
    if document.get("reference_split") != "train":
        raise DriftConfigError(f"{path} must identify its reference split as 'train'.")
    source = document.get("source")
    rows = document.get("rows")
    if not isinstance(source, str) or not source.strip():
        raise DriftConfigError(f"{path}: reference source must be a non-empty string.")
    if isinstance(rows, bool) or not isinstance(rows, int) or rows < 1:
        raise DriftConfigError(f"{path}: reference rows must be a positive integer.")

    raw_settings = document.get("settings")
    if not isinstance(raw_settings, dict):
        raise DriftConfigError(f"{path}: settings must be a mapping.")
    try:
        settings = PSISettings(**raw_settings)
    except (TypeError, DriftConfigError) as exc:
        raise DriftConfigError(f"{path}: invalid saved settings: {exc}") from exc

    raw_features = document.get("features")
    if not isinstance(raw_features, list) or not raw_features:
        raise DriftConfigError(f"{path}: features must be a non-empty list.")
    features: list[PSIReferenceFeature] = []
    seen: set[str] = set()
    for raw in raw_features:
        if not isinstance(raw, dict):
            raise DriftConfigError(f"{path}: each feature profile must be a mapping.")
        name = raw.get("feature")
        binning = raw.get("binning")
        if not isinstance(name, str) or not name.strip() or name in seen:
            raise DriftConfigError(
                f"{path}: feature names must be non-empty and unique."
            )
        if binning not in {"discrete", "quantile"}:
            raise DriftConfigError(f"{path}: unsupported binning method for {name!r}.")
        try:
            minimum = float(raw["reference_min"])
            maximum = float(raw["reference_max"])
            raw_counts = raw["reference_counts"]
            if not isinstance(raw_counts, list) or any(
                isinstance(value, bool) or not isinstance(value, int) or value < 0
                for value in raw_counts
            ):
                raise ValueError("reference_counts must be non-negative integers")
            counts = tuple(raw_counts)
            raw_categories = raw.get("categories", [])
            raw_edges = raw.get("internal_edges", [])
            if not isinstance(raw_categories, list) or not isinstance(raw_edges, list):
                raise TypeError("categories and internal_edges must be lists")
            categories = tuple(float(value) for value in raw_categories)
            edges = tuple(float(value) for value in raw_edges)
        except (KeyError, TypeError, ValueError) as exc:
            raise DriftConfigError(
                f"{path}: malformed feature profile for {name!r}: {exc}"
            ) from exc
        reference_dtype = _load_reference_dtype(
            raw.get("reference_dtype"), path, name
        )
        if (
            not math.isfinite(minimum)
            or not math.isfinite(maximum)
            or minimum > maximum
            or not counts
            or any(value < 0 for value in counts)
            or sum(counts) != rows
            or any(not math.isfinite(value) for value in (*categories, *edges))
            or tuple(sorted(set(categories))) != categories
            or tuple(sorted(set(edges))) != edges
        ):
            raise DriftConfigError(
                f"{path}: invalid reference values/counts for {name!r}."
            )
        if binning == "discrete" and (
            not categories
            or len(counts) != len(categories) + 1
            or categories[0] < minimum
            or categories[-1] > maximum
            or edges
        ):
            raise DriftConfigError(f"{path}: invalid discrete bins for {name!r}.")
        if binning == "quantile" and (
            len(counts) != len(edges) + 3
            or any(edge < minimum or edge > maximum for edge in edges)
            or categories
        ):
            raise DriftConfigError(f"{path}: invalid quantile bins for {name!r}.")
        features.append(
            PSIReferenceFeature(
                feature=name,
                binning=binning,
                reference_min=minimum,
                reference_max=maximum,
                reference_counts=counts,
                reference_dtype=reference_dtype,
                categories=categories,
                internal_edges=edges,
            )
        )
        seen.add(name)

    return PSIReferenceProfile(
        source=source,
        rows=rows,
        settings=settings,
        features=tuple(features),
    )


def _current_counts(values: np.ndarray, reference: PSIReferenceFeature) -> np.ndarray:
    """Count current values using the reference feature's fixed bins."""
    if reference.binning == "discrete":
        categories = np.asarray(reference.categories, dtype=np.float64)
        indices = np.searchsorted(categories, values)
        safe_indices = np.minimum(indices, categories.size - 1)
        is_known = (indices < categories.size) & (categories[safe_indices] == values)
        indices = np.where(is_known, indices, categories.size)
        return np.bincount(indices, minlength=len(reference.reference_counts)).astype(
            np.float64
        )

    edges = np.asarray(reference.internal_edges, dtype=np.float64)
    core_bin_count = edges.size + 1
    indices = 1 + np.searchsorted(edges, values, side="right")
    indices[values < reference.reference_min] = 0
    indices[values > reference.reference_max] = core_bin_count + 1
    return np.bincount(indices, minlength=len(reference.reference_counts)).astype(
        np.float64
    )


def _psi_from_counts(
    reference_counts: np.ndarray, current_counts: np.ndarray, smoothing: float
) -> float:
    """Calculate PSI after adding a positive pseudocount to every bin."""
    if reference_counts.shape != current_counts.shape or reference_counts.size == 0:
        raise ValueError(
            "Reference and current bin counts must have the same non-empty shape."
        )
    number_of_bins = reference_counts.size
    reference_pct = (reference_counts + smoothing) / (
        reference_counts.sum() + smoothing * number_of_bins
    )
    current_pct = (current_counts + smoothing) / (
        current_counts.sum() + smoothing * number_of_bins
    )
    value = float(
        np.sum((current_pct - reference_pct) * np.log(current_pct / reference_pct))
    )
    if not math.isfinite(value):
        raise ValueError("PSI calculation produced a non-finite result.")
    return max(0.0, value)  # eliminate tiny negative floating-point round-off


def _level(value: float, settings: PSISettings) -> DriftLevel:
    """Map a PSI value to its configured operational level."""
    if value >= settings.alert_threshold:
        return "alert"
    if value >= settings.warning_threshold:
        return "warning"
    return "stable"


def _cast_current_to_reference_dtype(
    current: pd.Series, reference: PSIReferenceFeature
) -> np.ndarray:
    """Restore the training dtype before assigning current values to reference bins."""
    source_values = current.to_numpy(dtype=np.float64, copy=False)
    dtype = np.dtype(reference.reference_dtype)
    if dtype.kind in "iu" and not np.equal(
        source_values, np.trunc(source_values)
    ).all():
        raise ContractError(
            f"Current feature {reference.feature!r} contains fractional values but "
            f"the training dtype was {reference.reference_dtype}."
        )
    if dtype.kind == "b" and not np.isin(source_values, [0.0, 1.0]).all():
        raise ContractError(
            f"Current feature {reference.feature!r} contains values outside 0/1 but "
            "the training dtype was bool."
        )
    with np.errstate(over="ignore", invalid="ignore"):
        cast_values = source_values.astype(dtype, copy=False)
    values = cast_values.astype(np.float64, copy=False)
    if not np.isfinite(values).all():
        raise ContractError(
            f"Current feature {reference.feature!r} cannot be represented as "
            f"the training dtype {reference.reference_dtype}."
        )
    if dtype.kind in "iu" and not np.equal(values, source_values).all():
        raise ContractError(
            f"Current feature {reference.feature!r} contains values outside the "
            f"range of training dtype {reference.reference_dtype}."
        )
    return values


def compare_with_profile(
    current: pd.DataFrame,
    profile: PSIReferenceProfile,
    settings: PSISettings,
) -> list[FeaturePSI]:
    """Compare one scoring-input frame with a saved training reference profile."""
    _validate_feature_frame(current, "current")
    feature_names = [feature.feature for feature in profile.features]
    missing = sorted(set(feature_names) - set(current.columns))
    extra = sorted(set(current.columns) - set(feature_names))
    if missing or extra:
        raise ContractError(
            "Current feature columns must exactly match the training reference. "
            f"Missing: {missing}; unexpected: {extra}."
        )

    results: list[FeaturePSI] = []
    for reference in profile.features:
        values = _cast_current_to_reference_dtype(
            current[reference.feature], reference
        )
        current_counts = _current_counts(values, reference)
        reference_counts = np.asarray(reference.reference_counts, dtype=np.float64)
        value = _psi_from_counts(reference_counts, current_counts, settings.smoothing)
        results.append(
            FeaturePSI(
                feature=reference.feature,
                psi=value,
                level=_level(value, settings),
                binning=reference.binning,
                bin_count=len(reference.reference_counts),
                reference_min=reference.reference_min,
                reference_max=reference.reference_max,
                current_min=float(values.min()),
                current_max=float(values.max()),
            )
        )
    return results


def compare_feature_frames(
    reference: pd.DataFrame,
    current: pd.DataFrame,
    settings: PSISettings,
) -> list[FeaturePSI]:
    """Compare two feature frames; useful for tests and in-memory callers."""
    profile = build_reference_profile(
        reference, settings, source="in-memory training reference"
    )
    return compare_with_profile(current, profile, settings)


def make_drift_report(
    results: list[FeaturePSI],
    *,
    reference_rows: int,
    current_rows: int,
    settings: PSISettings,
    reference_source: str,
    current_source: str,
) -> dict[str, Any]:
    """Build a standalone JSON report for input-feature PSI only."""
    levels: tuple[DriftLevel, ...] = ("stable", "warning", "alert")
    counts = {level: sum(item.level == level for item in results) for level in levels}
    overall: DriftLevel = (
        "alert" if counts["alert"] else "warning" if counts["warning"] else "stable"
    )
    return {
        "schema_version": 1,
        "monitor": "input_feature_drift",
        "method": "population_stability_index",
        "generated_at": pd.Timestamp.now(tz="UTC").isoformat().replace("+00:00", "Z"),
        "reference": {
            "source": reference_source,
            "split": "train",
            "rows": reference_rows,
        },
        "current": {"source": current_source, "rows": current_rows},
        "settings": asdict(settings),
        "summary": {
            "level": overall,
            "feature_count": len(results),
            **{f"{key}_features": value for key, value in counts.items()},
        },
        "features": [item.to_dict() for item in results],
        "scope_note": (
            "This report measures input-feature drift only. It does not calculate "
            "uplift-score drift or effect drift, trigger retraining, or replace the "
            "mock GET /monitor/drift API response."
        ),
    }
