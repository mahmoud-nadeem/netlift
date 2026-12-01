"""End-to-end test of scripts/export_champion.py on a temporary MLflow registry."""

from __future__ import annotations

import importlib.util
import json
import zipfile
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pandas as pd
import pytest

from netlift.api.champion_service import ChampionNetLiftService
from netlift.api.models import ScoreRequest
from netlift.utils.tracking import file_sha256

ROOT = Path(__file__).resolve().parents[1]
N = 20_000


def load_script() -> ModuleType:
    """Import scripts/export_champion.py as a module."""
    path = ROOT / "scripts" / "export_champion.py"
    spec = importlib.util.spec_from_file_location("export_champion", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """MLflow pointed at a temporary sqlite registry; the tracking URI is restored after."""
    import mlflow

    original = mlflow.get_tracking_uri()
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}")
    mlflow.set_tracking_uri(f"sqlite:///{tmp_path / 'mlflow.db'}")
    mlflow.set_experiment("export-test")
    try:
        yield mlflow
    finally:
        mlflow.set_tracking_uri(original)


def register(
    tmp_path: Path, mlflow: Any, seed: int, *, log_scores: bool = True
) -> tuple[Any, Path]:
    """Register one version whose run logs its own validation scores and outcomes."""
    import mlflow.pyfunc

    class Half(mlflow.pyfunc.PythonModel):
        def predict(
            self, context: Any, model_input: pd.DataFrame, params: Any = None
        ) -> np.ndarray:
            return (model_input["f0"] * 0.5).to_numpy()

    folder = tmp_path / f"refit-{seed}"
    folder.mkdir()
    rng = np.random.default_rng(seed)
    score = rng.normal(size=N)
    t = rng.integers(0, 2, N)
    y = (rng.random(N) < 0.1 + 0.1 * t * (score > 1.0)).astype(int)
    row_id = np.arange(N, dtype=np.int64)
    pd.DataFrame({"row_id": row_id, "score": score}).to_parquet(
        folder / "validation_scores.parquet", index=False
    )
    pd.DataFrame({"row_id": row_id[::-1], "y": y[::-1], "t": t[::-1]}).to_parquet(
        folder / "validation_outcomes.parquet", index=False
    )
    with mlflow.start_run():
        if log_scores:
            for name in ("validation_scores.parquet", "validation_outcomes.parquet"):
                mlflow.log_artifact(str(folder / name))
        info = mlflow.pyfunc.log_model(
            name="model",
            python_model=Half(),
            input_example=pd.DataFrame({"f0": [0.1], "f1": [0.2]}),
        )
    version = mlflow.register_model(info.model_uri, "test-champion")
    client = mlflow.MlflowClient()
    client.set_model_version_tag("test-champion", version.version, "family", "forest")
    client.set_registered_model_alias("test-champion", "champion", version.version)
    return version, folder


def export(folder: Path, out: Path, metrics: Path | None = None) -> None:
    """Run the export of @champion with the scores and outcomes in ``folder``."""
    extra = ["--metrics", str(metrics)] if metrics is not None else []
    load_script().main(
        [
            "--name",
            "test-champion",
            "--scores",
            str(folder / "validation_scores.parquet"),
            "--outcomes",
            str(folder / "validation_outcomes.parquet"),
            "--out",
            str(out),
            "--zip",
            *extra,
        ]
    )


def write_report(
    path: Path, folder: Path, qini: float, *, with_outcomes: bool = True
) -> Path:
    """A champion-challenger table JSON computed from the files in ``folder``."""
    inputs = {
        "forest": {
            "path": str(folder / "validation_scores.parquet"),
            "sha256": file_sha256(folder / "validation_scores.parquet"),
        }
    }
    if with_outcomes:
        inputs["outcomes"] = {
            "path": str(folder / "validation_outcomes.parquet"),
            "sha256": file_sha256(folder / "validation_outcomes.parquet"),
        }
    row = {"value": qini, "ci_low": qini - 0.01, "ci_high": qini + 0.01}
    path.write_text(
        json.dumps({"metrics": {"forest": {"qini": row}}, "inputs": inputs}),
        encoding="utf-8",
    )
    return path


def test_the_registered_champion_exports_and_scores(
    tmp_path: Path, registry: Any
) -> None:
    version, folder = register(tmp_path, registry, 0)
    out = tmp_path / "champion"
    export(folder, out)
    n = N

    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["feature_columns"] == ["f0", "f1"]
    assert manifest["model_version"] == f"test-champion/{version.version}"
    assert manifest["decile_source_run_id"] == version.run_id
    assert manifest["family"] == "forest"
    assert manifest["test_split_opened"] is False
    assert manifest["contains_data_rows"] is False
    # MLflow saved the input example (rows of data); the export must remove it.
    for name in ("input_example.json", "serving_input_example.json"):
        assert not (out / "model" / name).exists()
    mlmodel = (out / "model" / "MLmodel").read_text(encoding="utf-8")
    assert "saved_input_example_info" not in mlmodel
    assert "signature" in mlmodel
    licence = (out / "LICENSE-MODEL.md").read_text(encoding="utf-8")
    assert "CC BY-NC-SA 4.0" in licence and "A Large Scale Benchmark" in licence
    archive_path = out.parent / "netlift-champion.zip"
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
    assert all(name.startswith("champion/") for name in names)
    assert "champion/manifest.json" in names
    assert not any("input_example" in name for name in names)
    recorded = (out.parent / "netlift-champion.zip.sha256").read_text(encoding="utf-8")
    assert recorded.split()[0] == file_sha256(archive_path)
    for name, digest in manifest["files_sha256"].items():
        assert file_sha256(out / name) == digest
    table = json.loads((out / "decile_table.json").read_text(encoding="utf-8"))
    assert sum(row["rows"] for row in table["rows"]) == n

    service = ChampionNetLiftService.from_bundle(out)
    request = ScoreRequest(
        customer_id="c_1",
        features={"f0": 10.0, "f1": 0.0},
        contact_cost=0.1,
        conversion_margin=50.0,
    )
    response = service.score(request)
    assert response.uplift_score == pytest.approx(5.0)
    assert response.decile == 1


def test_scores_from_an_older_version_are_refused(
    tmp_path: Path, registry: Any
) -> None:
    """Regression (#131 review): @champion on version 2, scores from version 1."""
    from netlift.utils.errors import ContractError

    _, old = register(tmp_path, registry, 0)
    newer, new = register(tmp_path, registry, 1)
    assert str(newer.version) == "2"
    with pytest.raises(ContractError, match="not the validation_scores.parquet logged"):
        export(old, tmp_path / "stale")
    export(new, tmp_path / "champion")
    manifest = json.loads(
        (tmp_path / "champion" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["version"] == "2"
    assert manifest["decile_source_run_id"] == newer.run_id


def test_a_run_without_its_validation_scores_is_refused(
    tmp_path: Path, registry: Any
) -> None:
    from netlift.utils.errors import ContractError

    _, folder = register(tmp_path, registry, 0, log_scores=False)
    with pytest.raises(ContractError, match="has no validation_scores.parquet"):
        export(folder, tmp_path / "champion")


def test_a_report_from_an_older_version_is_refused(
    tmp_path: Path, registry: Any
) -> None:
    """Regression (#131, second review): v2 exported with v1's table report."""
    from netlift.utils.errors import ContractError

    _, old = register(tmp_path, registry, 0)
    _, new = register(tmp_path, registry, 1)
    stale = write_report(tmp_path / "v1-table.json", old, 0.111)
    with pytest.raises(ContractError, match="belong to another model version"):
        export(new, tmp_path / "champion", stale)
    assert not (tmp_path / "champion").exists()
    current = write_report(tmp_path / "v2-table.json", new, 0.222)
    export(new, tmp_path / "champion", current)
    manifest = json.loads(
        (tmp_path / "champion" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["metrics"][0]["value"] == pytest.approx(0.222)


def test_a_report_without_the_outcomes_fingerprint_is_refused(
    tmp_path: Path, registry: Any
) -> None:
    from netlift.utils.errors import ContractError

    _, folder = register(tmp_path, registry, 0)
    report = write_report(tmp_path / "table.json", folder, 0.1, with_outcomes=False)
    with pytest.raises(ContractError, match="no SHA-256 for its outcomes input"):
        export(folder, tmp_path / "champion", report)
