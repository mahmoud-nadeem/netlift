"""ADR 0007 evidence: the tie-aware uplift@k against the mean over random tie orders.

The tie-aware value (``point_uplift_at_k``) is the treated rate minus the control rate,
each a ratio of expected counts when the tied rows at the cut are picked at random. The
mean of scikit-uplift's uplift@k over random row orders is the expected difference of
the two rates. A ratio of expectations is not an expectation of ratios, so the two can
differ when the tied block at the cut mixes the arms.

For each model's validation scores, the script computes scikit-uplift's
``uplift_at_k`` (strategy ``overall``) in ``--orders`` random row orders (seed 42) at
20% and 30%, and reports the mean, the standard deviation, the minimum and maximum, and
the gap between the mean and the tie-aware value. The locked test split is not read.

Example:
    python scripts/uplift_at_k_random_ties.py
"""

from __future__ import annotations

import argparse
import json
import logging
from importlib.metadata import version
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd
import sklift.metrics as sk_metrics  # type: ignore[import-untyped]

from netlift.evaluation.metrics import point_uplift_at_k
from netlift.utils.errors import ContractError

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
K1 = ROOT / "data" / "processed" / "t57-k1"
K_VALUES = (0.2, 0.3)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Read the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--outcomes",
        type=Path,
        default=K1 / "t_learner" / "validation_outcomes.parquet",
    )
    parser.add_argument(
        "--scores",
        nargs="+",
        default=[
            f"t_learner={K1 / 't_learner' / 'validation_scores.parquet'}",
            f"x_learner={K1 / 'x_learner' / 'validation_scores.parquet'}",
        ],
        help="name=path pairs of row_id + score parquet files.",
    )
    parser.add_argument("--orders", type=int, default=200)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--out", type=Path, default=ROOT / "reports" / "uplift-at-k-random-ties.json"
    )
    return parser.parse_args(argv)


def compare(
    y: npt.NDArray[np.int64],
    score: npt.NDArray[np.float64],
    t: npt.NDArray[np.int64],
    *,
    orders: int,
    seed: int,
) -> dict[str, dict[str, float]]:
    """Tie-aware uplift@k against scikit-uplift's over random row orders, per k."""
    if orders < 2:
        raise ContractError(f"orders must be at least 2, got {orders}.")
    rng = np.random.default_rng(seed)
    values: dict[float, list[float]] = {k: [] for k in K_VALUES}
    for _ in range(orders):
        index = rng.permutation(len(y))
        for k in K_VALUES:
            values[k].append(
                float(
                    sk_metrics.uplift_at_k(
                        y[index], score[index], t[index], strategy="overall", k=k
                    )
                )
            )
    result = {}
    for k in K_VALUES:
        draws = np.asarray(values[k])
        tie_aware = point_uplift_at_k(y, score, t, k=k, strategy="overall")
        result[f"{round(k * 100)}"] = {
            "tie_aware": tie_aware,
            "random_order_mean": float(draws.mean()),
            "random_order_sd": float(draws.std(ddof=1)),
            "random_order_min": float(draws.min()),
            "random_order_max": float(draws.max()),
            "mean_minus_tie_aware": float(draws.mean()) - tie_aware,
        }
    return result


def main(argv: list[str] | None = None) -> None:
    """Compare the two definitions for every model and write the JSON report."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    args = parse_args(argv)
    outcomes = pd.read_parquet(args.outcomes).sort_values("row_id", kind="stable")
    row_id = outcomes["row_id"].to_numpy(dtype=np.int64)
    y = outcomes["y"].to_numpy(dtype=np.int64)
    t = outcomes["t"].to_numpy(dtype=np.int64)
    report: dict[str, Any] = {
        "rows": len(row_id),
        "orders": args.orders,
        "seed": args.seed,
        "scikit_uplift_version": version("scikit-uplift"),
        "models": {},
    }
    for pair in args.scores:
        name, _, path = pair.partition("=")
        frame = pd.read_parquet(path).set_index("row_id")["score"]
        if len(frame) != len(row_id) or not frame.index.isin(row_id).all():
            raise ContractError(f"{path} does not cover exactly the outcome rows.")
        score = frame.reindex(row_id).to_numpy(dtype=np.float64)
        report["models"][name] = compare(
            y, score, t, orders=args.orders, seed=args.seed
        )
        logger.info("%s: %s", name, report["models"][name])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    logger.info("written to %s", args.out)


if __name__ == "__main__":
    main()
