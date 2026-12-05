"""T66: data validation tests for the raw datasets (Criteo, Hillstrom).

These tests run in CI without the real data: they build small synthetic frames
with the real column layout and check that the schema checks accept a valid
frame and reject each kind of corruption. Two tests run only when the raw
Hillstrom file is present locally. A last group keeps the dataset docs in sync
with the schema.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from netlift.data.schema import (
    CRITEO_COLUMNS,
    CRITEO_FEATURES,
    HILLSTROM_CHANNEL,
    HILLSTROM_COLUMNS,
    HILLSTROM_HISTORY_SEGMENTS,
    HILLSTROM_SEGMENTS,
    HILLSTROM_ZIP,
    check_criteo,
    check_hillstrom,
)
from netlift.utils.errors import ContractError

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
DATASET_DOCS = DOCS / "datasets"

HILLSTROM_RAW = ROOT / "data" / "raw" / "hillstrom.csv"
HILLSTROM_SHA256 = "0e5893329d8b93cefecc571777672028290ab69865718020c78c7284f291aece"
CRITEO_SHA256 = "2716e1bf0fd157a93b5bf86924d9088419dfbac2022c6cd90030220634f616dc"


def make_hillstrom(n: int = 500, seed: int = 0) -> pd.DataFrame:
    r = np.random.default_rng(seed)
    return pd.DataFrame(
        {
            "recency": r.integers(1, 13, n),
            "history_segment": r.choice(HILLSTROM_HISTORY_SEGMENTS, n),
            "history": r.random(n) * 500,
            "mens": r.integers(0, 2, n),
            "womens": r.integers(0, 2, n),
            "zip_code": r.choice(HILLSTROM_ZIP, n),
            "newbie": r.integers(0, 2, n),
            "channel": r.choice(HILLSTROM_CHANNEL, n),
            "segment": r.choice(sorted(HILLSTROM_SEGMENTS), n),
            "visit": r.integers(0, 2, n),
            "conversion": r.integers(0, 2, n),
            "spend": r.random(n) * 10,
        }
    )


def make_criteo(n: int = 500, seed: int = 0) -> pd.DataFrame:
    r = np.random.default_rng(seed)
    df = pd.DataFrame({f: r.normal(size=n) for f in CRITEO_FEATURES})
    df["treatment"] = r.integers(0, 2, n)
    df["conversion"] = r.integers(0, 2, n)
    df["visit"] = r.integers(0, 2, n)
    # one-sided non-compliance: only treated rows can be exposed
    df["exposure"] = df["treatment"] * r.integers(0, 2, n)
    return df


# --------------------------------------------------------------------------- #
# Hillstrom
# --------------------------------------------------------------------------- #


def test_hillstrom_valid_frame_passes() -> None:
    check_hillstrom(make_hillstrom())


@pytest.mark.parametrize("column", HILLSTROM_COLUMNS)
def test_hillstrom_missing_column_is_rejected(column: str) -> None:
    with pytest.raises(ContractError, match="missing column"):
        check_hillstrom(make_hillstrom().drop(columns=[column]))


@pytest.mark.parametrize("column", HILLSTROM_COLUMNS)
def test_hillstrom_null_is_rejected(column: str) -> None:
    df = make_hillstrom()
    df[column] = df[column].astype(object)
    df.loc[0, column] = None
    with pytest.raises(ContractError, match="null"):
        check_hillstrom(df)


@pytest.mark.parametrize("column", ["visit", "conversion", "mens", "womens", "newbie"])
def test_hillstrom_non_binary_flag_is_rejected(column: str) -> None:
    df = make_hillstrom()
    df.loc[0, column] = 2
    with pytest.raises(ContractError, match="0/1"):
        check_hillstrom(df)


@pytest.mark.parametrize(
    "column", ["segment", "history_segment", "zip_code", "channel"]
)
def test_hillstrom_unexpected_category_is_rejected(column: str) -> None:
    df = make_hillstrom()
    df.loc[0, column] = "not-a-real-value"
    with pytest.raises(ContractError, match="unexpected value"):
        check_hillstrom(df)


def test_hillstrom_negative_spend_is_rejected() -> None:
    df = make_hillstrom()
    df.loc[0, "spend"] = -1.0
    with pytest.raises(ContractError, match="negative spend"):
        check_hillstrom(df)


def test_hillstrom_non_numeric_column_is_rejected() -> None:
    df = make_hillstrom()
    df["recency"] = df["recency"].astype(str)
    with pytest.raises(ContractError, match="non-numeric"):
        check_hillstrom(df)


def test_hillstrom_has_three_arms() -> None:
    assert HILLSTROM_SEGMENTS == {"Mens E-Mail", "Womens E-Mail", "No E-Mail"}


# --------------------------------------------------------------------------- #
# Criteo
# --------------------------------------------------------------------------- #


def test_criteo_valid_frame_passes() -> None:
    check_criteo(make_criteo())


def test_criteo_has_twelve_features() -> None:
    assert CRITEO_FEATURES == tuple(f"f{i}" for i in range(12))
    assert len(CRITEO_COLUMNS) == 16


@pytest.mark.parametrize("column", CRITEO_COLUMNS)
def test_criteo_missing_column_is_rejected(column: str) -> None:
    with pytest.raises(ContractError, match="missing column"):
        check_criteo(make_criteo().drop(columns=[column]))


@pytest.mark.parametrize("column", CRITEO_COLUMNS)
def test_criteo_null_is_rejected(column: str) -> None:
    df = make_criteo()
    df[column] = df[column].astype(object)
    df.loc[0, column] = None
    with pytest.raises(ContractError, match="null"):
        check_criteo(df)


@pytest.mark.parametrize("column", ["treatment", "conversion", "visit", "exposure"])
def test_criteo_non_binary_flag_is_rejected(column: str) -> None:
    df = make_criteo()
    df.loc[0, column] = 2
    with pytest.raises(ContractError, match="0/1"):
        check_criteo(df)


def test_criteo_non_numeric_feature_is_rejected() -> None:
    df = make_criteo()
    df["f0"] = df["f0"].astype(str)
    with pytest.raises(ContractError, match="non-numeric"):
        check_criteo(df)


def test_criteo_exposed_control_row_is_rejected() -> None:
    df = make_criteo()
    df.loc[0, "treatment"] = 0
    df.loc[0, "exposure"] = 1
    with pytest.raises(ContractError, match="exposed control"):
        check_criteo(df)


# --------------------------------------------------------------------------- #
# Raw file (runs only when the data is present locally; the data is not in git)
# --------------------------------------------------------------------------- #

needs_hillstrom = pytest.mark.skipif(
    not HILLSTROM_RAW.exists(), reason="raw Hillstrom file not present"
)


@needs_hillstrom
def test_hillstrom_raw_file_matches_recorded_checksum() -> None:
    assert hashlib.sha256(HILLSTROM_RAW.read_bytes()).hexdigest() == HILLSTROM_SHA256


@needs_hillstrom
def test_hillstrom_raw_file_passes_schema_check() -> None:
    df = pd.read_csv(HILLSTROM_RAW)
    assert len(df) == 64_000
    check_hillstrom(df)


# --------------------------------------------------------------------------- #
# Documentation stays in sync with the schema
# --------------------------------------------------------------------------- #


def test_data_sources_records_checksums() -> None:
    text = (DOCS / "data-sources.md").read_text(encoding="utf-8")
    assert HILLSTROM_SHA256 in text
    assert CRITEO_SHA256 in text


@pytest.mark.parametrize(
    ("name", "columns"),
    [("criteo", CRITEO_COLUMNS), ("hillstrom", HILLSTROM_COLUMNS)],
)
def test_data_dictionary_documents_every_column(
    name: str, columns: tuple[str, ...]
) -> None:
    path = DATASET_DOCS / f"{name}-data-dictionary.md"
    assert path.exists(), f"missing {path}"
    text = path.read_text(encoding="utf-8")
    undocumented = [c for c in columns if f"`{c}`" not in text]
    assert not undocumented, f"{name}: undocumented column(s) {undocumented}"


@pytest.mark.parametrize("name", ["criteo", "hillstrom"])
def test_dataset_card_has_required_sections(name: str) -> None:
    path = DATASET_DOCS / f"{name}-dataset-card.md"
    assert path.exists(), f"missing {path}"
    text = path.read_text(encoding="utf-8")
    for heading in (
        "## Overview",
        "## Source and licence",
        "## Treatment and outcomes",
        "## Known issues",
        "## Intended use",
    ):
        assert heading in text, f"{path.name}: missing section '{heading}'"
