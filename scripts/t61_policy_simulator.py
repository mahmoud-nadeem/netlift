"""T61 prototype: campaign policy simulator with paired bootstrap profit intervals.

Standalone script for the "Future Work" section. It changes nothing under ``src/``
and is not wired into the API or the dashboard.

It replays four policy modes over the Criteo VALIDATION split, using the K1
T-learner scores, and reports incremental profit with 95% within-arm bootstrap
intervals and paired differences between modes (same resamples for every mode).

    profit = m * incremental_conversions - c * contacts

Modes:
  fixed_budget       policy.select_contacts, budget = contacts_k * c
  profit_maximising  policy.select_contacts, contact if score > c / m
  suppression_only   policy.select_contacts, everyone except 'suppress'
  fixed_target       local to this script: smallest top-scored set of 'contact'
                     customers whose summed predicted uplift reaches a target

Caveats (also written into the JSON):
  * Recommendations come from the decile table fitted on the same validation
    split (ADR 0009), so the verdicts are not out-of-sample here.
  * If the decile table cannot be built (tied scores leave a decile empty), the
    script falls back to sign-of-score recommendations, with no interval behind
    them, and records decile_gate=false.
  * The locked test split is never read.
  * Results with fewer than 1,000 resamples are not reportable.
"""

from __future__ import annotations

import argparse
import itertools
import json
import logging
import sys
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd

from netlift.decision.config import load_decision_settings
from netlift.decision.deciles import fit_decile_table
from netlift.decision.policy import select_contacts
from netlift.decision.profit import recommendations, subset_conversions
from netlift.evaluation.metrics import evaluate_on_resamples
from netlift.utils.errors import ContractError

logger = logging.getLogger("t61")
MIN_REPORTED_RESAMPLES = 1000
MODES = ("fixed_budget", "profit_maximising", "fixed_target", "suppression_only")
CAVEATS = [
    "Verdicts use a decile table fitted on the same validation split (ADR 0009).",
    "decile_gate=false: recommendations are sign-of-score, not interval-backed.",
    "Prototype outside the product; the locked test split was never opened.",
    "Intervals treat rows as independent (Criteo has no user id).",
    "Cost and margin are user assumptions, not estimates.",
]


def parse_args() -> argparse.Namespace:
    """Read the command line."""
    parser = argparse.ArgumentParser(description="T61 campaign policy simulator.")
    parser.add_argument("--scores", type=Path, required=True)
    parser.add_argument("--contact-cost", type=float, default=5.0)
    parser.add_argument("--margin", type=float, default=200.0)
    parser.add_argument("--k", type=float, default=0.2)
    parser.add_argument("--target-conversions", type=float, default=None)
    parser.add_argument("--n-resamples", type=int, default=1000)
    parser.add_argument("--confidence", type=float, default=0.95)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--out", type=Path, default=Path("reports/t61-policy-simulator.json")
    )
    return parser.parse_args()


def load_scores(path: Path) -> pd.DataFrame:
    """Load a scores file with row_id, score and optionally y, t."""
    if path.suffix == ".parquet":
        frame = pd.read_parquet(path)
    elif path.suffix == ".csv":
        frame = pd.read_csv(path)
    elif path.suffix == ".npz":
        with np.load(path) as data:
            frame = pd.DataFrame({key: data[key] for key in data.files})
    else:
        raise SystemExit(f"Unsupported scores file type: {path.suffix}")
    missing = {"row_id", "score"} - set(frame.columns)
    if missing:
        raise SystemExit(f"{path} lacks column(s) {sorted(missing)}.")
    if frame["row_id"].duplicated().any():
        raise SystemExit("row_id must be unique in the scores file.")
    return frame


def attach_outcomes(frame: pd.DataFrame, seed: int) -> pd.DataFrame:
    """Add y and t on row_id, from the validation split when the file has none."""
    if {"y", "t"} <= set(frame.columns):
        return frame
    from netlift.data.pipeline import load_splits  # lazy: heavy, needs data/raw

    splits = load_splits("criteo", "conversion")
    val = splits.validation  # validation only; splits.test is never touched
    truth = pd.DataFrame(
        {"row_id": val.row_id, "y": val.y.astype(np.int8), "t": val.t.astype(np.int8)}
    )
    merged = frame.merge(truth, on="row_id", how="inner", validate="one_to_one")
    if len(merged) != len(frame) or len(merged) != len(truth):
        raise SystemExit(
            f"row_id mismatch: scores {len(frame)}, validation {len(truth)}, "
            f"matched {len(merged)}. Wrong split or wrong scores file."
        )
    return merged


def fixed_target_mask(
    score: npt.NDArray[np.float64],
    recs: npt.NDArray[np.str_],
    target: float | None,
) -> tuple[npt.NDArray[np.bool_], float, bool]:
    """Pick the smallest top-scored 'contact' set whose summed uplift reaches target.

    A target of zero needs no contacts; a negative or non-finite target is an error.
    """
    chosen = np.zeros(score.shape, dtype=bool)
    if target is not None:
        if not np.isfinite(target) or target < 0.0:
            raise ContractError(
                f"target-conversions must be a finite number >= 0, got {target}."
            )
        if target == 0.0:
            return chosen, 0.0, True
    eligible = np.flatnonzero((recs == "contact") & (score > 0.0))
    if eligible.size == 0:
        return chosen, float(target or 0.0), False
    ranked = eligible[np.argsort(-score[eligible], kind="stable")]
    cumulative = np.cumsum(score[ranked])
    total = float(cumulative[-1])
    goal = 0.5 * total if target is None else target  # default is arbitrary
    reachable = total >= goal
    if reachable:
        n_chosen = int(np.searchsorted(cumulative, goal)) + 1
    else:
        n_chosen = int(ranked.size)
    chosen[ranked[:n_chosen]] = True
    return chosen, float(goal), reachable
    ranked = eligible[np.argsort(-score[eligible], kind="stable")]
    cumulative = np.cumsum(score[ranked])
    total = float(cumulative[-1])
    goal = 0.5 * total if target is None else target  # default is arbitrary
    reachable = total >= goal
    if reachable:
        n_chosen = int(np.searchsorted(cumulative, goal)) + 1
    else:
        n_chosen = int(ranked.size)
    chosen[ranked[:n_chosen]] = True
    return chosen, float(goal), reachable


def gate_recommendations(
    score: npt.NDArray[np.float64],
    y: npt.NDArray[np.int8],
    t: npt.NDArray[np.int8],
    settings: Any,
) -> tuple[npt.NDArray[np.str_], bool]:
    """Return decile-gated recommendations, or sign-of-score ones on tied scores."""
    try:
        table = fit_decile_table(score, y, t, settings, split_name="validation")
        recs = recommendations(table, score, settings.min_control_events_per_decile)
        return recs, True
    except ContractError as error:
        logger.warning(
            "Decile table unavailable (%s). Falling back to UNGATED recommendations: "
            "contact if score > 0, suppress if score < 0. No interval backs these.",
            error,
        )
        fallback = np.where(
            score > 0.0, "contact", np.where(score < 0.0, "suppress", "no_action")
        )
        return fallback, False


def build_masks(
    score: npt.NDArray[np.float64],
    recs: npt.NDArray[np.str_],
    contact_cost: float,
    margin: float,
    contacts_k: int,
    target: float | None,
) -> tuple[dict[str, npt.NDArray[np.bool_]], float, bool]:
    """Select the contacted customers of each mode."""
    masks: dict[str, npt.NDArray[np.bool_]] = {}
    # The extra half contact avoids a float floor error in budget // contact_cost.
    masks["fixed_budget"] = select_contacts(
        score,
        recs,
        "fixed_budget",
        contact_cost=contact_cost,
        conversion_margin=margin,
        budget=(contacts_k + 0.5) * contact_cost,
    )
    for mode in ("profit_maximising", "suppression_only"):
        masks[mode] = select_contacts(
            score,
            recs,
            mode,
            contact_cost=contact_cost,
            conversion_margin=margin,
        )
    masks["fixed_target"], goal, reachable = fixed_target_mask(score, recs, target)
    return masks, goal, reachable


def interval(values: npt.NDArray[np.float64], level: float) -> list[float]:
    """Return the percentile interval of resampled values, ignoring NaN."""
    tail = (1.0 - level) / 2.0 * 100.0
    bounds = np.nanpercentile(values, [tail, 100.0 - tail])
    return [float(bounds[0]), float(bounds[1])]  # type: ignore


def bootstrap(
    y: npt.NDArray[np.int8],
    t: npt.NDArray[np.int8],
    masks: dict[str, npt.NDArray[np.bool_]],
    n_resamples: int,
    seed: int,
) -> tuple[dict[str, list[tuple[float, int]]], dict[str, int], str]:
    """Evaluate every mode on the same within-arm resamples."""
    per_resample: dict[str, list[tuple[float, int]]] = {name: [] for name in MODES}
    undefined = dict.fromkeys(MODES, 0)

    def evaluate(_number: int, idx: npt.NDArray[np.int64]) -> float:
        yi, ti = y[idx], t[idx]
        for name in MODES:
            try:
                per_resample[name].append(subset_conversions(yi, ti, masks[name][idx]))
            except ContractError:  # a tiny subset lost one arm in this resample
                undefined[name] += 1
                size = int(masks[name][idx].sum())
                per_resample[name].append((float("nan"), size))
        return 0.0

    _, fingerprint = evaluate_on_resamples(
        t.astype(np.int64), n_resamples, seed, evaluate
    )
    return per_resample, undefined, fingerprint


def summarise(
    y: npt.NDArray[np.int8],
    t: npt.NDArray[np.int8],
    masks: dict[str, npt.NDArray[np.bool_]],
    per_resample: dict[str, list[tuple[float, int]]],
    undefined: dict[str, int],
    contact_cost: float,
    margin: float,
    level: float,
) -> tuple[dict[str, Any], dict[str, list[float]]]:
    """Point estimates and intervals per mode, plus paired profit differences."""
    profits: dict[str, npt.NDArray[np.float64]] = {}
    policies: dict[str, Any] = {}
    for name in MODES:
        conv_point, size_point = subset_conversions(y, t, masks[name])
        conv = np.array([a for a, _ in per_resample[name]], dtype=np.float64)
        size = np.array([b for _, b in per_resample[name]], dtype=np.float64)
        profits[name] = margin * conv - contact_cost * size
        cost = contact_cost * size_point
        profit = margin * conv_point - cost
        policies[name] = {
            "contacts": size_point,
            "total_cost": cost,
            "incremental_conversions": [conv_point, *interval(conv, level)],
            "incremental_profit": [profit, *interval(profits[name], level)],
            "profit_per_unit_spent": profit / cost if size_point else None,
            "undefined_resamples": undefined[name],
        }
    differences: dict[str, list[float]] = {}
    for first, second in itertools.combinations(MODES, 2):
        value = (
            policies[first]["incremental_profit"][0]
            - policies[second]["incremental_profit"][0]
        )
        differences[f"{first}_minus_{second}"] = [
            value,
            *interval(profits[first] - profits[second], level),
        ]
    return policies, differences


def print_report(
    policies: dict[str, Any], differences: dict[str, list[float]], out: Path
) -> None:
    """Print the per-mode table and the paired differences."""
    header = f"{'mode':<19}{'contacts':>10}{'incr. conv':>12}{'profit':>14}"
    print(f"\n{header}   95% CI")
    for name in MODES:
        pol = policies[name]
        low, high = pol["incremental_profit"][1:]
        conv = pol["incremental_conversions"][0]
        profit = pol["incremental_profit"][0]
        line = f"{name:<19}{pol['contacts']:>10}{conv:>12.1f}{profit:>14.1f}"
        print(f"{line}   [{low:.1f}, {high:.1f}]")
    print("\npaired differences (profit):")
    for key, (value, low, high) in differences.items():
        flag = "excludes 0" if (low > 0 or high < 0) else "contains 0"
        print(f"  {key:<45}{value:>12.1f}   [{low:.1f}, {high:.1f}]  {flag}")
    print(f"\nwritten: {out}")


def main() -> int:
    """Run the simulator."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore
    args = parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    cost, margin = args.contact_cost, args.margin
    if not (cost > 0 and margin > 0 and 0.0 < args.k < 1.0):
        raise SystemExit("contact-cost and margin must be > 0 and 0 < k < 1.")
    if args.n_resamples < MIN_REPORTED_RESAMPLES:
        logger.warning(
            "n_resamples=%d < %d: NOT reportable.",
            args.n_resamples,
            MIN_REPORTED_RESAMPLES,
        )

    frame = attach_outcomes(load_scores(args.scores), args.seed)
    frame = frame.sort_values("row_id")
    score = frame["score"].to_numpy(dtype=np.float64)
    y = frame["y"].to_numpy(dtype=np.int8)
    t = frame["t"].to_numpy(dtype=np.int8)
    n_rows = len(frame)
    contacts_k = int(args.k * n_rows)

    settings = load_decision_settings()
    recs, gate_used = gate_recommendations(score, y, t, settings)
    masks, target, reachable = build_masks(
        score, recs, cost, margin, contacts_k, args.target_conversions
    )

    sizes = {name: int(mask.sum()) for name, mask in masks.items()}
    logger.info(
        "rows=%d contacts=%s c/m=%.5f decile_gate=%s",
        n_rows,
        sizes,
        cost / margin,
        gate_used,
    )
    if sizes["profit_maximising"] == 0:
        logger.warning(
            "profit_maximising contacts nobody: no score exceeds c/m=%.5f "
            "(max score %.5f).",
            cost / margin,
            float(score.max()),
        )

    per_resample, undefined, fingerprint = bootstrap(
        y, t, masks, args.n_resamples, args.seed
    )
    policies, differences = summarise(
        y, t, masks, per_resample, undefined, cost, margin, args.confidence
    )

    result = {
        "split": "validation",
        "dataset": "criteo",
        "target": "conversion",
        "assumptions": {
            "contact_cost": cost,
            "margin": margin,
            "break_even_c_over_m": cost / margin,
            "label": "Assumptions, not estimates.",
        },
        "k": args.k,
        "n_rows": n_rows,
        "decile_gate": gate_used,
        "fixed_target": {
            "target_predicted_conversions": target,
            "reachable": reachable,
        },
        "bootstrap": {
            "n_resamples": args.n_resamples,
            "confidence_level": args.confidence,
            "seed": args.seed,
            "resample_fingerprint": fingerprint,
            "reportable": args.n_resamples >= MIN_REPORTED_RESAMPLES,
        },
        "policies": policies,
        "paired_differences": differences,
        "caveats": CAVEATS,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print_report(policies, differences, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
