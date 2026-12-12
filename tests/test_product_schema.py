"""Tests for the campaign upload: validation and feature encoding (netlift.product.schema)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from netlift.product import schema
from netlift.product.schema import FeatureEncoder, UploadError, read_csv


def campaign_frame(rows: int = 2_000, seed: int = 0) -> pd.DataFrame:
    """A valid upload: both arms, both outcomes, one numeric and one text feature."""
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        {
            "customer_id": [f"c{i}" for i in range(rows)],
            "treatment": np.arange(rows) % 2,
            "outcome": (rng.random(rows) < 0.2).astype(int),
            "age": rng.integers(18, 80, rows),
            "city": rng.choice(["Cairo", "Giza", "Alex"], rows),
        }
    )


def problems_of(frame: pd.DataFrame) -> list[str]:
    """The problems validate_campaign lists for a frame."""
    with pytest.raises(UploadError) as caught:
        schema.validate_campaign(frame)
    return caught.value.problems


def test_a_valid_campaign_passes() -> None:
    schema.validate_campaign(campaign_frame())


def test_every_problem_is_listed_at_once() -> None:
    frame = campaign_frame()
    frame.loc[0, "treatment"] = 2
    frame.loc[1, "outcome"] = 7
    frame.loc[2, "customer_id"] = "c3"
    frame["age"] = frame["age"].astype(float)
    frame.loc[4, "age"] = np.nan
    frame["conversion"] = 0
    problems = problems_of(frame)
    joined = " | ".join(problems)
    assert "'treatment' must be 0 or 1" in joined
    assert "'outcome' must be 0 or 1" in joined
    assert "repeated values" in joined
    assert "numeric column 'age' has 1 empty cells" in joined
    assert "['conversion'] look like outcomes" in joined
    assert len(problems) == 5


def test_missing_columns_and_too_few_rows() -> None:
    frame = campaign_frame(500).drop(columns=["outcome"])
    joined = " | ".join(problems_of(frame))
    assert "missing required columns ['outcome']" in joined
    assert "500 rows; at least 1000" in joined


def test_one_arm_only_is_refused() -> None:
    frame = campaign_frame()
    frame["treatment"] = 1
    assert any("no control customers" in p for p in problems_of(frame))


def test_an_arm_without_both_outcomes_is_refused() -> None:
    frame = campaign_frame()
    frame.loc[frame["treatment"] == 0, "outcome"] = 0
    assert any("control customers all have outcome 0" in p for p in problems_of(frame))


def test_the_row_limit_applies_to_uploads_only() -> None:
    frame = campaign_frame(2_000)
    assert any("at most 1500" in p for p in _limited(frame, 1_500))
    schema.validate_campaign(frame, max_rows=None)


def _limited(frame: pd.DataFrame, max_rows: int) -> list[str]:
    """The problems under a given row limit."""
    with pytest.raises(UploadError) as caught:
        schema.validate_campaign(frame, max_rows=max_rows)
    return caught.value.problems


def test_duplicate_header_names_are_refused() -> None:
    payload = b"customer_id,treatment,outcome,age,age\nc1,1,0,30,31\n"
    with pytest.raises(UploadError, match="duplicate column names"):
        read_csv(payload)


def test_non_utf8_and_empty_files_are_refused() -> None:
    with pytest.raises(UploadError, match="UTF-8"):
        read_csv(b"\xff\xfe\x00bad")
    with pytest.raises(UploadError, match="empty"):
        read_csv(b"")


def test_customer_ids_stay_text() -> None:
    frame = read_csv(b"customer_id,treatment,outcome,age\n007,1,0,30\n")
    assert frame.loc[0, "customer_id"] == "007"


def test_text_columns_are_one_hot_with_a_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(schema, "MAX_CATEGORIES", 2)
    frame = campaign_frame()
    frame["city"] = ["Cairo"] * 1000 + ["Giza"] * 600 + ["Alex"] * 300 + ["Aswan"] * 100
    encoder = FeatureEncoder.fit(frame)
    assert encoder.numeric == ["age"]
    assert encoder.categories == {"city": ["Cairo", "Giza", schema.OTHER]}
    X = encoder.transform(frame)
    assert list(X.columns) == ["age", "city=Cairo", "city=Giza", "city=other"]
    assert X["city=other"].sum() == 400
    assert (X[["city=Cairo", "city=Giza", "city=other"]].sum(axis=1) == 1).all()


def test_unseen_text_values_count_as_other_or_as_nothing() -> None:
    encoder = FeatureEncoder.fit(campaign_frame())
    new = campaign_frame(3).assign(city=["Luxor", "Cairo", None])
    X = encoder.transform(new)
    city = [c for c in X.columns if c.startswith("city=")]
    assert X.loc[0, city].sum() == 0  # no pooled value was learned, so nothing is set
    assert X.loc[1, "city=Cairo"] == 1


def test_names_lightgbm_refuses_are_made_safe() -> None:
    frame = campaign_frame()
    frame["band"] = np.where(frame.index % 2 == 0, "$1,000 +", "[low]")
    encoder = FeatureEncoder.fit(frame)
    assert all(not schema.LIGHTGBM_UNSAFE.search(c) for c in encoder.output_columns)


def test_transform_needs_every_feature_column() -> None:
    encoder = FeatureEncoder.fit(campaign_frame())
    with pytest.raises(UploadError, match="missing feature columns"):
        encoder.transform(campaign_frame().drop(columns=["age"]))
