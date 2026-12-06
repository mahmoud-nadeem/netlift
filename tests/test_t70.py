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


@pytest.mark.parametrize(
    "content",
    [b"", b'{"dataset": "criteo", "reas', b"\xff\xfe not utf-8"],
    ids=["empty", "partial-json", "not-utf-8"],
)
def test_an_unreadable_existing_marker_still_refuses_with_contract_error(
    tmp_path: Path, content: bytes
) -> None:
    """A marker created but not yet written (or damaged) refuses, as ContractError.

    In the race, a loser can read the winner's marker between its creation and its
    write. It must still refuse with ContractError, not crash with a decode error.
    """
    path = tmp_path / "test-split-opened.json"
    path.write_bytes(content)
    with pytest.raises(ContractError, match="exists but could not be read"):
        lock_marker.acquire(path, PAYLOAD)
    assert path.read_bytes() == content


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


MODELS = ("uplift_forest", "t_learner", "x_learner", "response_model")
CHALLENGERS = {"t_learner", "x_learner", "response_model"}
CUT_OFFS = {"0.1", "0.2", "0.3"}


def use_decile_table(
    settings: dict[str, Any], scores: np.ndarray, matrix: Any, tmp_path: Path
) -> None:
    """Fit a champion decile table on these rows and point the settings at it."""
    table = fit_decile_table(
        scores,
        matrix.y,
        matrix.t,
        DecisionSettings(min_control_events_per_decile=10, n_resamples=50),
    )
    table_path = tmp_path / "decile_table.json"
    table_path.write_text(json.dumps(table.to_dict()), encoding="utf-8")
    settings["decile_table"] = str(table_path)
    settings["decile_table_sha256"] = file_sha256(table_path)


def synthetic_evaluation(
    tmp_path: Path, settings: dict[str, Any] | None = None
) -> tuple[dict[str, Any], int]:
    """The evaluation of four random scores on synthetic rows, and the row count."""
    module = load_script()
    matrix = make_synthetic_splits("visit", n_rows=20_000, seed=0, n_folds=3).validation
    rng = np.random.default_rng(1)
    scores = {name: rng.normal(size=matrix.n_rows) for name in MODELS}
    inputs = tmp_path / "validation-inputs.npz"
    digest = module.write_inputs(inputs, matrix, scores)
    assert len(digest) == 64
    settings = config() if settings is None else settings
    use_decile_table(settings, scores["uplift_forest"], matrix, tmp_path)
    return module.evaluate(inputs, settings), matrix.n_rows


def test_the_evaluation_comes_from_the_inputs_file(tmp_path: Path) -> None:
    result, rows = synthetic_evaluation(tmp_path)
    k1 = result["K1"]
    contacts = int(rows * 0.2)
    assert k1["contacts"] == contacts
    assert k1["uplift_model"] == "t_learner"
    assert k1["difference"]["value"] == pytest.approx(
        k1["uplift"]["value"] - k1["response"]["value"]
    )
    assert result["K3_break_even_q"]["value"] == pytest.approx(
        k1["uplift"]["value"] / contacts
    )
    assert result["settings"]["ties"] == "fractional"
    assert result["K4"]["pull_request"] == 119
    assert result["K4"]["contains_zero"] is True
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


def test_the_uplift_at_k_cut_offs_are_the_adrs() -> None:
    """ADR 0010, section 5.1: uplift@k at 10%, 20% and 30%."""
    module = load_script()
    assert module.report_k(module.load_config()) == [0.1, 0.2, 0.3]


def test_every_model_gets_every_metric_of_section_5_1(tmp_path: Path) -> None:
    """Mazen's review: Qini, AUUC and uplift@10/20/30% for all four models (ADR 0010)."""
    result, _ = synthetic_evaluation(tmp_path)
    metrics = result["metrics"]
    assert set(metrics) == set(MODELS)
    for model in MODELS:
        assert set(metrics[model]) == {"qini", "auuc", "uplift_at_k"}
        assert metrics[model]["qini"]["name"] == "qini_coefficient"
        assert metrics[model]["auuc"]["name"] == "auuc"
        assert set(metrics[model]["uplift_at_k"]) == CUT_OFFS
        for k, at_k in metrics[model]["uplift_at_k"].items():
            assert at_k["name"] == "uplift_at_k"
            assert at_k["settings"]["k"] == float(k)
            assert at_k["settings"]["strategy"] == "overall"
    # K2 and K3 read the same numbers as the table.
    assert result["K2"]["qini"] == metrics["uplift_forest"]["qini"]
    assert result["K2"]["auuc"] == metrics["uplift_forest"]["auuc"]
    assert (
        result["K3_break_even_q"]["value"]
        == (metrics["t_learner"]["uplift_at_k"]["0.2"]["value"])
    )


def test_every_challenger_is_compared_with_the_champion_on_every_metric(
    tmp_path: Path,
) -> None:
    """Mazen's review: each challenger minus the champion, paired (ADR 0010, 5.1)."""
    result, _ = synthetic_evaluation(tmp_path)
    metrics, differences = result["metrics"], result["challenger_minus_champion"]
    assert set(differences) == CHALLENGERS
    champion = metrics["uplift_forest"]
    for model in CHALLENGERS:
        assert set(differences[model]) == {"qini", "auuc", "uplift_at_k"}
        assert set(differences[model]["uplift_at_k"]) == CUT_OFFS
        pairs = [
            (differences[model][name], metrics[model][name], champion[name])
            for name in ("qini", "auuc")
        ] + [
            (difference, metrics[model]["uplift_at_k"][k], champion["uplift_at_k"][k])
            for k, difference in differences[model]["uplift_at_k"].items()
        ]
        for difference, challenger, base in pairs:
            assert difference["name"] == f"{challenger['name']}_difference"
            assert difference["value"] == pytest.approx(
                challenger["value"] - base["value"]
            )
            assert difference["ci_low"] <= difference["ci_high"]


def test_every_number_uses_the_same_resamples(tmp_path: Path) -> None:
    """Paired means the same resamples of the same rows for every model and metric."""
    result, _ = synthetic_evaluation(tmp_path)
    blocks = [
        block
        for group in (result["metrics"], result["challenger_minus_champion"])
        for values in group.values()
        for block in (values["qini"], values["auuc"], *values["uplift_at_k"].values())
    ]
    assert len(blocks) == 4 * 5 + 3 * 5
    assert {b["resample_fingerprint"] for b in blocks} == {
        result["K1"]["resample_fingerprint"]
    }
    assert {b["evaluation_fingerprint"] for b in blocks} == {
        result["K1"]["evaluation_fingerprint"]
    }
    assert {b["n_resamples"] for b in blocks} == {50}


def rehearse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, expected: dict[str, Any] | None
) -> tuple[int, Path]:
    """Run ``rehearse`` on synthetic rows with fake models; return the code and report."""
    import netlift.data.pipeline

    module = load_script()
    tmp_path.mkdir(parents=True, exist_ok=True)
    splits = make_synthetic_splits("visit", n_rows=20_000, seed=0, n_folds=3)
    width = splits.validation.X.shape[1]
    weights = {
        name: np.linspace(-1.0, 1.0, width) * (i + 1) for i, name in enumerate(MODELS)
    }
    weights["response_model"] = weights["response_model"][::-1]

    def scorer(w: np.ndarray) -> Any:
        return lambda X: X.to_numpy(dtype=np.float64) @ w

    scorers = {name: scorer(w) for name, w in weights.items()}
    settings = config()
    champion_scores = scorers["uplift_forest"](splits.validation.X)
    use_decile_table(settings, champion_scores, splits.validation, tmp_path)
    if expected is not None:
        settings["rehearsal_expected_k1"] = expected
    monkeypatch.setattr(module, "OUT", tmp_path / "t70")
    monkeypatch.setattr(module, "load_config", lambda: settings)
    monkeypatch.setattr(module, "load_models", lambda *args: scorers)
    monkeypatch.setattr(
        netlift.data.pipeline, "load_splits", lambda *args, **kwargs: splits
    )
    code = module.run("rehearse", None)
    return code, tmp_path / "t70" / "rehearsal" / "rehearsal-result.json"


def test_a_rehearsal_that_does_not_reproduce_k1_writes_its_report_and_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mohammed's review: a K1 mismatch keeps the report but exits nonzero (P8)."""
    # The frozen expectation is #140's Criteo K1, which synthetic rows cannot match.
    code, report = rehearse(tmp_path, monkeypatch, expected=None)
    assert code == 1
    result = json.loads(report.read_text(encoding="utf-8"))
    checks = result["rehearsal_reproduces_k1"]
    assert checks["all"] is False
    assert checks["resample_fingerprint"] is False
    assert result["K1"]["uplift_model"] == "t_learner"


def test_a_mismatched_fingerprint_alone_fails_the_rehearsal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every number equal and one fingerprint different: report written, exit 1."""
    _, report = rehearse(tmp_path / "first", monkeypatch, expected=None)
    k1 = json.loads(report.read_text(encoding="utf-8"))["K1"]
    expected: dict[str, Any] = {
        part: {"value": k1[part]["value"], "ci": k1[part]["ci"]}
        for part in ("uplift", "response", "difference")
    }
    expected["resample_fingerprint"] = k1["resample_fingerprint"]
    expected["evaluation_fingerprint"] = k1["evaluation_fingerprint"]

    code, same = rehearse(tmp_path / "same", monkeypatch, expected=expected)
    assert code == 0
    assert json.loads(same.read_text(encoding="utf-8"))["rehearsal_reproduces_k1"][
        "all"
    ]

    mismatched = {**expected, "resample_fingerprint": "0" * 64}
    code, failed = rehearse(tmp_path / "mismatch", monkeypatch, expected=mismatched)
    assert code == 1
    assert failed.exists()
    checks = json.loads(failed.read_text(encoding="utf-8"))["rehearsal_reproduces_k1"]
    assert checks["resample_fingerprint"] is False
    assert checks["all"] is False
    others = {
        n: ok for n, ok in checks.items() if n not in {"resample_fingerprint", "all"}
    }
    assert all(others.values())


K4_SECTION = """## 7. Negative Control (K4)

| Item | Value |
| --- | --- |
| Point estimate | {value} |
| 95% CI | {ci} |
"""


def k4_settings(
    tmp_path: Path, value: str, ci: str, recorded_ci: list[float]
) -> dict[str, Any]:
    """T70 settings whose ``k4`` records a #119-style report written to tmp_path."""
    report = tmp_path / "central-comparison.md"
    report.write_text(K4_SECTION.format(value=value, ci=ci), encoding="utf-8")
    settings = config()
    settings["k4"] = {
        "source": str(report),
        "source_sha256": file_sha256(report),
        "pull_request": 119,
        "metric": "qini_coefficient",
        "value": float(value),
        "ci": recorded_ci,
    }
    return settings


def preflight_k4(
    module: ModuleType, settings: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> tuple[str, bool, str]:
    """The K4 line of preflight, with git and the remote check stubbed out."""
    monkeypatch.setattr(module, "git", lambda *args: "")
    monkeypatch.setattr(module, "marker_on_remote", lambda root: False)
    return next(c for c in module.preflight(settings) if c[0].startswith("K4"))


def test_k4_from_119_allows_the_opening_and_the_result_points_to_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0010, P7: an interval containing zero passes; the result cites #119's report."""
    module = load_script()
    settings = k4_settings(
        tmp_path, "-0.012666", "[-0.041881, +0.015617]", [-0.041881, 0.015617]
    )
    _, ok, note = preflight_k4(module, settings, monkeypatch)
    assert ok, note
    assert "contains zero" in note
    k4 = module.k4_result(settings)
    assert k4["source"] == settings["k4"]["source"]
    assert k4["pull_request"] == 119
    assert k4["split"] == "validation"
    assert k4["ci"] == [-0.041881, 0.015617]
    assert k4["contains_zero"] is True


def test_k4_interval_without_zero_refuses_the_opening(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0010, P7: a negative control away from zero means a bug or a leak."""
    module = load_script()
    settings = k4_settings(
        tmp_path, "0.031000", "[+0.012000, +0.050000]", [0.012, 0.05]
    )
    _, ok, note = preflight_k4(module, settings, monkeypatch)
    assert not ok
    assert "excludes zero" in note


def test_a_changed_or_mistyped_k4_record_refuses_the_opening(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = load_script()
    settings = k4_settings(
        tmp_path, "-0.012666", "[-0.041881, +0.015617]", [-0.041881, 0.015617]
    )
    mistyped = {**settings, "k4": {**settings["k4"], "ci": [-0.04188, 0.015617]}}
    _, ok, note = preflight_k4(module, mistyped, monkeypatch)
    assert not ok and "does not show" in note
    Path(settings["k4"]["source"]).write_text("edited", encoding="utf-8")
    _, ok, note = preflight_k4(module, settings, monkeypatch)
    assert not ok and "not the recorded #119 report" in note


def test_without_119_k4_is_not_in_the_pass_and_does_not_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = load_script()
    settings = config()
    settings["k4"] = None
    _, ok, note = preflight_k4(module, settings, monkeypatch)
    assert ok
    assert module.k4_result(settings) == note == module.K4_NOT_IN_PASS


def test_the_evaluation_reports_k4_from_the_settings(tmp_path: Path) -> None:
    """The result's K4 is #119's record, not a fixed line, when k4 is set."""
    settings = k4_settings(
        tmp_path, "-0.012666", "[-0.041881, +0.015617]", [-0.041881, 0.015617]
    )
    result, _ = synthetic_evaluation(tmp_path, settings)
    assert result["K4"]["pull_request"] == 119
    assert result["K4"]["contains_zero"] is True


def test_results_are_written_once(tmp_path: Path) -> None:
    module = load_script()
    path = tmp_path / "locked-test-result.json"
    module.write_once(path, "{}")
    with pytest.raises(FileExistsError):
        module.write_once(path, "{}")
