"""Regression tests for the dashboard's CSV and batch-response boundaries."""

import csv
import io
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from dashboard import batch
from netlift.api.app import create_app
from netlift.api.schema import FIELDS

UPLOAD = b"customer_id,f0\n001,0.25\nmock-insufficient-evidence:002,1\n"
DASHBOARD_APP = Path(__file__).resolve().parents[1] / "dashboard" / "app.py"
# AppTest's default timeout is 3 s per script run, which made these tests flaky:
# a dashboard run sometimes needs longer than that on a busy machine.
APPTEST_TIMEOUT_SECONDS = 30


def open_dashboard() -> AppTest:
    """Load the dashboard in AppTest with a timeout that tolerates slow machines."""
    return AppTest.from_file(DASHBOARD_APP, default_timeout=APPTEST_TIMEOUT_SECONDS)


def test_prepare_valid_csv_with_bom_and_replace_campaign_economics() -> None:
    payload, ids = batch.make_batch_csv(
        b"\xef\xbb\xbfcustomer_id,f0,contact_cost,conversion_margin\n 001 ,1e-3,80,90",
        5,
        200,
    )
    assert ids == ["001"]
    assert list(csv.DictReader(io.StringIO(payload.decode()))) == [
        {
            "customer_id": "001",
            "f0": "0.001",
            "contact_cost": "5",
            "conversion_margin": "200",
        }
    ]


@pytest.mark.parametrize(
    ("upload", "message"),
    [
        (b"customer_id,f0\n\xff,1", "UTF-8"),
        (b"customer_id,f0\na", "wrong number"),
        (b"customer_id,f0\na,nope", "must be numeric"),
        (b"customer_id,f0\na,", "must be numeric"),
        (b"customer_id,f0\na,NaN", "must be finite"),
        (b"customer_id,f0\na,1e999", "must be finite"),
        (b"customer_id,f0\n ,1", "invalid customer ID"),
        (b'customer_id,f0\n"a\nb",1', "invalid customer ID"),
        (b"customer_id,f0\n001,1\n 001 ,2", "duplicate customer ID"),
        (b"customer_id,conversion\na,1", "Forbidden column"),
        (b"customer_id,outcome\na,1", "Remove the outcome"),
        (b"customer_id,f0,F0\na,1,2", "unique"),
        (b"customer_id,f0", "at least one customer row"),
    ],
)
def test_reject_invalid_csv(upload: bytes, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        batch.make_batch_csv(upload, 5, 200)


@pytest.fixture
def valid_response() -> dict[str, bytes]:
    payload, _ = batch.make_batch_csv(UPLOAD, 5, 200)
    result = TestClient(create_app()).post(
        "/score/batch", content=payload, headers={"Content-Type": "text/csv"}
    )
    assert result.status_code == 200
    with zipfile.ZipFile(io.BytesIO(result.content)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def make_archive(files: dict[str, bytes]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return output.getvalue()


def test_accept_real_mock_api_archive(
    monkeypatch: pytest.MonkeyPatch, valid_response: dict[str, bytes]
) -> None:
    monkeypatch.setattr(
        batch, "post", lambda *args, **kwargs: make_archive(valid_response)
    )
    payload, ids = batch.make_batch_csv(UPLOAD, 5, 200)
    scores, summary = batch.score_batch(payload, ids)
    assert summary.is_mock
    assert summary.row_count == 2
    assert scores["customer_id"].tolist() == ids
    assert scores["uplift_ci_95"].iloc[0] == pytest.approx([0.02, 0.04])
    assert scores["recommendation"].tolist() == ["contact", "no_action"]


@pytest.mark.parametrize(
    ("filename", "content", "message"),
    [
        ("scores.csv", None, "batch ZIP"),
        ("summary.json", None, "batch ZIP"),
        ("summary.json", b"{", "invalid summary.json"),
        ("summary.json", b"[]", "invalid summary.json"),
        ("summary.json", b"{}", "invalid summary.json"),
        ("scores.csv", b"customer_id,uplift_score\n001,0.1", "invalid scores.csv"),
        (
            "scores.csv",
            (",".join((*FIELDS, "extra")) + "\n").encode(),
            "invalid scores.csv",
        ),
        (
            "scores.csv",
            (",".join(FIELDS) + "\n001,short").encode(),
            "invalid scores.csv",
        ),
    ],
)
def test_reject_incomplete_or_malformed_api_files(
    monkeypatch: pytest.MonkeyPatch,
    valid_response: dict[str, bytes],
    filename: str,
    content: bytes | None,
    message: str,
) -> None:
    if content is None:
        del valid_response[filename]
    else:
        valid_response[filename] = content
    monkeypatch.setattr(
        batch, "post", lambda *args, **kwargs: make_archive(valid_response)
    )
    with pytest.raises(RuntimeError, match=message):
        batch.score_batch(*batch.make_batch_csv(UPLOAD, 5, 200))


def test_reject_bad_zip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(batch, "post", lambda *args, **kwargs: b"not a zip")
    with pytest.raises(RuntimeError, match="batch ZIP"):
        batch.score_batch(*batch.make_batch_csv(UPLOAD, 5, 200))


def test_reject_summary_mismatch(
    monkeypatch: pytest.MonkeyPatch, valid_response: dict[str, bytes]
) -> None:
    summary = json.loads(valid_response["summary.json"])
    summary["row_count"] = 99
    valid_response["summary.json"] = json.dumps(summary).encode()
    monkeypatch.setattr(
        batch, "post", lambda *args, **kwargs: make_archive(valid_response)
    )
    with pytest.raises(RuntimeError, match="do not match"):
        batch.score_batch(*batch.make_batch_csv(UPLOAD, 5, 200))


def test_reject_incorrect_customer_ids(
    monkeypatch: pytest.MonkeyPatch, valid_response: dict[str, bytes]
) -> None:
    monkeypatch.setattr(
        batch, "post", lambda *args, **kwargs: make_archive(valid_response)
    )
    payload, ids = batch.make_batch_csv(UPLOAD, 5, 200)
    ids[0] = "another-customer"
    with pytest.raises(RuntimeError, match="do not match"):
        batch.score_batch(payload, ids)


def test_campaign_planner_renders_api_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(batch, "post", lambda *args, **kwargs: b"not a zip")
    dashboard = open_dashboard().run()
    dashboard.radio[0].set_value("Demo customers").run()
    dashboard.button[0].click().run()
    assert not dashboard.exception
    assert "batch ZIP" in dashboard.error[0].value


def test_campaign_planner_renders_valid_api_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = TestClient(create_app())

    def post(path: str, payload: bytes, *, content_type: str, accept: str) -> bytes:
        response = client.post(
            path,
            content=payload,
            headers={"Content-Type": content_type, "Accept": accept},
        )
        response.raise_for_status()
        return response.content

    monkeypatch.setattr(batch, "post", post)
    dashboard = open_dashboard().run()
    dashboard.radio[0].set_value("Demo customers").run()
    dashboard.button[0].click().run()
    assert not dashboard.exception
    assert dashboard.metric[0].value == "4"
    assert dashboard.selectbox[0].options[0] == "customer-001"
