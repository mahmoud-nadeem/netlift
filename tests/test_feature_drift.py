"""Tests for the T64 input-feature PSI monitor."""

from __future__ import annotations

import json
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from netlift.monitoring.psi import (
    DriftConfigError,
    PSISettings,
    build_reference_profile,
    compare_feature_frames,
    compare_with_profile,
    load_psi_settings,
    load_reference_profile,
    make_drift_report,
    save_reference_profile,
)
from netlift.utils.errors import ContractError
from scripts import monitor_drift


def test_identical_feature_frames_have_zero_psi() -> None:
    reference = pd.DataFrame(
        {
            "continuous": np.linspace(0.0, 1.0, 200),
            "binary": np.tile([0, 1], 100),
        }
    )

    results = compare_feature_frames(reference, reference.copy(), PSISettings())

    assert [item.feature for item in results] == ["continuous", "binary"]
    assert all(item.psi == pytest.approx(0.0, abs=1e-12) for item in results)
    assert all(item.level == "stable" for item in results)


def test_continuous_shift_uses_reference_quantile_bins() -> None:
    rng = np.random.default_rng(17)
    reference = pd.DataFrame({"f0": rng.normal(0.0, 1.0, 5_000)})
    current = pd.DataFrame({"f0": rng.normal(1.5, 1.0, 5_000)})

    result = compare_feature_frames(reference, current, PSISettings())[0]

    assert result.binning == "quantile"
    assert result.psi > 0.25
    assert result.level == "alert"


def test_unseen_discrete_value_contributes_to_psi() -> None:
    reference = pd.DataFrame({"one_hot": np.tile([0, 1], 100)})
    current = pd.DataFrame({"one_hot": np.tile([0, 1, 2, 2], 50)})

    result = compare_feature_frames(reference, current, PSISettings())[0]

    assert result.binning == "discrete"
    assert result.psi > 0.0


def test_shift_in_constant_reference_feature_is_detected() -> None:
    reference = pd.DataFrame({"constant": np.ones(100)})
    current = pd.DataFrame({"constant": np.r_[np.ones(90), np.zeros(10)]})

    result = compare_feature_frames(reference, current, PSISettings())[0]

    assert result.binning == "discrete"
    assert result.psi > 0.0
    assert result.level in {"warning", "alert"}


def test_current_columns_must_match_reference_exactly() -> None:
    reference = pd.DataFrame({"f0": [0.0, 1.0], "f1": [1.0, 2.0]})
    current = pd.DataFrame({"f0": [0.0, 1.0], "f2": [1.0, 2.0]})

    with pytest.raises(ContractError, match="must exactly match"):
        compare_feature_frames(reference, current, PSISettings())


def test_frozen_feature_contract_rejects_forbidden_columns() -> None:
    reference = pd.DataFrame({"f0": [0.0, 1.0]})
    current = pd.DataFrame({"f0": [0.0, 1.0], "exposure": [0, 1]})

    with pytest.raises(ContractError, match="Forbidden column"):
        compare_feature_frames(reference, current, PSISettings())


def test_feature_contract_rejects_non_finite_values() -> None:
    reference = pd.DataFrame({"f0": [0.0, 1.0]})
    current = pd.DataFrame({"f0": [0.0, np.inf]})

    with pytest.raises(ContractError, match="Infinite value"):
        compare_feature_frames(reference, current, PSISettings())


def test_feature_contract_rejects_missing_values() -> None:
    reference = pd.DataFrame({"f0": [0.0, 1.0]})
    current = pd.DataFrame({"f0": [0.0, np.nan]})

    with pytest.raises(ContractError, match="Missing value"):
        compare_feature_frames(reference, current, PSISettings())


def test_duplicate_feature_names_are_rejected() -> None:
    reference = pd.DataFrame([[0.0, 1.0]], columns=["f0", "f0"])
    current = pd.DataFrame({"f0": [0.0]})

    with pytest.raises(ContractError, match="duplicate"):
        compare_feature_frames(reference, current, PSISettings())


def test_settings_reject_invalid_threshold_order() -> None:
    with pytest.raises(DriftConfigError, match="greater than"):
        PSISettings(warning_threshold=0.25, alert_threshold=0.10)


def test_settings_reject_non_finite_smoothing() -> None:
    with pytest.raises(DriftConfigError, match="finite"):
        PSISettings(smoothing=float("inf"))


def test_config_loader_reads_t64_psi_settings(tmp_path: Path) -> None:
    config = tmp_path / "drift.yaml"
    config.write_text(
        """\
        psi:
          bins: 8
          smoothing: 0.25
          warning_threshold: 0.08
          alert_threshold: 0.22
        """,
        encoding="utf-8",
    )

    settings = load_psi_settings(config)

    assert settings == PSISettings(
        bins=8,
        smoothing=0.25,
        warning_threshold=0.08,
        alert_threshold=0.22,
    )


def test_config_loader_wraps_malformed_yaml(tmp_path: Path) -> None:
    config = tmp_path / "bad.yaml"
    config.write_text("psi: [unterminated", encoding="utf-8")

    with pytest.raises(DriftConfigError, match="Invalid YAML"):
        load_psi_settings(config)


def test_current_feature_frame_drops_only_t45_request_metadata(tmp_path: Path) -> None:
    current_path = tmp_path / "current.csv"
    pd.DataFrame(
        {
            "customer_id": ["c1", "c2"],
            "contact_cost": [5.0, 5.0],
            "conversion_margin": [200.0, 200.0],
            "f0": [0.1, 0.2],
        }
    ).to_csv(current_path, index=False)

    features = monitor_drift.current_feature_frame(current_path)

    assert list(features.columns) == ["f0"]


def test_training_reference_uses_train_x_without_opening_locked_test(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    training = pd.DataFrame({"f0": [0.1, 0.2]})

    class LockedTestMustStayClosed:
        def open(self, *_args: object, **_kwargs: object) -> None:
            raise AssertionError(
                "The drift monitor must never open the locked test split."
            )

    splits = SimpleNamespace(
        train=SimpleNamespace(X=training),
        test=LockedTestMustStayClosed(),
    )
    monkeypatch.setattr(monitor_drift, "load_splits", lambda *_args, **_kwargs: splits)

    reference, source = monitor_drift.training_reference(
        Namespace(dataset="criteo", target="conversion", hillstrom_arm="mens")
    )

    pd.testing.assert_frame_equal(reference, training)
    assert source == "criteo/conversion/train"


def test_json_report_contains_per_feature_levels() -> None:
    reference = pd.DataFrame({"f0": np.linspace(0, 1, 100)})
    current = pd.DataFrame({"f0": np.linspace(0, 1, 100)})
    settings = PSISettings()
    results = compare_feature_frames(reference, current, settings)

    report = make_drift_report(
        results,
        reference_rows=len(reference),
        current_rows=len(current),
        settings=settings,
        reference_source="criteo/conversion/train",
        current_source="scoring-input.csv",
    )
    encoded = json.loads(json.dumps(report, allow_nan=False))

    assert encoded["monitor"] == "input_feature_drift"
    assert encoded["summary"]["level"] == "stable"
    assert encoded["features"][0]["feature"] == "f0"
    assert encoded["scope_note"].find("does not calculate") >= 0


def test_saved_reference_profile_is_compact_and_reusable(tmp_path: Path) -> None:
    reference = pd.DataFrame(
        {"f0": np.linspace(0.0, 1.0, 100), "flag": np.tile([0, 1], 50)}
    )
    settings = PSISettings()
    profile = build_reference_profile(
        reference, settings, source="criteo/conversion/train"
    )
    profile_path = tmp_path / "reference.json"

    save_reference_profile(profile_path, profile)
    saved = load_reference_profile(profile_path)
    results = compare_with_profile(reference.copy(), saved, settings)
    raw = json.loads(profile_path.read_text(encoding="utf-8"))

    assert saved.rows == 100
    assert saved.source == "criteo/conversion/train"
    assert all(item.psi == pytest.approx(0.0, abs=1e-12) for item in results)
    assert "reference_counts" in raw["features"][0]
    assert "rows_data" not in raw
    assert len(profile_path.read_bytes()) < 10_000


def test_saved_reference_rejects_fractional_bin_counts(tmp_path: Path) -> None:
    profile = build_reference_profile(
        pd.DataFrame({"f0": [0.0, 1.0]}),
        PSISettings(),
        source="test/train",
    ).to_dict()
    profile["features"][0]["reference_counts"][0] = 1.5
    path = tmp_path / "invalid-reference.json"
    path.write_text(json.dumps(profile), encoding="utf-8")

    with pytest.raises(DriftConfigError, match="reference_counts"):
        load_reference_profile(path)


def test_cli_writes_report_from_saved_reference_profile(tmp_path: Path) -> None:
    reference_path = tmp_path / "reference.json"
    current_path = tmp_path / "current.csv"
    output_path = tmp_path / "reports" / "drift.json"
    config_path = Path(__file__).resolve().parents[1] / "config" / "drift.yaml"
    reference = pd.DataFrame({"f0": np.linspace(0.0, 1.0, 100)})
    current = pd.DataFrame(
        {
            "customer_id": [f"c{i}" for i in range(100)],
            "f0": np.linspace(0.0, 1.0, 100),
        }
    )
    profile = build_reference_profile(
        reference, PSISettings(), source="criteo/conversion/train"
    )
    save_reference_profile(reference_path, profile)
    current.to_csv(current_path, index=False)

    exit_code = monitor_drift.main(
        [
            "--reference",
            str(reference_path),
            "--current",
            str(current_path),
            "--config",
            str(config_path),
            "--output",
            str(output_path),
        ]
    )

    assert exit_code == 0
    saved = json.loads(output_path.read_text(encoding="utf-8"))
    assert saved["reference"]["rows"] == 100
    assert saved["current"]["rows"] == 100
    assert saved["summary"]["level"] == "stable"


def test_cli_returns_two_for_forbidden_current_feature(tmp_path: Path) -> None:
    reference_path = tmp_path / "reference.json"
    current_path = tmp_path / "current.csv"
    output_path = tmp_path / "reports" / "drift.json"
    config_path = Path(__file__).resolve().parents[1] / "config" / "drift.yaml"
    profile = build_reference_profile(
        pd.DataFrame({"f0": [0.0, 1.0]}),
        PSISettings(),
        source="test/train",
    )
    save_reference_profile(reference_path, profile)
    pd.DataFrame({"f0": [0.0, 1.0], "exposure": [0, 1]}).to_csv(
        current_path, index=False
    )

    exit_code = monitor_drift.main(
        [
            "--reference",
            str(reference_path),
            "--current",
            str(current_path),
            "--config",
            str(config_path),
            "--output",
            str(output_path),
        ]
    )

    assert exit_code == 2
    assert not output_path.exists()


def test_cli_returns_two_for_invalid_drift_configuration(tmp_path: Path) -> None:
    reference_path = tmp_path / "reference.json"
    current_path = tmp_path / "current.csv"
    config_path = tmp_path / "bad-drift.yaml"
    output_path = tmp_path / "reports" / "drift.json"
    features = pd.DataFrame({"f0": [0.0, 1.0]})
    profile = build_reference_profile(features, PSISettings(), source="test/train")
    save_reference_profile(reference_path, profile)
    features.to_csv(current_path, index=False)
    config_path.write_text("psi: [unterminated", encoding="utf-8")

    exit_code = monitor_drift.main(
        [
            "--reference",
            str(reference_path),
            "--current",
            str(current_path),
            "--config",
            str(config_path),
            "--output",
            str(output_path),
        ]
    )

    assert exit_code == 2
    assert not output_path.exists()
