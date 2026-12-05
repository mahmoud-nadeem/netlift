"""T70: open the locked test split once and confirm the champion (ADR 0010).

Commands:

- ``preflight``: the programmatic pre-conditions, printed as a pass/fail list;
- ``freeze``: writes ``reports/t70/freeze.json`` (commit the record, then tag ``t70-freeze``);
- ``rehearse``: the whole evaluation on the **validation** split with the same code, no
  marker and no opening. It must reproduce #135's K1 exactly; if it does not, it still
  writes its report and exits with status 1;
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
6. evaluate from that file only (ADR 0010, section 5): every model's Qini, AUUC and
   uplift@k at 10%, 20% and 30%, and each challenger minus the champion on each; K1 as pre-registered (T-learner against the
   response model at k = 0.2) with its other k; the X-learner against the response
   model; K3's break-even q; the profit example; and the champion's deciles measured
   on the opened split under the frozen validation edges, next to validation's;
7. write the results write-once.

K4 (the negative control) is not re-run in the pass: it checks the pipeline, not the split.
If #119 is merged before the freeze tag, ``config/t70.yaml`` records its validation result,
``preflight`` refuses to open unless that interval contains zero, and the result points to
#119's report; otherwise the result says K4 is not in the pass (ADR 0010, P7). Committing
the results and the
witness sign-off are manual.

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
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd
import yaml
from scipy.stats import spearmanr

from netlift.data.contracts import FeatureMatrix, validate_features
from netlift.decision.config import load_decision_settings
from netlift.decision.deciles import DecileTable, measure_with_edges
from netlift.decision.profit import ProfitExample, profit_comparison
from netlift.evaluation.contracts import MetricResult, paired_difference
from netlift.evaluation.conversions import k1_conversions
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
CHAMPION = "uplift_forest"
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
    computed: dict[tuple[str, float], MetricResult] = {}

    def at_k(model: str, k: float) -> MetricResult:
        # Each (model, k) is computed once: the response model serves several comparisons.
        if (model, k) not in computed:
            computed[(model, k)] = uplift_at_k(
                y, scores[model], t, k=k, strategy=strategy, **common
            )
        return computed[(model, k)]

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
    other_family = config["models"]["k1_sensitivity"]["family"]
    k1_primary = k1(k1_family, primary_k)
    # ADR 0010, section 5.1: every model's Qini, AUUC and uplift@k at K1's primary and
    # sensitivity k (10%, 20%, 30%), and each challenger minus the champion, paired.
    metrics = all_model_metrics(y, t, scores, common, report_k(config), at_k)
    qini = {m: values["qini"] for m, values in metrics.items()}
    table, min_control_events = decile_table(config)
    example = ProfitExample.from_mapping(config["profit_example"])
    profit = profit_comparison(
        y,
        t,
        scores[CHAMPION],
        table,
        min_control_events,
        example,
        at_k(CHAMPION, example.k),
        at_k("response_model", example.k),
    )
    deciles = measure_with_edges(table, scores[CHAMPION], y, t, split_name=split)
    return {
        "split": split,
        "rows": len(y),
        "settings": {**boot, "strategy": strategy, "ties": "fractional"},
        "K1": k1_primary,
        "K2": {
            "qini": asdict_light(qini[CHAMPION]),
            "auuc": asdict_light(metrics[CHAMPION]["auuc"]),
            "met": qini[CHAMPION].ci_low > 0 and metrics[CHAMPION]["auuc"].ci_low > 0,
        },
        "K3_break_even_q": k1_primary["q"],
        "K4": k4_result(config),
        "x_learner_vs_response": {
            "at_primary_k": k1(other_family, primary_k),
            "qini_difference": asdict_light(
                paired_difference(qini[other_family], qini["response_model"])
            ),
            "spearman_scores": float(
                spearmanr(scores[other_family], scores["response_model"]).statistic
            ),
        },
        "metrics": {m: light_metrics(values) for m, values in metrics.items()},
        "challenger_minus_champion": {
            m: light_metrics(challenger_differences(values, metrics[CHAMPION]))
            for m, values in metrics.items()
            if m != CHAMPION
        },
        "profit_example": {
            "inputs": config["profit_example"],
            **profit,
        },
        "deciles": {
            "verdicts_from": table.split_name,
            "validation_table": table.to_dict()["rows"],
            f"measured_on_{split}": deciles.to_dict()["rows"],
        },
        "sensitivity": {
            "other_k": [k1(k1_family, float(k)) for k in config["k1"]["sensitivity_k"]],
        },
    }


def decile_table(config: Mapping[str, Any]) -> tuple[DecileTable, int]:
    """The champion's frozen validation decile table and the abstention threshold."""
    path = ROOT / config["decile_table"]
    if not path.exists() or file_sha256(path) != config["decile_table_sha256"]:
        raise ContractError(
            f"{path} is not the champion's frozen decile table; unpack the champion-v1 "
            "bundle into artifacts/."
        )
    table = DecileTable.from_dict(json.loads(path.read_text(encoding="utf-8")))
    if table.split_name != "validation":
        raise ContractError("The verdicts must come from the validation decile table.")
    return table, load_decision_settings().min_control_events_per_decile


ModelMetrics = dict[str, Any]


def report_k(config: Mapping[str, Any]) -> list[float]:
    """The uplift@k cut-offs of ADR 0010, section 5.1: K1's primary and sensitivity k."""
    k1 = config["k1"]
    return sorted({float(k1["primary_k"]), *(float(k) for k in k1["sensitivity_k"])})


def k_label(k: float) -> str:
    """The key of one uplift@k cut-off in the result, e.g. ``0.2``."""
    return f"{k:g}"


def all_model_metrics(
    y: npt.NDArray[Any],
    t: npt.NDArray[Any],
    scores: Mapping[str, FloatArray],
    common: Mapping[str, Any],
    cut_offs: list[float],
    at_k: Callable[[str, float], MetricResult],
) -> dict[str, ModelMetrics]:
    """Qini, AUUC and uplift@k at every cut-off for every model, on the same resamples."""
    return {
        model: {
            "qini": qini_coefficient(y, score, t, **common),
            "auuc": auuc(y, score, t, **common),
            "uplift_at_k": {k_label(k): at_k(model, k) for k in cut_offs},
        }
        for model, score in scores.items()
    }


def challenger_differences(
    challenger: ModelMetrics, champion: ModelMetrics
) -> ModelMetrics:
    """Each metric of a challenger minus the champion's, paired on the same resamples."""
    return {
        "qini": paired_difference(challenger["qini"], champion["qini"]),
        "auuc": paired_difference(challenger["auuc"], champion["auuc"]),
        "uplift_at_k": {
            k: paired_difference(result, champion["uplift_at_k"][k])
            for k, result in challenger["uplift_at_k"].items()
        },
    }


def light_metrics(values: ModelMetrics) -> dict[str, Any]:
    """One model's metrics for the result file, without per-resample values."""
    return {
        "qini": asdict_light(values["qini"]),
        "auuc": asdict_light(values["auuc"]),
        "uplift_at_k": {
            k: asdict_light(result) for k, result in values["uplift_at_k"].items()
        },
    }


K4_NOT_IN_PASS = (
    "not in this pass: #119 was not merged before the freeze (ADR 0010, P7)"
)


def k4_check(config: Mapping[str, Any], root: Path = ROOT) -> tuple[bool, str]:
    """Whether #119's recorded K4 allows the opening: report unchanged, interval holds zero.

    With ``k4: null`` (#119 not merged before the freeze) K4 is not in the pass and this
    does not block. Otherwise the report must match its SHA-256, show the recorded point
    value and interval, and the interval must contain zero (ADR 0010, P7).
    """
    k4 = config.get("k4")
    if k4 is None:
        return True, K4_NOT_IN_PASS
    report = root / k4["source"]
    if not report.exists() or file_sha256(report) != k4["source_sha256"]:
        return False, f"{k4['source']} is missing or not the recorded #119 report"
    low, high = (float(bound) for bound in k4["ci"])
    shown = f"{float(k4['value']):.6f}", f"[{low:+.6f}, {high:+.6f}]"
    text = report.read_text(encoding="utf-8")
    if not all(part in text for part in shown):
        return False, f"{k4['source']} does not show the recorded K4 {shown}"
    if not low <= 0.0 <= high:
        return False, f"K4 interval [{low}, {high}] excludes zero: a bug or a leak"
    return True, f"K4 interval [{low}, {high}] contains zero ({k4['source']})"


def k4_result(config: Mapping[str, Any]) -> str | dict[str, Any]:
    """K4 in the result: #119's validation result and where it comes from, or why not."""
    k4 = config.get("k4")
    if k4 is None:
        return K4_NOT_IN_PASS
    low, high = (float(bound) for bound in k4["ci"])
    return {
        "source": k4["source"],
        "source_sha256": k4["source_sha256"],
        "pull_request": k4["pull_request"],
        "split": "validation",
        "metric": k4["metric"],
        "value": float(k4["value"]),
        "ci": [low, high],
        "contains_zero": low <= 0.0 <= high,
        "note": "Not re-run in the T70 pass; the negative control checks the pipeline, "
        "not the split (ADR 0010, P7).",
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
    record = "docs/decisions/0010-t70-locked-split-procedure.md"
    checks.append(
        ("ADR 0010 merged (this procedure)", (ROOT / record).exists(), record)
    )
    decile_path = ROOT / config["decile_table"]
    checks.append(
        (
            "champion decile table matches its SHA-256",
            decile_path.exists()
            and file_sha256(decile_path) == config["decile_table_sha256"],
            str(decile_path),
        )
    )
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
    k4_ok, k4_note = k4_check(config)
    checks.append(("K4 from #119 allows the opening (P7)", k4_ok, k4_note))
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
        result["rehearsal_reproduces_deciles"] = (
            result["deciles"]["measured_on_validation"]
            == result["deciles"]["validation_table"]
        )
        result["rehearsal_reproduces_k1"] = rehearsal_check(
            result["K1"], config["rehearsal_expected_k1"]
        )
        (out / "rehearsal-result.json").write_text(
            json.dumps(result, indent=2, default=float) + "\n", encoding="utf-8"
        )
        failed = sorted(
            name
            for name, ok in result["rehearsal_reproduces_k1"].items()
            if name != "all" and not ok
        )
        if failed:
            # P8: a rehearsal that does not reproduce K1 fails. The report stays for
            # diagnosis, but the command must not look like a success (#146 reviews).
            logger.error(
                "The rehearsal does not reproduce #135's K1 (%s); see %s. Do not open.",
                ", ".join(failed),
                out / "rehearsal-result.json",
            )
            return 1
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
