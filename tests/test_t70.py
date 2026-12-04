"""Tests for T70: the opening marker, the outcome-blind scoring and the evaluation (#136)."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pandas as pd
import pytest

from netlift.data.contracts import DatasetSplits
from netlift.data.synthetic import make_synthetic_splits
from netlift.decision.config import DecisionSettings
from netlift.decision.deciles import fit_decile_table
from netlift.evaluation import lock_marker
from netlift.utils.errors import ContractError
from netlift.utils.tracking import file_sha256

ROOT = Path(__file__).resolve().parents[1]
PAYLOAD = {"dataset": "criteo", "split": "test", "reason": "test", "seed": 42}


def load_script() -> ModuleType:
    """Import scripts/t70_open_and_confirm.py as a module."""
    path = ROOT / "scripts" / "t70_open_and_confirm.py"
    spec = importlib.util.spec_from_file_location("t70_open_and_confirm", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_marker_is_written_once(tmp_path: Path) -> None:
    path = tmp_path / "t70" / "test-split-opened.json"
    record = lock_marker.acquire(path, PAYLOAD)
    assert lock_marker.read_marker(path) == record
    assert record["schema_version"] == lock_marker.SCHEMA_VERSION
    with pytest.raises(ContractError, match="already opened"):
        lock_marker.acquire(path, {**PAYLOAD, "reason": "a second try"})
    assert lock_marker.read_marker(path) == record


def test_two_processes_race_and_exactly_one_wins(tmp_path: Path) -> None:
    """The marker is atomic across processes, not only within one."""
    path = tmp_path / "marker.json"
    go = tmp_path / "go"
    code = (
        "import sys, time, pathlib\n"
        "from netlift.evaluation.lock_marker import acquire\n"
        "from netlift.utils.errors import ContractError\n"
        f"go = pathlib.Path({str(go)!r})\n"
        "while not go.exists(): time.sleep(0.005)\n"
        "try:\n"
        f"    acquire(pathlib.Path({str(path)!r}), {{'dataset': 'criteo', 'reason': 'race'}})\n"
        "    print('won')\n"
        "except ContractError:\n"
        "    print('lost')\n"
    )
    racers = [
        subprocess.Popen(
            [sys.executable, "-c", code], stdout=subprocess.PIPE, text=True
        )
        for _ in range(4)
    ]
    time.sleep(1.0)
    go.touch()
    outcomes = sorted(racer.communicate(timeout=60)[0].strip() for racer in racers)
    assert outcomes == ["lost", "lost", "lost", "won"]


def test_the_marker_refuses_synthetic_data(tmp_path: Path) -> None:
    path = tmp_path / "marker.json"
    with pytest.raises(ContractError, match="real datasets"):
        lock_marker.acquire(path, {**PAYLOAD, "dataset": "synthetic"})
    assert not path.exists()


def test_only_the_t70_script_opens_the_locked_split() -> None:
    """Source scan: no other code in src/, scripts/ or dashboard/ calls the split's open()."""
    pattern = re.compile(r"\.test\.open\(|locked\w*\.open\(")
    callers = sorted(
        str(path.relative_to(ROOT)).replace("\\", "/")
        for folder in ("src", "scripts", "dashboard")
        if (ROOT / folder).exists()
        for path in (ROOT / folder).rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    )
    assert callers == ["scripts/t70_open_and_confirm.py"]


def test_scoring_sees_the_features_only(synthetic_splits: DatasetSplits) -> None:
    module = load_script()
    seen: list[list[str]] = []

    def recorder(X: pd.DataFrame) -> np.ndarray:
        seen.append(list(X.columns))
        return np.zeros(len(X))

    matrix = synthetic_splits.validation
    scores = module.score_outcome_blind({"a": recorder, "b": recorder}, matrix)
    assert set(scores) == {"a", "b"}
    for columns in seen:
        assert columns == list(matrix.X.columns)
        assert not {"y", "t", "visit", "conversion", "treatment"} & set(columns)


def test_a_scorer_returning_the_wrong_shape_is_refused(
    synthetic_splits: DatasetSplits,
) -> None:
    module = load_script()
    with pytest.raises(ContractError, match="one finite score per row"):
        module.score_outcome_blind(
            {"bad": lambda X: np.zeros(3)}, synthetic_splits.validation
        )


def config(n_resamples: int = 50) -> dict[str, Any]:
    """The T70 settings with a small bootstrap for a fast test."""
    settings = load_script().load_config()
    settings["bootstrap"] = {**settings["bootstrap"], "n_resamples": n_resamples}
    settings["dataset"] = "synthetic"
    return settings


def test_the_evaluation_comes_from_the_inputs_file(tmp_path: Path) -> None:
    module = load_script()
    matrix = make_synthetic_splits("visit", n_rows=20_000, seed=0, n_folds=3).validation
    rng = np.random.default_rng(1)
    scores = {
        name: rng.normal(size=matrix.n_rows)
        for name in ("uplift_forest", "t_learner", "x_learner", "response_model")
    }
    inputs = tmp_path / "validation-inputs.npz"
    digest = module.write_inputs(inputs, matrix, scores)
    assert len(digest) == 64
    table = fit_decile_table(
        scores["uplift_forest"],
        matrix.y,
        matrix.t,
        DecisionSettings(min_control_events_per_decile=10, n_resamples=50),
    )
    table_path = tmp_path / "decile_table.json"
    table_path.write_text(json.dumps(table.to_dict()), encoding="utf-8")
    settings = config()
    settings["decile_table"] = str(table_path)
    settings["decile_table_sha256"] = file_sha256(table_path)
    result = module.evaluate(inputs, settings)
    k1 = result["K1"]
    contacts = int(matrix.n_rows * 0.2)
    assert k1["contacts"] == contacts
    assert k1["uplift_model"] == "t_learner"
    assert k1["difference"]["value"] == pytest.approx(
        k1["uplift"]["value"] - k1["response"]["value"]
    )
    assert result["K3_break_even_q"]["value"] == pytest.approx(
        k1["uplift"]["value"] / contacts
    )
    assert result["settings"]["ties"] == "fractional"
    assert set(result["champion_vs_challengers_qini"]) == {
        "t_learner",
        "x_learner",
        "response_model",
    }
    assert result["K4"].startswith("not in this pass")
    deciles = result["deciles"]
    assert deciles["measured_on_validation"] == deciles["validation_table"]
    assert set(result["profit_example"]["scenarios"]) == {
        "10_impressions",
        "5_impressions",
        "20_impressions",
    }
    assert (
        result["x_learner_vs_response"]["at_primary_k"]["uplift_model"] == "x_learner"
    )
    json.dumps(result, default=float)


def test_results_are_written_once(tmp_path: Path) -> None:
    module = load_script()
    path = tmp_path / "locked-test-result.json"
    module.write_once(path, "{}")
    with pytest.raises(FileExistsError):
        module.write_once(path, "{}")
