"""T59: export the registered champion into a folder the Docker image can load.

Run on the machine that holds the MLflow registry. Writes ``artifacts/champion/``
(git-ignored):

- ``model/``: the registered model's MLflow ``pyfunc`` files
  (``models:/netlift-criteo-conversion-champion@champion`` by default);
- ``decile_table.json``: decile edges and within-arm bootstrap intervals from the
  champion's validation scores (T55, ADR 0009);
- ``manifest.json``: registry name, version and run ID, the model's feature columns,
  the abstention threshold, the validation metrics, and the SHA-256 of every file;
- ``LICENSE-MODEL.md``: the model is adapted material of the Criteo Uplift Prediction
  Dataset v2.1, so it is shared under CC BY-NC-SA 4.0, with the dataset's citation.

The folder holds no data rows, scores or outcomes. MLflow saves the model's input
example (five validation rows) inside the model folder, so the export deletes
``input_example.json`` and ``serving_input_example.json`` and their entry in
``MLmodel``; the signature keeps only the column names and types.

``--zip`` also writes ``artifacts/netlift-champion.zip`` (with ``champion/`` at its
root, so unpacking it into ``artifacts`` recreates the folder) and its SHA-256.

The ``@champion`` alias is resolved once to a version, and that exact version is
exported (``models:/<name>/<version>``), so an alias moved during the export cannot mix
two versions. The validation scores and outcomes come from the champion refit
(``data/processed/t57-champion/``), and the export refuses them unless their SHA-256
match the files logged in that version's run: a decile table fitted on another
version's scores would give the served model the wrong intervals and verdicts. The locked test split is not read. The image
copies the folder and sets ``NETLIFT_MODEL_DIR`` to it; no MLflow server is needed.

Example:
    python scripts/export_champion.py
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from netlift.decision.config import CONFIG_PATH, load_decision_settings
from netlift.decision.deciles import fit_decile_table
from netlift.utils.errors import ContractError
from netlift.utils.tracking import file_sha256, git_commit, git_dirty

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
REGISTERED_MODEL_NAME = "netlift-criteo-conversion-champion"
ALIAS = "champion"
CHAMPION_DATA = ROOT / "data" / "processed" / "t57-champion"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Read the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--name", default=REGISTERED_MODEL_NAME)
    parser.add_argument("--alias", default=ALIAS)
    parser.add_argument(
        "--scores", type=Path, default=CHAMPION_DATA / "validation_scores.parquet"
    )
    parser.add_argument(
        "--outcomes", type=Path, default=CHAMPION_DATA / "validation_outcomes.parquet"
    )
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument(
        "--metrics",
        type=Path,
        default=None,
        help="Optional champion-challenger table JSON; the champion's rows become "
        "the /model metrics.",
    )
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts" / "champion")
    parser.add_argument(
        "--zip",
        action="store_true",
        help="Also write <out's parent>/netlift-champion.zip and its SHA-256.",
    )
    return parser.parse_args(argv)


INPUT_EXAMPLE_FILES = ("input_example.json", "serving_input_example.json")
MODEL_LICENSE = """# Licence of the NetLift champion model

The champion model (`model/`) and its decile table (`decile_table.json`) were trained
and computed on the **Criteo Uplift Prediction Dataset v2.1** (13,979,592 rows), which
Criteo releases under the Creative Commons Attribution-NonCommercial-ShareAlike 4.0
International licence (CC BY-NC-SA 4.0):
https://ailab.criteo.com/criteo-uplift-prediction-dataset/

A model trained on the dataset may count as adapted material. This folder is therefore
shared under **CC BY-NC-SA 4.0, for non-commercial use only**:
https://creativecommons.org/licenses/by-nc-sa/4.0/

It contains no data rows, scores or outcomes: the model, aggregate decile counts and
rates, and a manifest. Criteo does not endorse this project.

Cite the dataset as:

Eustache Diemert, Artem Betlei, Christophe Renaudin and Massih-Reza Amini.
"A Large Scale Benchmark for Uplift Modeling". Proceedings of the AdKDD and TargetAd
Workshop, KDD, London, United Kingdom, 2018. ACM.
"""


def strip_input_example(model_dir: Path) -> list[str]:
    """Delete the saved input example (real rows) and its MLmodel entry."""
    removed = []
    for name in INPUT_EXAMPLE_FILES:
        path = model_dir / name
        if path.exists():
            path.unlink()
            removed.append(name)
    mlmodel = model_dir / "MLmodel"
    data = yaml.safe_load(mlmodel.read_text(encoding="utf-8"))
    if data.pop("saved_input_example_info", None) is not None:
        removed.append("MLmodel: saved_input_example_info")
        mlmodel.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return removed


def write_zip(folder: Path) -> Path:
    """Zip the folder with its own name at the root, and write the SHA-256 beside it."""
    target = folder.parent / "netlift-champion.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                archive.write(path, Path(folder.name) / path.relative_to(folder))
    digest = file_sha256(target)
    (folder.parent / "netlift-champion.zip.sha256").write_text(
        f"{digest}  netlift-champion.zip\n", encoding="utf-8"
    )
    return target


def champion_metrics(
    path: Path | None, model: str, scores: Path, outcomes: Path
) -> list[dict[str, Any]]:
    """The champion's validation metrics from a champion-challenger table JSON.

    The table must record the SHA-256 of the champion's score file and of the
    outcomes file it was computed from, and both must match the files of the
    exported version; otherwise ``/model/info`` would show another version's metrics.
    """
    if path is None:
        return []
    table = json.loads(path.read_text(encoding="utf-8"))
    inputs = table.get("inputs") or {}
    for key, local in ((model, scores), ("outcomes", outcomes)):
        recorded = (inputs.get(key) or {}).get("sha256")
        if not recorded:
            raise ContractError(
                f"{path} records no SHA-256 for its {key} input, so its metrics "
                "cannot be traced to the exported version; rerun the table."
            )
        if recorded != file_sha256(local):
            raise ContractError(
                f"{path} was computed from another {key} file (SHA-256 {recorded}, "
                f"the exported version's {local.name} is {file_sha256(local)}); "
                "its metrics belong to another model version."
            )
    rows = table["metrics"].get(model, {})
    return [
        {
            "name": name,
            "value": row["value"],
            "ci_95": [row["ci_low"], row["ci_high"]],
            "status": "available",
        }
        for name, row in rows.items()
    ]


def check_run_artifacts(client: Any, run_id: str, files: dict[str, Path]) -> None:
    """Refuse local files that are not byte-identical to the ones logged in ``run_id``."""
    import mlflow

    logged = {item.path for item in client.list_artifacts(run_id)}
    with tempfile.TemporaryDirectory() as folder:
        for name, path in files.items():
            if name not in logged:
                raise ContractError(
                    f"Run {run_id} has no {name} artifact, so {path} cannot be traced "
                    "to the exported model version."
                )
            copy = mlflow.artifacts.download_artifacts(
                run_id=run_id, artifact_path=name, dst_path=folder
            )
            if file_sha256(Path(copy)) != file_sha256(path):
                raise ContractError(
                    f"{path} is not the {name} logged in run {run_id}, the run of the "
                    "exported model version; refit or pass that version's files."
                )


def main(argv: list[str] | None = None) -> None:
    """Download the registered model, fit the decile table and write the manifest."""
    import mlflow
    from mlflow.models import get_model_info

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    args = parse_args(argv)
    settings = load_decision_settings(args.config)
    client = mlflow.MlflowClient()
    version = client.get_model_version_by_alias(args.name, args.alias)
    if not version.run_id:
        raise ContractError(f"{args.name} version {version.version} has no run ID.")
    uri = f"models:/{args.name}/{version.version}"
    logger.info(
        "@%s resolves to version %s (run %s)",
        args.alias,
        version.version,
        version.run_id,
    )
    check_run_artifacts(
        client,
        version.run_id,
        {
            "validation_scores.parquet": args.scores,
            "validation_outcomes.parquet": args.outcomes,
        },
    )
    family = version.tags.get("family", "uplift_forest")
    metrics = champion_metrics(args.metrics, family, args.scores, args.outcomes)
    info = get_model_info(uri)
    if info.signature is None:
        raise ContractError(
            f"{uri} has no signature, so its feature columns are unknown."
        )
    columns = list(info.signature.inputs.input_names())

    if args.out.exists():
        shutil.rmtree(args.out)
    args.out.mkdir(parents=True)
    mlflow.artifacts.download_artifacts(
        artifact_uri=uri, dst_path=str(args.out / "model")
    )
    removed = strip_input_example(args.out / "model")
    logger.info("removed the saved input example: %s", removed or "none was saved")
    (args.out / "LICENSE-MODEL.md").write_text(MODEL_LICENSE, encoding="utf-8")

    scores = pd.read_parquet(args.scores)
    outcomes = pd.read_parquet(args.outcomes)
    joined = scores.merge(outcomes, on="row_id", how="inner", validate="one_to_one")
    if len(joined) != len(scores) or len(joined) != len(outcomes):
        raise ContractError("Scores and outcomes must cover the same validation rows.")
    table = fit_decile_table(joined["score"], joined["y"], joined["t"], settings)
    (args.out / "decile_table.json").write_text(
        json.dumps(table.to_dict(), indent=2) + "\n", encoding="utf-8"
    )

    files = {
        str(path.relative_to(args.out)).replace("\\", "/"): file_sha256(path)
        for path in sorted(args.out.rglob("*"))
        if path.is_file()
    }
    manifest = {
        "registered_model": args.name,
        "alias": args.alias,
        "version": str(version.version),
        "run_id": version.run_id,
        "model_version": f"{args.name}/{version.version}",
        "family": family,
        "training_date": pd.Timestamp(version.creation_timestamp, unit="ms")
        .date()
        .isoformat(),
        "search_report_sha256": version.tags.get("search_report_sha256"),
        "model_git_commit": version.tags.get("git_commit"),
        "feature_columns": columns,
        "min_control_events_per_decile": settings.min_control_events_per_decile,
        "decile_split": table.split_name,
        "decile_source_run_id": version.run_id,
        "validation_scores_sha256": file_sha256(args.scores),
        "validation_outcomes_sha256": file_sha256(args.outcomes),
        "metrics": metrics,
        "exported_by_commit": git_commit(),
        "exported_from_dirty_tree": git_dirty(),
        "test_split_opened": False,
        "licence": "CC BY-NC-SA 4.0 (adapted from the Criteo Uplift Prediction Dataset v2.1)",
        "contains_data_rows": False,
        "files_sha256": files,
    }
    (args.out / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    for row in table.rows:
        logger.info(
            "decile %d: uplift %.6f [%.6f, %.6f], control events %d",
            row.decile,
            row.uplift,
            row.ci_low,
            row.ci_high,
            row.control_events,
        )
    logger.info("exported %s version %s to %s", args.name, version.version, args.out)
    if args.zip:
        target = write_zip(args.out)
        logger.info("zip: %s, SHA-256 %s", target, file_sha256(target))


if __name__ == "__main__":
    main()
