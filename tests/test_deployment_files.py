"""Checks on the Docker deployment files (T59): they start what exists and leak nothing."""

from __future__ import annotations

import importlib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def compose() -> dict[str, object]:
    """The parsed docker-compose.yml."""
    data: dict[str, object] = yaml.safe_load(
        (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    )
    return data


def test_the_image_starts_the_api_module_that_exists() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert 'CMD ["uvicorn", "netlift.api.app:app"' in dockerfile
    module = importlib.import_module("netlift.api.app")
    assert hasattr(module, "app")


def test_the_champion_is_mounted_read_only_and_switched_on_explicitly() -> None:
    api = compose()["services"]["api"]  # type: ignore[index]
    assert "./artifacts/champion:/app/champion:ro" in api["volumes"]
    assert (
        api["environment"]["NETLIFT_MODEL_DIR"] == "${NETLIFT_CHAMPION:+/app/champion}"
    )


def test_the_dashboard_starts_with_the_api() -> None:
    """The dashboard has no profile, so "docker compose up" starts it with the API."""
    dashboard = compose()["services"]["dashboard"]  # type: ignore[index]
    assert "profiles" not in dashboard
    assert dashboard["depends_on"]["api"]["condition"] == "service_healthy"
    assert dashboard["environment"]["NETLIFT_API_URL"] == "http://api:8000"


def test_data_secrets_and_tracking_stores_never_enter_the_image() -> None:
    ignored = set((ROOT / ".dockerignore").read_text(encoding="utf-8").split())
    for entry in (".env", "data", "mlflow.db", "mlruns", ".venv", "artifacts"):
        assert entry in ignored
