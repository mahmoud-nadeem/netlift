"""T61 prototype: campaign policy simulator with paired bootstrap profit intervals.

Standalone script for the "Future Work" section. It changes nothing under ``src/``
and is not wired into the API or the dashboard.

It replays four policy modes over the Criteo VALIDATION split, using the K1
T-learner scores, and reports incremental profit with 95% within-arm bootstrap
intervals and paired differences between modes (same resamples for every mode).

    profit = m * incremental_conversions - c * contacts

Incremental conversions of a fixed contacted subset are its treated rate minus its
control rate, times its size (``netlift.decision.profit.subset_conversions``).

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


def load_scores(path: Path) -> pd.DataFrame:
    """Scores file with columns row_id, score and optionally y, t (csv, parquet or npz)."""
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

    # ADJUST this call if load_splits has another signature in your checkout.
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
    """Smallest top-scored set of 'contact' customers whose summed uplift reaches target."""
    eligible = np.flatnonzero((recs == "contact") & (score > 0.0))
    chosen = np.zeros(score.shape, dtype=bool)
    if eligible.size == 0:
        return chosen, float(target or 0.0), False
    ranked = eligible[np.argsort(-score[eligible], kind="stable")]
    cumulative = np.cumsum(score[ranked])
    if target is None:
        target = 0.5 * float(cumulative[-1])  # prototype default, arbitrary
    reachable = bool(cumulative[-1] >= target)
    n = int(np.searchsorted(cumulative, target) + 1) if reachable else ranked.size
    chosen[ranked[:n]] = True
    return chosen, float(target), reachable


def gate_recommendations(
    score: npt.NDArray[np.float64],
    y: npt.NDArray[np.int8],
    t: npt.NDArray[np.int8],
    settings: Any,
) -> tuple[npt.NDArray[np.str_], bool]:
    """Decile-gated recommendations (ADR 0009); sign-of-score fallback on tied scores."""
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
        recs = np.where(
            score > 0.0, "contact", np.where(score < 0.0, "suppress", "no_action")
        )
        return recs, False


def interval(values: npt.NDArray[np.float64], level: float) -> list[float]:
    """Percentile interval, ignoring undefined resamples."""
    tail = (1.0 - level) / 2.0 * 100.0
    low, high = np.nanpercentile(values, [tail, 100.0 - tail])
    return [float(low), float(high)]


def main() -> int:
    """Run the simulator."""
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--scores", type=Path, required=True, help="T-learner validation scores")
    p.add_argument("--contact-cost", type=float, default=5.0, help="c per contact")
    p.add_argument("--margin", type=float, default=200.0, help="m per conversion")
    p.add_argument("--k", type=float, default=0.2, help="fixed-budget contact share")
    p.add_argument("--target-conversions", type=float, default=None,
                   help="fixed-target goal in predicted incremental conversions")
    p.add_argument("--n-resamples", type=int, default=1000)
    p.add_argument("--confidence", type=float, default=0.95)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--out", type=Path, default=Path("reports/t61-policy-simulator.json"))
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    c, m = args.contact_cost, args.margin
    if not (c > 0 and m > 0 and 0.0 < args.k < 1.0):
        raise SystemExit("contact-cost and margin must be > 0 and 0 < k < 1.")
    if args.n_resamples < MIN_REPORTED_RESAMPLES:
        logger.warning("n_resamples=%d < %d: NOT reportable.", args.n_resamples,
                       MIN_REPORTED_RESAMPLES)

    frame = attach_outcomes(load_scores(args.scores), args.seed).sort_values("row_id")
    score = frame["score"].to_numpy(dtype=np.float64)
    y = frame["y"].to_numpy(dtype=np.int8)
    t = frame["t"].to_numpy(dtype=np.int8)
    n_rows = len(frame)
    contacts_k = int(args.k * n_rows)

    settings = load_decision_settings()
    recs, gate_used = gate_recommendations(score, y, t, settings)

    masks: dict[str, npt.NDArray[np.bool_]] = {}
    # +0.5c avoids float floor error in budget // c.
    masks["fixed_budget"] = select_contacts(
        score, recs, "fixed_budget", contact_cost=c, conversion_margin=m,
        budget=(contacts_k + 0.5) * c)
    masks["profit_maximising"] = select_contacts(
        score, recs, "profit_maximising", contact_cost=c, conversion_margin=m)
    masks["suppression_only"] = select_contacts(
        score, recs, "suppression_only", contact_cost=c, conversion_margin=m)
    masks["fixed_target"], target, reachable = fixed_target_mask(
        score, recs, args.target_conversions)

    sizes = {name: int(mask.sum()) for name, mask in masks.items()}
    logger.info("rows=%d contacts=%s c/m=%.5f decile_gate=%s", n_rows, sizes, c / m,
                gate_used)
    if sizes["profit_maximising"] == 0:
        logger.warning("profit_maximising contacts nobody: no score exceeds c/m=%.5f "
                       "(max score %.5f).", c / m, float(score.max()))

    per_resample: dict[str, list[tuple[float, int]]] = {name: [] for name in MODES}
    undefined = dict.fromkeys(MODES, 0)

    def evaluate(_number: int, idx: npt.NDArray[np.int64]) -> float:
        yi, ti = y[idx], t[idx]
        for name in MODES:
            try:
                per_resample[name].append(subset_conversions(yi, ti, masks[name][idx]))
            except ContractError:  # a tiny subset lost one arm in this resample
                undefined[name] += 1
                per_resample[name].append((float("nan"), int(masks[name][idx].sum())))
        return 0.0

    _, fingerprint = evaluate_on_resamples(t, args.n_resamples, args.seed, evaluate)

    profits: dict[str, npt.NDArray[np.float64]] = {}
    policies: dict[str, Any] = {}
    for name in MODES:
        conv_point, size_point = subset_conversions(y, t, masks[name])
        conv = np.array([a for a, _ in per_resample[name]], dtype=np.float64)
        size = np.array([b for _, b in per_resample[name]], dtype=np.float64)
        profits[name] = m * conv - c * size
        policies[name] = {
            "contacts": size_point,
            "total_cost": c * size_point,
            "incremental_conversions": [conv_point, *interval(conv, args.confidence)],
            "incremental_profit": [m * conv_point - c * size_point,
                                   *interval(profits[name], args.confidence)],
            "profit_per_unit_spent": (
                (m * conv_point - c * size_point) / (c * size_point) if size_point else None),
            "undefined_resamples": undefined[name],
        }
    differences = {
        f"{a}_minus_{b}": [
            policies[a]["incremental_profit"][0] - policies[b]["incremental_profit"][0],
            *interval(profits[a] - profits[b], args.confidence)]
        for a, b in itertools.combinations(MODES, 2)
    }

    result = {
        "split": "validation", "dataset": "criteo", "target": "conversion",
        "assumptions": {"contact_cost": c, "margin": m, "break_even_c_over_m": c / m,
                        "label": "Assumptions, not estimates."},
        "k": args.k, "n_rows": n_rows,
        "decile_gate": gate_used,
        "fixed_target": {"target_predicted_conversions": target, "reachable": reachable},
        "bootstrap": {"n_resamples": args.n_resamples, "confidence_level": args.confidence,
                      "seed": args.seed, "resample_fingerprint": fingerprint,
                      "reportable": args.n_resamples >= MIN_REPORTED_RESAMPLES},
        "policies": policies, "paired_differences": differences,
        "caveats": ["Verdicts use a decile table fitted on the same validation split (ADR 0009).",
                    "decile_gate=false: recommendations are sign-of-score, not interval-backed; "
                    "no abstention and no sleeping-dog guarantee.",
                    "Prototype outside the product; test split never opened.",
                    "Intervals treat rows as independent (no user id in Criteo)."],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")

    print(f"\n{'mode':<19}{'contacts':>10}{'incr. conv':>12}{'profit':>14}   95% CI")
    for name in MODES:
        pol = policies[name]
        lo, hi = pol["incremental_profit"][1:]
        print(f"{name:<19}{pol['contacts']:>10}{pol['incremental_conversions'][0]:>12.1f}"
              f"{pol['incremental_profit'][0]:>14.1f}   [{lo:.1f}, {hi:.1f}]")
    print("\npaired differences (profit):")
    for key, (value, lo, hi) in differences.items():
        flag = "excludes 0" if (lo > 0 or hi < 0) else "contains 0"
        print(f"  {key:<45}{value:>12.1f}   [{lo:.1f}, {hi:.1f}]  {flag}")
    print(f"\nwritten: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())