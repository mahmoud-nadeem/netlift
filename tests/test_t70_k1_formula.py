"""K1 in the T70 script is computed exactly as #140 computes it, bit for bit."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import numpy as np

from netlift.evaluation.metrics import (
    evaluate_on_resamples,
    point_uplift_at_k,
    uplift_at_k,
)

ROOT = Path(__file__).resolve().parents[1]
K = 0.2
N_RESAMPLES = 200
SEED = 42
LEVEL = 0.95


def load_script() -> ModuleType:
    """Import scripts/t70_open_and_confirm.py as a module."""
    path = ROOT / "scripts" / "t70_open_and_confirm.py"
    spec = importlib.util.spec_from_file_location("t70_open_and_confirm", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def synthetic(n: int = 20_000) -> tuple[np.ndarray, np.ndarray, dict[str, np.ndarray]]:
    """Outcomes, arms and two policies' scores, with ties at the cut."""
    rng = np.random.default_rng(7)
    t = (rng.random(n) < 0.85).astype(np.int64)
    x = rng.normal(size=n)
    y = (rng.random(n) < 0.02 + 0.01 * t * (x > 0)).astype(np.int64)
    scores = {
        "uplift": np.round(x + rng.normal(scale=0.5, size=n), 1),  # ties at the cut
        "response": np.round(0.5 * x + rng.normal(size=n), 2),
    }
    return y, t, scores


def formula_140(
    y: np.ndarray, t: np.ndarray, scores: dict[str, np.ndarray]
) -> dict[str, dict[str, object]]:
    """#140's K1: conversions per resample first, then percentiles and their difference."""
    contacts = int(len(y) * K)
    tail = (1.0 - LEVEL) / 2.0 * 100.0
    counts = {}
    points = {}
    for name, score in scores.items():
        points[name] = (
            point_uplift_at_k(y, score, t, k=K, strategy="overall") * contacts
        )
        counts[name], _ = evaluate_on_resamples(
            t,
            N_RESAMPLES,
            SEED,
            lambda _n, i, s=score: (
                point_uplift_at_k(y[i], s[i], t[i], k=K, strategy="overall") * contacts
            ),
        )
    out: dict[str, dict[str, object]] = {}
    for name in ("uplift", "response"):
        low, high = np.percentile(counts[name], [tail, 100.0 - tail])
        out[name] = {"value": points[name], "ci": [float(low), float(high)]}
    difference = np.asarray(counts["uplift"]) - np.asarray(counts["response"])
    low, high = np.percentile(difference, [tail, 100.0 - tail])
    out["difference"] = {
        "value": points["uplift"] - points["response"],
        "ci": [float(low), float(high)],
    }
    return out


def test_k1_matches_the_140_formula_bit_for_bit() -> None:
    y, t, scores = synthetic()
    row_ids = np.arange(len(y), dtype=np.int64)
    common = {
        "n_resamples": N_RESAMPLES,
        "confidence_level": LEVEL,
        "seed": SEED,
        "split_name": "validation",
        "row_ids": row_ids,
        "dataset": "synthetic",
    }
    rates = {
        name: uplift_at_k(y, score, t, k=K, strategy="overall", **common)
        for name, score in scores.items()
    }
    script = load_script().k1_conversions(
        rates["uplift"], rates["response"], int(len(y) * K)
    )
    expected = formula_140(y, t, scores)
    assert script == expected  # == on floats: bit-identical, no tolerance


def expected_k1() -> dict:
    """#140's K1, as config/t70.yaml freezes it for the rehearsal."""
    return load_script().load_config()["rehearsal_expected_k1"]


def rehearsal_k1(**changes: float) -> dict:
    """A rehearsal K1 block equal to the expected one, with chosen bounds shifted."""
    import copy

    k1 = copy.deepcopy(expected_k1())
    for key, shift in changes.items():
        part, bound = key.rsplit("_", 1)
        k1[part]["ci"][0 if bound == "low" else 1] += shift
    return k1


def test_the_same_k1_passes_every_check() -> None:
    checks = load_script().rehearsal_check(rehearsal_k1(), expected_k1())
    assert all(checks.values()) and checks["all"]


def test_a_bound_moved_by_cross_machine_rounding_passes() -> None:
    """9e-13 was measured between machines; 1e-13 on a bound of ~71 is well inside."""
    checks = load_script().rehearsal_check(
        rehearsal_k1(difference_high=1e-13), expected_k1()
    )
    assert checks["difference_ci"] and checks["all"]


def test_a_bound_moved_by_one_conversion_fails() -> None:
    """Different resamples move a bound by about one conversion."""
    checks = load_script().rehearsal_check(
        rehearsal_k1(difference_high=1.0), expected_k1()
    )
    assert not checks["difference_ci"] and not checks["all"]


def test_point_values_and_fingerprints_are_exact() -> None:
    module = load_script()
    k1 = rehearsal_k1()
    k1["difference"]["value"] = float(np.nextafter(k1["difference"]["value"], 0.0))
    checks = module.rehearsal_check(k1, expected_k1())
    assert not checks["difference_value"] and not checks["all"]
    k1 = rehearsal_k1()
    k1["resample_fingerprint"] = "0" * 64
    checks = module.rehearsal_check(k1, expected_k1())
    assert not checks["resample_fingerprint"] and not checks["all"]
