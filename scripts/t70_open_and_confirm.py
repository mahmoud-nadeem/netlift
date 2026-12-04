"""T70: open the locked test split once and confirm the champion (procedure: #136).

Commands:

- ``preflight``: the programmatic pre-conditions, printed as a pass/fail list;
- ``freeze``: writes ``reports/t70/freeze.json`` (commit the record, then tag ``t70-freeze``);
- ``rehearse``: the whole evaluation on the **validation** split with the same code, no
  marker and no opening. It must reproduce #135's K1 exactly;
- ``open``: the one real opening. It stops at the first failure.

``open`` follows the procedure's steps in order:

1. read-only checks (clean tree, HEAD tagged ``t70-freeze``, freeze record matches,
   marker absent locally and on ``origin/main``);
2. load everything that can fail before burning anything: the champion from the
   registry, the response model from its checked bundle, and the T- and X-learner
   refitted with their recorded parameters, each verified by reproducing its saved
   validation scores exactly;
3. acquire the marker (the burn point, ``netlift.evaluation.lock_marker``);
4. open the split with a reason;
5. score outcome-blind: every model sees the feature matrix ``X`` only; the scores, ``y``
   and ``t`` are written to ``test-inputs.npz`` with its SHA-256 before any metric;
6. evaluate from that file only: K1, K2, K3, the champion against every challenger, and
   K1's sensitivity (other k, the X-learner);
7. write the results write-once.

K4 (the negative control) runs here only once #119 provides its module; until then the
result says "pending #119". Committing the results and the witness sign-off are manual.

Examples:
    python scripts/t70_open_and_confirm.py preflight
    python scripts/t70_open_and_confirm.py rehearse
    python scripts/t70_open_and_confirm.py open --reason "T70 champion confirmation, #82" \\
        --operator Ali --witness Mahmoud
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import logging
import math
import os
import subprocess
import sys
import zipfile
from collections.abc import Callable, Mapping
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd
import yaml

from netlift.data.contracts import FeatureMatrix, validate_features
from netlift.evaluation.contracts import MetricResult, paired_difference
from netlift.evaluation.lock_marker import MARKER_PATH, acquire, marker_on_remote
from netlift.evaluation.metrics import auuc, qini_coefficient, uplift_at_k
from netlift.utils.errors import ContractError
from netlift.utils.tracking import file_sha256, seed_everything

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "t70.yaml"
OUT = ROOT / "reports" / "t70"
PROCESSED = ROOT / "data" / "processed"
RESPONSE_BUNDLE = PROCESSED / "criteo-conversion-log_loss.zip"
K1_INPUTS = PROCESSED / "t57-k1"
FREEZE_TAG = "t70-freeze"
FloatArray = npt.NDArray[np.float64]
Scorer = Callable[[pd.DataFrame], FloatArray]


def load_config(path: Path = CONFIG) -> dict[str, Any]:
    """The T70 settings."""
    return dict(yaml.safe_load(path.read_text(encoding="utf-8")))


def sha256_bytes(data: bytes) -> str:
    """SHA-256 of bytes."""
    return hashlib.sha256(data).hexdigest()


def row_ids_sha256(row_ids: npt.ArrayLike) -> str:
    """SHA-256 of the ordered row ids as int64."""
    return sha256_bytes(np.ascontiguousarray(row_ids, dtype=np.int64).tobytes())


def git(*args: str) -> str:
    """Run git in the repository and return its output."""
    result = subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise ContractError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


# ---------------------------------------------------------------- models (step 2)


def float_frame(X: pd.DataFrame, dtypes: Mapping[str, Any]) -> pd.DataFrame:
    """Cast the features to a model signature's dtypes (the champion's are float32)."""
    return X.astype(dict(dtypes)) if dtypes else X


def champion_scorer(config: Mapping[str, Any]) -> Scorer:
    """The registered champion, checked against the frozen version and run."""
    import mlflow
    import mlflow.pyfunc

    spec = config["models"]["champion"]
    client = mlflow.MlflowClient()
    version = client.get_model_version(spec["registered_name"], str(spec["version"]))
    if version.run_id != spec["run_id"]:
        raise ContractError(
            f"{spec['registered_name']} v{spec['version']} comes from run "
            f"{version.run_id}, not the frozen {spec['run_id']}."
        )
    model = mlflow.pyfunc.load_model(
        f"models:/{spec['registered_name']}/{spec['version']}"
    )
    schema = model.metadata.get_input_schema()
    dtypes = {
        s.name: s.type.to_numpy()
        for s in (schema.inputs if schema is not None else [])
        if s.name is not None and hasattr(s.type, "to_numpy")
    }

    def score(X: pd.DataFrame) -> FloatArray:
        return np.asarray(model.predict(float_frame(X, dtypes)), dtype=np.float64)

    return score


def refitted_scorer(
    config: Mapping[str, Any], role: str, train: FeatureMatrix
) -> tuple[Scorer, str]:
    """Refit a K1 learner with its recorded parameters; return it and its family."""
    from netlift.models.k1_refit import choose_k1_models, read_search_report
    from netlift.models.uplift_search import fit_model

    report_path = ROOT / config["search_report"]
    if file_sha256(report_path) != config["search_report_sha256"]:
        raise ContractError(f"{report_path} is not the frozen search report.")
    report = read_search_report(report_path)
    choice = choose_k1_models(report)
    family = config["models"][role]["family"]
    searched = next(
        m for m in (choice.primary, choice.sensitivity) if m.family == family
    )
    # The K1 refit ran inside start_run(seed=...), which seeds globally: do the same.
    seed_everything(choice.seed)
    model = fit_model(
        searched.family,
        searched.params,
        train.X,
        train.t,
        train.y,
        seed=choice.seed,
    )
    return (lambda X: np.asarray(model.predict_uplift(X), dtype=np.float64)), family


def response_scorer(config: Mapping[str, Any]) -> tuple[Scorer, pd.DataFrame]:
    """The tuned response model from its checked bundle, and its saved validation scores."""
    import joblib

    if file_sha256(RESPONSE_BUNDLE) != config["models"]["response"]["bundle_sha256"]:
        raise ContractError(f"{RESPONSE_BUNDLE} is not the frozen response bundle.")
    with zipfile.ZipFile(RESPONSE_BUNDLE) as archive:
        names = {Path(n).name: n for n in archive.namelist()}
        model = joblib.load(io.BytesIO(archive.read(names["response_model.joblib"])))
        saved = pd.read_csv(
            io.BytesIO(archive.read(names["validation_scores.csv"])),
            float_precision="round_trip",
        )

    def score(X: pd.DataFrame) -> FloatArray:
        return np.asarray(model.predict_proba(X)[:, 1], dtype=np.float64)

    return score, saved


def reproduces(
    scorer: Scorer, validation: FeatureMatrix, saved: pd.DataFrame, label: str
) -> None:
    """Refuse a model that does not reproduce its saved validation scores exactly."""
    expected = saved.set_index("row_id")["score"].reindex(validation.row_id)
    if expected.isna().any():
        raise ContractError(
            f"{label}: the saved scores do not cover the validation rows."
        )
    got = scorer(validation.X)
    if not np.array_equal(got, expected.to_numpy(dtype=np.float64)):
        gap = float(np.max(np.abs(got - expected.to_numpy(dtype=np.float64))))
        raise ContractError(
            f"{label} does not reproduce its saved validation scores (max gap {gap}); "
            "the frozen model cannot be trusted, so nothing is opened."
        )
    logger.info("%s reproduces its saved validation scores exactly", label)


def load_models(
    config: Mapping[str, Any], train: FeatureMatrix, validation: FeatureMatrix
) -> dict[str, Scorer]:
    """Every frozen model, each verified on validation before anything is opened."""
    scorers: dict[str, Scorer] = {"uplift_forest": champion_scorer(config)}
    for role in ("k1_uplift", "k1_sensitivity"):
        scorer, family = refitted_scorer(config, role, train)
        saved_path = K1_INPUTS / family / "validation_scores.parquet"
        expected_sha = config["models"][role]["validation_scores_sha256"]
        if file_sha256(saved_path) != expected_sha:
            raise ContractError(f"{saved_path} is not the frozen K1 input.")
        reproduces(scorer, validation, pd.read_parquet(saved_path), family)
        scorers[family] = scorer
    response, saved = response_scorer(config)
    reproduces(response, validation, saved, "response_model")
    scorers["response_model"] = response
    return scorers


# ---------------------------------------------------------- scoring (step 5)


def score_outcome_blind(
    scorers: Mapping[str, Scorer], matrix: FeatureMatrix
) -> dict[str, FloatArray]:
    """Every model scores the features only; outcomes never reach a scorer."""
    X = matrix.X
    validate_features(X)
    scores = {}
    for name, scorer in scorers.items():
        values = scorer(X.copy())
        if values.shape != (matrix.n_rows,) or not np.isfinite(values).all():
            raise ContractError(f"{name} must return one finite score per row.")
        scores[name] = values
    return scores


def write_inputs(
    path: Path, matrix: FeatureMatrix, scores: Mapping[str, FloatArray]
) -> str:
    """Persist row ids, t, y and every score before any metric; return the SHA-256."""
    arrays: dict[str, npt.NDArray[Any]] = {
        "row_id": matrix.row_id,
        "t": matrix.t,
        "y": matrix.y,
        "split": np.array(matrix.meta.split_name),
    }
    arrays.update({f"score__{name}": values for name, values in scores.items()})
    with path.open("wb") as handle:
        np.savez(handle, **arrays)  # type: ignore[arg-type]
    return file_sha256(path)


# ------------------------------------------------------- evaluation (step 6)


def evaluate(inputs: Path, config: Mapping[str, Any]) -> dict[str, Any]:
    """K1, K2, K3 and the champion against every challenger, from the inputs file only."""
    data = np.load(inputs)
    y, t, row_id = data["y"], data["t"], data["row_id"]
    split = str(data["split"])
    scores = {
        k.removeprefix("score__"): data[k]
        for k in data.files
        if k.startswith("score__")
    }
    boot = config["bootstrap"]
    common = {
        "n_resamples": int(boot["n_resamples"]),
        "confidence_level": float(boot["confidence_level"]),
        "seed": int(boot["seed"]),
        "split_name": split,
        "row_ids": row_id,
        "dataset": config["dataset"],
    }
    strategy = config["k1"]["strategy"]

    def at_k(model: str, k: float) -> MetricResult:
        return uplift_at_k(y, scores[model], t, k=k, strategy=strategy, **common)

    def k1(uplift_model: str, k: float) -> dict[str, Any]:
        contacts = int(len(y) * k)
        uplift, response = at_k(uplift_model, k), at_k("response_model", k)
        scaled = k1_conversions(uplift, response, contacts)
        difference = scaled["difference"]
        verdict = (
            "UPLIFT_BETTER"
            if difference["ci"][0] > 0
            else "RESPONSE_BETTER"
            if difference["ci"][1] < 0
            else "INCONCLUSIVE"
        )
        return {
            "uplift_model": uplift_model,
            "k": k,
            "contacts": contacts,
            **scaled,
            "verdict": verdict,
            "q": {"value": uplift.value, "ci": [uplift.ci_low, uplift.ci_high]},
            "resample_fingerprint": uplift.resample_fingerprint,
            "evaluation_fingerprint": uplift.evaluation_fingerprint,
        }

    primary_k = float(config["k1"]["primary_k"])
    k1_family = config["models"]["k1_uplift"]["family"]
    k1_primary = k1(k1_family, primary_k)
    qini = {m: qini_coefficient(y, s, t, **common) for m, s in scores.items()}
    champion_auuc = auuc(y, scores["uplift_forest"], t, **common)
    return {
        "split": split,
        "rows": len(y),
        "settings": {**boot, "strategy": strategy, "ties": "fractional"},
        "K1": k1_primary,
        "K2": {
            "qini": asdict_light(qini["uplift_forest"]),
            "auuc": asdict_light(champion_auuc),
            "met": qini["uplift_forest"].ci_low > 0 and champion_auuc.ci_low > 0,
        },
        "K3_break_even_q": k1_primary["q"],
        "K4": "pending #119 (the negative control module is not on this branch)",
        "champion_vs_challengers_qini": {
            m: asdict_light(paired_difference(qini[m], qini["uplift_forest"]))
            for m in qini
            if m != "uplift_forest"
        },
        "qini": {m: asdict_light(r) for m, r in qini.items()},
        "sensitivity": {
            "other_k": [k1(k1_family, float(k)) for k in config["k1"]["sensitivity_k"]],
            "other_learner": k1(
                config["models"]["k1_sensitivity"]["family"], primary_k
            ),
        },
    }


def as_conversions(rate: MetricResult, contacts: int) -> MetricResult:
    """An uplift@k rate result turned into incremental conversions, resample by resample.

    Each resample's rate is multiplied by the contacts first, and the interval is read
    from those counts, as #135/#140 compute K1. Scaling the interval afterwards gives
    the same numbers only up to floating-point rounding.
    """
    counts = np.asarray(rate.resamples, dtype=np.float64) * contacts
    tail = (1.0 - rate.confidence_level) / 2.0 * 100.0
    low, high = np.percentile(counts, [tail, 100.0 - tail])
    return replace(
        rate,
        value=rate.value * contacts,
        ci_low=float(low),
        ci_high=float(high),
        resamples=tuple(float(c) for c in counts),
    )


def k1_conversions(
    uplift: MetricResult, response: MetricResult, contacts: int
) -> dict[str, dict[str, Any]]:
    """K1 in incremental conversions: each policy, and uplift minus response, as #140.

    The difference is taken between the two policies' conversion counts on the same
    resamples (``paired_difference``), not between their rates.
    """
    uplift_n, response_n = (
        as_conversions(uplift, contacts),
        as_conversions(response, contacts),
    )
    difference = paired_difference(uplift_n, response_n)
    return {
        name: {"value": r.value, "ci": [r.ci_low, r.ci_high]}
        for name, r in (
            ("uplift", uplift_n),
            ("response", response_n),
            ("difference", difference),
        )
    }


BOUND_RELATIVE_TOLERANCE = 1e-9


def rehearsal_check(
    k1: Mapping[str, Any],
    expected: Mapping[str, Any],
    rel_tol: float = BOUND_RELATIVE_TOLERANCE,
) -> dict[str, bool]:
    """Whether the rehearsal reproduces #135's K1: each comparison, and ``all``.

    Point values and both fingerprints must be exact. Interval bounds may differ by a
    relative 1e-9: the same resamples on another machine moved a bound by 9e-13
    (summation order), while different resamples move it by about one conversion
    (relative ~1e-2), which this still catches.
    """
    checks: dict[str, bool] = {}
    for part in ("uplift", "response", "difference"):
        checks[f"{part}_value"] = k1[part]["value"] == expected[part]["value"]
        checks[f"{part}_ci"] = all(
            math.isclose(got, want, rel_tol=rel_tol, abs_tol=0.0)
            for got, want in zip(k1[part]["ci"], expected[part]["ci"], strict=True)
        )
    for fingerprint in ("resample_fingerprint", "evaluation_fingerprint"):
        checks[fingerprint] = k1[fingerprint] == expected[fingerprint]
    checks["all"] = all(checks.values())
    return checks


def asdict_light(result: MetricResult) -> dict[str, Any]:
    """A MetricResult without its per-resample values."""
    data = asdict(result)
    data.pop("resamples", None)
    return data


def write_once(path: Path, text: str) -> None:
    """Write a result file that must not already exist."""
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(text)


# ------------------------------------------------------------ the commands


def preflight(config: Mapping[str, Any]) -> list[tuple[str, bool, str]]:
    """The programmatic pre-conditions of the procedure, each with a short reason."""
    checks: list[tuple[str, bool, str]] = []
    status = git("status", "--porcelain")
    checks.append(("working tree clean", not status, status[:200] or "clean"))
    tags = git("tag", "--points-at", "HEAD").split()
    checks.append(
        (f"HEAD tagged {FREEZE_TAG}", FREEZE_TAG in tags, " ".join(tags) or "none")
    )
    marker = ROOT / MARKER_PATH
    checks.append(("marker absent locally", not marker.exists(), str(marker)))
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", MARKER_PATH.as_posix()],
        cwd=ROOT,
        check=False,
    )
    checks.append(
        ("marker path is not git-ignored", ignored.returncode != 0, "check-ignore")
    )
    on_remote = marker_on_remote(ROOT)
    checks.append(
        ("marker absent on origin/main", not on_remote, "checked after git fetch")
    )
    for label, path in (
        (
            "#135 merged (K1 protocol, ADR 0008)",
            "docs/decisions/0008-k1-comparison-protocol.md",
        ),
        (
            "#136 merged (this procedure)",
            "docs/decisions/0010-t70-locked-split-procedure.md",
        ),
        ("#119 merged (negative control)", "scripts/run_negative_control.py"),
    ):
        checks.append((label, (ROOT / path).exists(), path))
    freeze = OUT / "freeze.json"
    checks.append(("freeze record present", freeze.exists(), str(freeze)))
    if freeze.exists():
        recorded = json.loads(freeze.read_text(encoding="utf-8"))
        same = recorded.get("config_sha256") == file_sha256(CONFIG)
        checks.append(("freeze record matches config/t70.yaml", same, "config_sha256"))
    inputs: list[tuple[str, Path, str]] = [
        (
            "response bundle",
            RESPONSE_BUNDLE,
            config["models"]["response"]["bundle_sha256"],
        ),
        (
            "search report",
            ROOT / config["search_report"],
            config["search_report_sha256"],
        ),
    ]
    for name, file, expected in inputs:
        ok = file.exists() and file_sha256(file) == expected
        checks.append((f"{name} matches its SHA-256", ok, str(file)))
    return checks


def freeze_record(
    config: Mapping[str, Any], test_row_ids: npt.ArrayLike
) -> dict[str, Any]:
    """What the freeze tag pins: code, settings, models and the test rows' identity."""
    ids = np.asarray(test_row_ids)
    return {
        "git_commit": git("rev-parse", "HEAD"),
        "config_sha256": file_sha256(CONFIG),
        "requirements_sha256": file_sha256(ROOT / "requirements.txt"),
        "config_files_sha256": {
            p.name: file_sha256(p) for p in sorted((ROOT / "config").glob("*.yaml"))
        },
        "models": config["models"],
        "k1": config["k1"],
        "bootstrap": config["bootstrap"],
        "test_row_ids_sha256": row_ids_sha256(ids),
        "test_rows": int(ids.size),
    }


def run(command: str, args: argparse.Namespace) -> int:
    """Carry out one command."""
    from netlift.data.pipeline import load_splits

    config = load_config()
    if command == "preflight":
        checks = preflight(config)
        for label, ok, note in checks:
            print(f"{'PASS' if ok else 'FAIL'}  {label}  ({note})")
        return 0 if all(ok for _, ok, _ in checks) else 1

    splits = load_splits(config["dataset"], target=config["target"])
    if command == "freeze":
        OUT.mkdir(parents=True, exist_ok=True)
        record = freeze_record(config, splits.test.row_ids)
        (OUT / "freeze.json").write_text(
            json.dumps(record, indent=2) + "\n", encoding="utf-8"
        )
        logger.info("wrote %s; commit it, then tag %s", OUT / "freeze.json", FREEZE_TAG)
        return 0

    scorers = load_models(config, splits.train, splits.validation)
    if command == "rehearse":
        out = OUT / "rehearsal"
        out.mkdir(parents=True, exist_ok=True)
        matrix = splits.validation
    else:
        failed = [label for label, ok, _ in preflight(config) if not ok]
        if failed:
            raise ContractError(f"Pre-conditions failed, nothing opened: {failed}")
        freeze = json.loads((OUT / "freeze.json").read_text(encoding="utf-8"))
        if freeze["test_row_ids_sha256"] != row_ids_sha256(splits.test.row_ids):
            raise ContractError(
                "The test rows differ from the freeze record; not opened."
            )
        acquire(
            ROOT / MARKER_PATH,
            {
                "dataset": config["dataset"],
                "seed": int(config["bootstrap"]["seed"]),
                "split": "test",
                "target_views": [config["target"]],
                "row_ids_sha256": freeze["test_row_ids_sha256"],
                "rows": freeze["test_rows"],
                "reason": args.reason,
                "issue": "#82",
                "operator": args.operator,
                "witness": args.witness,
                "freeze_tag": FREEZE_TAG,
                "git_commit": freeze["git_commit"],
            },
        )
        matrix = splits.test.open(args.reason)
        out = OUT
    scores = score_outcome_blind(scorers, matrix)
    inputs = out / f"{matrix.meta.split_name}-inputs.npz"
    if command == "open" and inputs.exists():
        raise ContractError(f"{inputs} exists; the inputs are written once.")
    inputs_sha = write_inputs(inputs, matrix, scores)
    logger.info("wrote %s (SHA-256 %s)", inputs, inputs_sha)
    result = {
        "inputs": inputs.name,
        "inputs_sha256": inputs_sha,
        **evaluate(inputs, config),
    }
    if command == "rehearse":
        result["rehearsal_reproduces_k1"] = rehearsal_check(
            result["K1"], config["rehearsal_expected_k1"]
        )
        (out / "rehearsal-result.json").write_text(
            json.dumps(result, indent=2, default=float) + "\n", encoding="utf-8"
        )
    else:
        write_once(
            OUT / "locked-test-result.json",
            json.dumps(result, indent=2, default=float) + "\n",
        )
    logger.info("K1 (%s): %s", result["split"], result["K1"]["difference"])
    return 0


def main(argv: list[str] | None = None) -> int:
    """Parse the command line and run."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("preflight", "freeze", "rehearse"):
        sub.add_parser(name)
    opening = sub.add_parser("open")
    opening.add_argument("--reason", required=True)
    opening.add_argument("--operator", required=True)
    opening.add_argument("--witness", required=True)
    args = parser.parse_args(argv)
    return run(args.command, args)


if __name__ == "__main__":
    sys.exit(main())
