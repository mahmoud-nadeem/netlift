"""T64: calculate input-feature PSI against the training split.

Examples:
    # Build the reference from the configured Criteo training split and save it.
    python scripts/monitor_drift.py \
        --current data/incoming/criteo-scoring-inputs.csv \
        --save-reference data/processed/criteo-train-psi-reference.json

    # Reuse the saved training-only reference for later scoring batches.
    python scripts/monitor_drift.py \
        --reference data/processed/criteo-train-psi-reference.json \
        --current data/incoming/criteo-scoring-inputs.csv \
        --output reports/drift/criteo-latest.json

The current CSV may be the same input file sent to POST /score/batch. The script
removes only the request metadata columns customer_id, contact_cost and
conversion_margin. It rejects treatment, exposure, outcomes and other columns
forbidden by the frozen T36 feature contract.
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from netlift.data.contracts import (
    HILLSTROM_MENS_VS_CONTROL,
    HILLSTROM_WOMENS_VS_CONTROL,
    DatasetName,
    TargetOutcome,
    TreatmentDefinition,
)
from netlift.data.pipeline import load_splits
from netlift.monitoring.psi import (
    PSIReferenceProfile,
    PSISettings,
    build_reference_profile,
    compare_with_profile,
    load_psi_settings,
    load_reference_profile,
    make_drift_report,
    save_reference_profile,
)

logger = logging.getLogger("netlift.monitor_drift")
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "config" / "drift.yaml"
BATCH_METADATA_COLUMNS = ("customer_id", "contact_cost", "conversion_margin")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Calculate input-feature PSI against the training split.",
        epilog=(
            "Examples:\n"
            "  python scripts/monitor_drift.py --current batch.csv "
            "--save-reference reports/drift/train-reference.json\n"
            "  python scripts/monitor_drift.py --reference "
            "reports/drift/train-reference.json --current next-batch.csv"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--current",
        type=Path,
        required=True,
        help="Current preprocessed scoring inputs as CSV or Parquet.",
    )
    parser.add_argument(
        "--reference",
        type=Path,
        default=None,
        help="Optional saved training-only PSI reference profile (JSON).",
    )
    parser.add_argument(
        "--save-reference",
        type=Path,
        default=None,
        help="Save the fitted training-only PSI profile as a compact JSON file.",
    )
    parser.add_argument(
        "--dataset",
        choices=("criteo", "hillstrom"),
        default="criteo",
        help=(
            "Dataset used to build the training reference when --reference is omitted."
        ),
    )
    parser.add_argument(
        "--target",
        choices=("visit", "conversion"),
        default="conversion",
        help="Target comparison used by the canonical split (default: conversion).",
    )
    parser.add_argument(
        "--hillstrom-arm",
        choices=("mens", "womens"),
        default="mens",
        help="Hillstrom treatment arm compared with no-email (default: mens).",
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "reports" / "drift" / "latest.json",
        help="Destination for the JSON report.",
    )
    return parser.parse_args(argv)


def read_frame(path: Path) -> pd.DataFrame:
    """Read a feature frame from CSV or Parquet based on its extension."""
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(path)
    if suffix in {".parquet", ".pq"}:
        return pd.read_parquet(path)
    raise ValueError(f"Unsupported file type for {path}; use .csv or .parquet/.pq.")


def current_feature_frame(path: Path) -> pd.DataFrame:
    """Read scoring inputs and remove only the three T45 request metadata fields."""
    frame = read_frame(path)
    if not frame.columns.is_unique:
        raise ValueError(f"Current input {path} contains duplicate column names.")
    metadata = [column for column in BATCH_METADATA_COLUMNS if column in frame.columns]
    if metadata:
        logger.info("Ignoring scoring request metadata columns: %s", metadata)
        frame = frame.drop(columns=metadata)
    return frame


def _hillstrom_treatment(arm: str) -> TreatmentDefinition:
    return HILLSTROM_MENS_VS_CONTROL if arm == "mens" else HILLSTROM_WOMENS_VS_CONTROL


def training_reference(args: argparse.Namespace) -> tuple[pd.DataFrame, str]:
    """Load the canonical training X only; never call LockedTestSplit.open()."""
    dataset: DatasetName = args.dataset
    target: TargetOutcome = args.target
    treatment = (
        _hillstrom_treatment(args.hillstrom_arm) if dataset == "hillstrom" else None
    )
    splits = load_splits(dataset, target=target, treatment=treatment)
    return splits.train.X.copy(), f"{dataset}/{target}/train"


def load_reference_profile_for_run(
    args: argparse.Namespace, settings: PSISettings
) -> tuple[PSIReferenceProfile, PSISettings]:
    """Load a saved profile or fit one from the canonical training split."""
    if args.reference is not None:
        profile = load_reference_profile(args.reference)
        # Binning and smoothing are fitted into the saved profile. Alert levels
        # remain configurable at report time without exposing training rows.
        effective_settings = PSISettings(
            bins=profile.settings.bins,
            smoothing=profile.settings.smoothing,
            warning_threshold=settings.warning_threshold,
            alert_threshold=settings.alert_threshold,
        )
        return profile, effective_settings

    reference, source = training_reference(args)
    profile = build_reference_profile(reference, settings, source=source)
    if args.save_reference is not None:
        save_reference_profile(args.save_reference, profile)
        logger.info(
            "Saved compact training PSI profile for %d rows to %s",
            profile.rows,
            args.save_reference,
        )
    return profile, settings


def write_report(path: Path, report: dict[str, Any]) -> None:
    """Write JSON to a temporary sibling, then atomically replace the destination."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def run(args: argparse.Namespace) -> dict[str, Any]:
    settings: PSISettings = load_psi_settings(args.config)
    if args.reference is not None and args.save_reference is not None:
        raise ValueError("Do not combine --reference with --save-reference.")

    profile, effective_settings = load_reference_profile_for_run(args, settings)
    current = current_feature_frame(args.current)
    results = compare_with_profile(current, profile, effective_settings)
    report = make_drift_report(
        results,
        reference_rows=profile.rows,
        current_rows=len(current),
        settings=effective_settings,
        reference_source=profile.source,
        current_source=args.current.name,
    )
    write_report(args.output, report)
    logger.info(
        "Feature drift report written to %s: %s across %d features",
        args.output,
        report["summary"]["level"],
        len(results),
    )
    for result in results:
        logger.info("%s PSI=%.6f (%s)", result.feature, result.psi, result.level)
    return report


def main(argv: list[str] | None = None) -> int:
    """Run the feature-drift report; return 2 on input or configuration errors."""
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    args = parse_args(argv)
    try:
        report = run(args)
    except (OSError, ValueError, yaml.YAMLError, pd.errors.ParserError) as exc:
        logger.error("Could not generate feature drift report: %s", exc)
        return 2
    logger.info("Overall PSI level: %s", report["summary"]["level"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
