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
