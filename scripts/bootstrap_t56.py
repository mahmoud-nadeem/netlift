"""Bootstrap the saved T56 Criteo validation predictions."""

import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd
from sklift.metrics import qini_auc_score, uplift_auc_score

from netlift.data.pipeline import load_splits
from netlift.evaluation.contracts import fingerprint_evaluation_set, paired_difference
from netlift.evaluation.metrics import uplift_at_k
from netlift.utils.tracking import tracking_client

CURVE_METRICS = ("qini", "auuc")
PAIRS = (("S", "T"), ("S", "X"), ("T", "X"))


def uplift_results(y, t, row_ids, predictions, n_resamples):
    estimates = {name: {} for name in predictions}
    intervals = {name: {} for name in predictions}
    paired = {f"{a} minus {b}": {} for a, b in PAIRS}
    for percent in (10, 20, 30):
        key = f"uplift_{percent}"
        results = {}
        for name, scores in predictions.items():
            result = uplift_at_k(
                y,
                scores,
                t,
                k=percent / 100,
                strategy="overall",
                row_ids=row_ids,
                dataset="criteo",
                split_name="validation",
                n_resamples=n_resamples,
                confidence_level=0.95,
                seed=42,
            )
            if result.settings.get("ties") != "fractional":
                raise RuntimeError(
                    "The T56 report requires the ADR 0007 evaluation harness."
                )
            estimates[name][key] = result.value
            intervals[name][key] = [result.ci_low, result.ci_high]
            results[name] = result
            print(f"{name}: {key} complete", flush=True)
        for a, b in PAIRS:
            difference = paired_difference(results[a], results[b])
            paired[f"{a} minus {b}"][key] = [difference.ci_low, difference.ci_high]
    return estimates, intervals, paired


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resamples", type=int, required=True)
    parser.add_argument(
        "--s-run-id", required=True, help="MLflow run ID for the S-learner"
    )
    parser.add_argument(
        "--t-run-id", required=True, help="MLflow run ID for the T-learner"
    )
    parser.add_argument(
        "--x-run-id", required=True, help="MLflow run ID for the X-learner"
    )
    args = parser.parse_args()
    if args.resamples < 1:
        parser.error("--resamples must be positive")

    run_ids = {"S": args.s_run_id, "T": args.t_run_id, "X": args.x_run_id}
    client = tracking_client()
    val = load_splits("criteo", target="conversion").validation
    y, t = val.y, val.t
    fingerprint = fingerprint_evaluation_set(y, t, row_ids=val.row_id, dataset="criteo")
    ids = pd.Index(val.row_id)
    predictions = {}
    for name, run_id in run_ids.items():
        run = client.get_run(run_id)
        if run.data.params.get("evaluation_fingerprint") != fingerprint:
            raise ValueError(f"{name}: validation fingerprint mismatch")
        path = client.download_artifacts(run_id, "validation_scores.csv")
        frame = pd.read_csv(path, float_precision="round_trip").set_index("row_id")
        if len(frame) != len(ids) or not frame.index.is_unique:
            raise ValueError(f"{name}: unexpected validation rows")
        score = frame.loc[ids, "score"].to_numpy()
        if not np.isfinite(score).all():
            raise ValueError(f"{name}: invalid scores")
        predictions[name] = score

    start = perf_counter()
    estimates, uplift_intervals, paired_uplift = uplift_results(
        y, t, val.row_id, predictions, args.resamples
    )
    # Preserve the historical Qini and AUUC draws for the published curve intervals.
    rng = np.random.default_rng(42)
    control, treated = np.flatnonzero(t == 0), np.flatnonzero(t == 1)
    samples = {name: np.empty((args.resamples, len(CURVE_METRICS))) for name in run_ids}
    for i in range(args.resamples):
        idx = np.concatenate(
            (
                rng.choice(control, size=control.size, replace=True),
                rng.choice(treated, size=treated.size, replace=True),
            )
        )
        rng.shuffle(idx)
        sample_y, sample_t = y[idx], t[idx]
        for name, score in predictions.items():
            sample_score = score[idx]
            samples[name][i] = (
                qini_auc_score(sample_y, sample_score, sample_t, negative_effect=True),
                uplift_auc_score(sample_y, sample_score, sample_t),
            )
        if i < 3 or (i + 1) % 25 == 0:
            print(f"Bootstrap {i + 1}/{args.resamples}", flush=True)

    elapsed = perf_counter() - start
    print(f"Average seconds per resample: {elapsed / args.resamples:.2f}")
    if args.resamples < 1000:
        print("Timing check only.")
        return

    def intervals(values):
        return dict(
            zip(CURVE_METRICS, np.percentile(values, [2.5, 97.5], axis=0).T.tolist())
        )

    result = {
        "split": "validation",
        "evaluation_fingerprint": fingerprint,
        "run_ids": run_ids,
        "seed": 42,
        "n_resamples": args.resamples,
        "confidence_level": 0.95,
        "uplift_at_k_settings": {"strategy": "overall", "ties": "fractional"},
        "uplift_point_estimates": estimates,
        "intervals": {
            name: intervals(values) | uplift_intervals[name]
            for name, values in samples.items()
        },
        "paired_difference_intervals": {
            f"{a} minus {b}": intervals(samples[a] - samples[b])
            | paired_uplift[f"{a} minus {b}"]
            for a, b in PAIRS
        },
    }
    output = (
        Path(__file__).resolve().parents[1] / "reports" / "t56-bootstrap-results.json"
    )
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Saved: {output.resolve()}")


if __name__ == "__main__":
    main()
