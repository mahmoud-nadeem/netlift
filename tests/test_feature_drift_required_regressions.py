"""Regression tests for the required T64 PSI reference-profile fixes."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from netlift.monitoring.psi import (
    PSISettings,
    build_reference_profile,
    compare_with_profile,
    load_reference_profile,
    save_reference_profile,
)


@pytest.mark.parametrize(
    ("values", "expected_boundary"),
    [
        (np.r_[np.zeros(50), np.arange(1.0, 51.0)], "minimum"),
        (np.r_[np.arange(80.0), np.full(20, 80.0)], "maximum"),
    ],
)
def test_saved_reference_round_trips_when_quantile_edge_equals_extreme(
    tmp_path: Path,
    values: np.ndarray,
    expected_boundary: str,
) -> None:
    """A quantile edge equal to min/max is valid when reference values are tied."""
    reference = pd.DataFrame({"f0": values})
    settings = PSISettings(bins=10)
    profile = build_reference_profile(
        reference, settings, source="synthetic training reference"
    )
    feature = profile.features[0]

    assert feature.binning == "quantile"
    boundary = (
        feature.reference_min
        if expected_boundary == "minimum"
        else feature.reference_max
    )
    assert boundary in feature.internal_edges

    path = tmp_path / "reference.json"
    save_reference_profile(path, profile)
    loaded = load_reference_profile(path)
    result = compare_with_profile(reference, loaded, settings)[0]

    assert result.psi == pytest.approx(0.0, abs=1e-12)
    shifted = reference + (5.0 if expected_boundary == "minimum" else -10.0)
    shifted_result = compare_with_profile(shifted, loaded, settings)[0]
    assert shifted_result.level == "alert"


def test_eleven_value_skewed_feature_profile_round_trips_and_detects_shift(
    tmp_path: Path,
) -> None:
    """A heavily skewed low-cardinality feature remains loadable and useful."""
    values = np.r_[np.zeros(80, dtype=np.float32), np.arange(1, 11, dtype=np.float32)]
    reference = pd.DataFrame({"f0": values})
    settings = PSISettings(bins=10)
    profile = build_reference_profile(
        reference, settings, source="synthetic training reference"
    )
    assert profile.features[0].binning == "quantile"

    path = tmp_path / "skewed-reference.json"
    save_reference_profile(path, profile)
    loaded = load_reference_profile(path)

    identical = compare_with_profile(reference, loaded, settings)[0]
    shifted = compare_with_profile(reference + 2.0, loaded, settings)[0]
    assert identical.psi == pytest.approx(0.0, abs=1e-12)
    assert shifted.level == "alert"


def test_float32_reference_csv_round_trip_preserves_bin_assignments(
    tmp_path: Path,
) -> None:
    """CSV float64 parsing must not move float32 values across frozen bin edges."""
    rng = np.random.default_rng(42)
    spike = np.full(700, np.float32(10.059654), dtype=np.float32)
    tail = rng.uniform(0.0, 20.0, size=300).astype(np.float32)
    reference = pd.DataFrame({"f1": np.concatenate([spike, tail])})
    settings = PSISettings()
    profile = build_reference_profile(
        reference, settings, source="criteo/conversion/train"
    )
    profile_path = tmp_path / "reference.json"
    save_reference_profile(profile_path, profile)
    loaded_profile = load_reference_profile(profile_path)

    assert loaded_profile.features[0].reference_dtype == "float32"
    csv_path = tmp_path / "same-training-batch.csv"
    reference.to_csv(csv_path, index=False)
    current = pd.read_csv(csv_path)
    assert current["f1"].dtype == np.dtype("float64")

    result = compare_with_profile(current, loaded_profile, settings)[0]

    assert result.psi == pytest.approx(0.0, abs=1e-12)
    assert result.level == "stable"


def test_old_profile_schema_is_rejected_with_rebuild_guidance(tmp_path: Path) -> None:
    """Profiles without stored dtypes must be rebuilt, not silently read as float64."""
    reference = pd.DataFrame({"f0": np.linspace(0.0, 1.0, 100, dtype=np.float32)})
    profile = build_reference_profile(
        reference, PSISettings(), source="criteo/conversion/train"
    ).to_dict()
    profile["schema_version"] = 1
    path = tmp_path / "old-reference.json"
    path.write_text(json.dumps(profile), encoding="utf-8")

    with pytest.raises(ValueError, match="rebuild it from train.X"):
        load_reference_profile(path)
