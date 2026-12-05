"""T44 / KPI K1: uplift policy versus response-model policy at equal budget.

Protocol: docs/decisions/0008-k1-comparison-protocol.md. Criteo, target
``conversion``, validation split only (the test split stays locked until T70).

Both policies contact the same top ``k`` fraction of the validation rows, each
ranked by its own score, with no suppression and no abstention. Incremental
conversions are ``point_uplift_at_k(..., strategy="overall") * contacts``
(tie-aware, ``netlift.evaluation.metrics``, PR #130), with
``contacts = int(k * N)``, using each row's recorded arm. The interval is the
within-arm percentile bootstrap of ``contracts.py``; both policies run on the
same resamples, and ``paired_difference`` refuses to compare them otherwise.

Usage (from the repo root)::

    python scripts/run_k1_comparison.py \\
        --uplift-dir data/processed/t57-k1/t_learner \\
        --k1-input data/processed/t57-k1/k1-input.json \\
        --response-dir <extracted criteo-conversion-log_loss bundle> \\
        --response-scores-sha256 <sha> --response-outcomes-sha256 <sha> \\
        --response-manifest-sha256 <sha>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pandas as pd

from netlift.data.contracts import DatasetName, SplitName
from netlift.evaluation.contracts import (
    MetricResult,
    fingerprint_evaluation_set,
    paired_difference,
)
from netlift.evaluation.metrics import (
    check_bootstrap_arguments,
    evaluate_on_resamples,
    point_uplift_at_k,
    prepare_inputs,
)
from netlift.utils.errors import ContractError
from netlift.utils.tracking import git_commit, git_dirty

# --- Protocol constants: fixed by ADR 0008 ----------------------------------
PROTOCOL_PATH = "docs/decisions/0008-k1-comparison-protocol.md"
DATASET: DatasetName = "criteo"
SPLIT_NAME: SplitName = "validation"
TARGET = "conversion"
K = 0.2
N_RESAMPLES = 1000
CONFIDENCE_LEVEL = 0.95
SEED = 42
METRIC_NAME = "incremental_conversions_at_k"
METRIC_LIBRARY = "netlift"
METRIC_LIBRARY_VERSION = "T44-ADR0008"
# How point_uplift_at_k treats ties at the selection boundary (PR #130).
# Recorded in the result file; not an argument of the function.
TIES = "fractional"
# Absolute tolerance on the treated-minus-control rate, before scaling to contacts.
CROSSCHECK_TOLERANCE = 1e-12

UPLIFT_RUN_ID = "b2a649d9dc764345813be16ef7276dfb"
# SHA-256 values published in issue #56 for Mahmoud's T-learner K1 input.
EXPECTED_UPLIFT_SHA256: dict[str, str] = {
    "validation_scores.parquet": (
        "cd71ea42fde9dd193f694e889895415840384c54c153bcacc91dbe03e0f4d24a"
    ),
    "validation_outcomes.parquet": (
        "acc1fb171ad5d180845a63bedb187be17e74b6e0f5a40a154705e5ee4ff043c0"
    ),
    "manifest.json": (
        "e7e4e911a74db3b4dc3959b28578499f189f2b30f304d8e53a0f51b4915f4985"
    ),
}
EXPECTED_K1_INPUT_SHA256 = (
    "e91d6281d4c18136297f5b13f3133fbfb7891da52f718a935cc37abe6c6ff5c6"
)

IntArray = npt.NDArray[np.int64]
FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True)
class Bundle:
    """One policy's validation scores aligned with the recorded outcomes."""

    label: str
    row_id: IntArray
    score: FloatArray
    y: IntArray
    t: IntArray
    manifest: Mapping[str, object]


# --------------------------------------------------------------------------- #
# Integrity checks
# --------------------------------------------------------------------------- #


def sha256_of(path: Path) -> str:
    """SHA-256 of a file, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def require_sha256(path: Path, expected: str) -> None:
    """Raise unless ``path`` hashes to ``expected``."""
    actual = sha256_of(path)
    if actual != expected.lower():
        raise ContractError(
            f"{path}: SHA-256 {actual} does not match the expected {expected}. "
            "Re-fetch the bundle; do not run K1 on files that differ."
        )


def check_common_manifest(manifest: Mapping[str, object], label: str) -> None:
    """Raise unless the manifest is Criteo, conversion, validation, test closed."""
    expected = {
        "dataset": DATASET,
        "target": TARGET,
        "split_name": SPLIT_NAME,
        "tuned": True,
        "test_split_opened": False,
    }
    wrong = {
        key: manifest.get(key)
        for key, want in expected.items()
        if manifest.get(key) != want
    }
    if wrong:
        raise ContractError(
            f"{label} manifest violates the K1 protocol: {wrong} (required {expected})."
        )


def check_uplift_manifest(manifest: Mapping[str, object]) -> None:
    """The K1 uplift input must be the tuned T-learner with uplift scores."""
    check_common_manifest(manifest, "uplift")
    expected = {
        "role": "k1_uplift_model",
        "family": "t_learner",
        "score_kind": "uplift",
    }
    wrong = {k: manifest.get(k) for k, v in expected.items() if manifest.get(k) != v}
    if wrong:
        raise ContractError(f"uplift manifest is not the K1 T-learner: {wrong}.")


def check_response_manifest(manifest: Mapping[str, object]) -> None:
    """The baseline must be a response model, never an uplift model.

    A bundle whose manifest says ``score_kind: uplift`` (for example the
    X-learner sensitivity bundle) would turn K1 into uplift-versus-uplift.
    """
    check_common_manifest(manifest, "response")

    # Use 'in' to distinguish a missing key from an explicit null value
    if "score_kind" in manifest:
        if manifest["score_kind"] != "response":
            raise ContractError(
                f"response manifest has score_kind={manifest['score_kind']!r}. "
                "K1's baseline must be the tuned response model (score_kind 'response')."
            )
    else:
        if manifest.get("baseline") != "response-model-tuned":
            raise ContractError(
                f"response manifest has no score_kind and baseline={manifest.get('baseline')!r}, "
                "expected exactly 'response-model-tuned'."
            )


def check_k1_input(k1_input: Mapping[str, object]) -> None:
    """The K1 input file must name the agreed T-learner run and a closed test split."""
    runs = k1_input.get("runs")
    run = runs.get("k1_uplift_model") if isinstance(runs, dict) else None
    run_id = run.get("run_id") if isinstance(run, dict) else None
    if run_id != UPLIFT_RUN_ID:
        raise ContractError(
            f"k1-input.json names uplift run {run_id!r}, expected {UPLIFT_RUN_ID}."
        )
    if k1_input.get("test_split_opened") is not False:
        raise ContractError("k1-input.json does not state test_split_opened=false.")


# --------------------------------------------------------------------------- #
# Alignment
# --------------------------------------------------------------------------- #


def align_bundle(
    label: str,
    scores: pd.DataFrame,
    outcomes: pd.DataFrame,
    manifest: Mapping[str, object],
) -> Bundle:
    """Merge scores and outcomes strictly on ``row_id`` and sort by it.

    Raises on missing columns, duplicate ids, a row present in only one file,
    non-binary ``y``/``t``, or non-finite scores.
    """
    for frame, columns, name in (
        (scores, ("row_id", "score"), "scores"),
        (outcomes, ("row_id", "y", "t"), "outcomes"),
    ):
        missing = [c for c in columns if c not in frame.columns]
        if missing:
            raise ContractError(f"{label} {name} lack column(s) {missing}.")
    for frame, name in ((scores, "scores"), (outcomes, "outcomes")):
        if frame["row_id"].duplicated().any():
            raise ContractError(f"{label} {name} repeat a row_id.")
    merged = outcomes[["row_id", "y", "t"]].merge(
        scores[["row_id", "score"]],
        on="row_id",
        how="outer",
        validate="one_to_one",
        indicator=True,
    )
    unmatched = int((merged["_merge"] != "both").sum())
    if unmatched:
        raise ContractError(
            f"{label}: {unmatched} row_id(s) appear in only one of scores/outcomes."
        )
    merged = merged.sort_values("row_id", kind="stable").reset_index(drop=True)
    if merged[["y", "t", "score"]].isna().any().any():
        raise ContractError(f"{label}: missing values in y, t or score.")
    y = merged["y"].to_numpy(dtype=np.int64)
    t = merged["t"].to_numpy(dtype=np.int64)
    score = merged["score"].to_numpy(dtype=np.float64)
    # Validates binary y/t, finite scores and both arms; K1 needs a positive outcome.
    prepare_inputs(y, score, t, require_positive_outcome=True)
    return Bundle(
        label=label,
        row_id=merged["row_id"].to_numpy(dtype=np.int64),
        score=score,
        y=y,
        t=t,
        manifest=manifest,
    )


def require_same_evaluation_set(first: Bundle, second: Bundle) -> None:
    """Raise unless both bundles hold identical row ids, outcomes and arms."""
    for name in ("row_id", "y", "t"):
        if not np.array_equal(getattr(first, name), getattr(second, name)):
            raise ContractError(
                f"{first.label} and {second.label} differ in '{name}' after "
                "alignment on row_id; K1 needs the identical evaluation set."
            )


# --------------------------------------------------------------------------- #
# The K1 metric
# --------------------------------------------------------------------------- #


def n_contacts(n_rows: int, k: float) -> int:
    """Rows the policy contacts: ``int(k * n_rows)`` (ADR 0008, decision 2)."""
    return int(k * n_rows)


def incremental_conversions_at_k(
    y: IntArray, score: FloatArray, t: IntArray, *, k: float
) -> float:
    """Incremental conversions among the top ``k`` fraction ranked by ``score``.

    ``point_uplift_at_k(strategy="overall")`` is the tie-aware treated-minus-
    control conversion rate inside the selection (PR #130); multiplying by the
    number of contacts gives incremental conversions. The same function ranks
    and selects for both policies and for every bootstrap resample. No other
    ranking (argsort, argpartition) is used here, so no selection can disagree
    with the tie-aware one.
    """
    contacts = n_contacts(len(y), k)
    if contacts < 1:
        raise ContractError(f"k={k} selects no rows from {len(y)} rows.")
    rate = point_uplift_at_k(y, score, t, k=k, strategy="overall")
    if not np.isfinite(rate):
        raise ContractError(
            "The weighted top k selection needs a positive weight in each treatment arm."
        )
    return float(rate) * contacts


def policy_metric(
    bundle: Bundle,
    *,
    k: float = K,
    n_resamples: int = N_RESAMPLES,
    confidence_level: float = CONFIDENCE_LEVEL,
    seed: int = SEED,
) -> MetricResult:
    """K1 metric for one policy as a frozen-contract ``MetricResult``.

    The resample indices depend only on ``t``, ``n_resamples`` and ``seed``, so
    two bundles with the same ``t`` are scored on the same resamples. Each
    resample re-ranks its own rows, as uplift@k does.
    """
    if isinstance(k, bool) or not 0.0 < k < 1.0:
        raise ContractError(
            f"k must be a fraction strictly between 0 and 1, got {k!r}."
        )
    check_bootstrap_arguments(n_resamples, confidence_level, seed, SPLIT_NAME)
    evaluation_fingerprint = fingerprint_evaluation_set(
        bundle.y, bundle.t, row_ids=bundle.row_id, dataset=DATASET
    )
    value = incremental_conversions_at_k(bundle.y, bundle.score, bundle.t, k=k)

    def evaluate(_number: int, indices: IntArray) -> float:
        return incremental_conversions_at_k(
            bundle.y[indices], bundle.score[indices], bundle.t[indices], k=k
        )

    resamples, resample_fingerprint = evaluate_on_resamples(
        bundle.t, n_resamples, seed, evaluate
    )
    tail = (1.0 - confidence_level) / 2.0 * 100.0
    low, high = np.percentile(resamples, [tail, 100.0 - tail])
    return MetricResult(
        name=METRIC_NAME,
        value=value,
        ci_low=float(low),
        ci_high=float(high),
        confidence_level=confidence_level,
        n_resamples=n_resamples,
        seed=seed,
        library=METRIC_LIBRARY,
        library_version=METRIC_LIBRARY_VERSION,
        resamples=tuple(resamples),
        resample_fingerprint=resample_fingerprint,
        evaluation_fingerprint=evaluation_fingerprint,
        split_name=SPLIT_NAME,
        settings={
            "k": k,
            "strategy": "overall",
            "ties": TIES,
            "n_contacts": n_contacts(len(bundle.y), k),
        },
    )


def crosscheck_gap(bundle: Bundle, conversions: float, *, k: float) -> float:
    """Check against scikit-uplift or independent arm totals for a split tie."""
    from sklift.metrics import uplift_at_k as sklift_uplift_at_k

    contacts = n_contacts(len(bundle.y), k)
    ranked = np.sort(bundle.score)[::-1]
    if ranked[contacts - 1] == ranked[contacts]:
        cutoff = ranked[contacts - 1]
        above = bundle.score > cutoff
        tied = bundle.score == cutoff
        share = (contacts - np.count_nonzero(above)) / np.count_nonzero(tied)
        rates = []
        for arm in (1, 0):
            full = above & (bundle.t == arm)
            partial = tied & (bundle.t == arm)
            count = np.count_nonzero(full) + share * np.count_nonzero(partial)
            if count == 0:
                raise ContractError(
                    "The reference selection has an empty treatment arm."
                )
            rates.append(
                (bundle.y[full].sum() + share * bundle.y[partial].sum()) / count
            )
        reference = rates[0] - rates[1]
    else:
        reference = float(
            sklift_uplift_at_k(
                y_true=bundle.y,
                uplift=bundle.score,
                treatment=bundle.t,
                strategy="overall",
                k=k,
            )
        )
    return float(abs(conversions / contacts - reference))


def verdict(difference: MetricResult) -> str:
    """The K1 reading of the paired difference (uplift minus response)."""
    if difference.ci_low > 0.0:
        return "UPLIFT_BETTER: interval excludes zero in favour of uplift (K1 success condition met)"
    if difference.ci_high < 0.0:
        return "RESPONSE_BETTER: interval excludes zero in favour of the response model (reportable finding; K1 not met)"
    return "INCONCLUSIVE: interval contains zero (reportable finding; K1 not met)"


# --------------------------------------------------------------------------- #
# I/O
# --------------------------------------------------------------------------- #


def read_json(path: Path) -> dict[str, object]:
    """Read a JSON object."""
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ContractError(f"{path} is not a JSON object.")
    return data


def load_bundle(
    directory: Path, label: str, *, expected_sha256: Mapping[str, str]
) -> Bundle:
    """Verify hashes, then read and align one bundle directory."""
    for name, digest in expected_sha256.items():
        require_sha256(directory / name, digest)
    manifest = read_json(directory / "manifest.json")
    scores = pd.read_parquet(directory / "validation_scores.parquet")
    outcomes = pd.read_parquet(directory / "validation_outcomes.parquet")
    return align_bundle(label, scores, outcomes, manifest)


def format_result(
    uplift: MetricResult, response: MetricResult, difference: MetricResult
) -> str:
    """The K1 table as Markdown, for reports/central-comparison.md."""
    pct = f"{difference.confidence_level:.0%}"

    def row(label: str, result: MetricResult) -> str:
        return (
            f"| {label} | {result.value:,.1f} | "
            f"[{result.ci_low:,.1f}, {result.ci_high:,.1f}] |"
        )

    return "\n".join(
        [
            f"| Policy | Incremental conversions | {pct} CI |",
            "| --- | ---: | --- |",
            row("Uplift (T-learner)", uplift),
            row("Response model", response),
            row("Difference (uplift - response)", difference),
        ]
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Command-line arguments."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--uplift-dir", type=Path, required=True)
    parser.add_argument("--k1-input", type=Path, required=True)
    parser.add_argument("--response-dir", type=Path, required=True)
    parser.add_argument("--response-scores-sha256", required=True)
    parser.add_argument("--response-outcomes-sha256", required=True)
    parser.add_argument("--response-manifest-sha256", required=True)
    parser.add_argument("--output", type=Path, default=Path("reports/k1-result.json"))
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run K1 and print the result."""
    args = parse_args(argv)
    code_commit = git_commit()
    working_tree_dirty = git_dirty()

    require_sha256(args.k1_input, EXPECTED_K1_INPUT_SHA256)
    check_k1_input(read_json(args.k1_input))

    uplift = load_bundle(
        args.uplift_dir, "uplift", expected_sha256=EXPECTED_UPLIFT_SHA256
    )
    check_uplift_manifest(uplift.manifest)

    response_manifest = read_json(args.response_dir / "manifest.json")
    check_response_manifest(response_manifest)  # before spending time on 2.8M rows
    response = load_bundle(
        args.response_dir,
        "response",
        expected_sha256={
            "validation_scores.parquet": args.response_scores_sha256,
            "validation_outcomes.parquet": args.response_outcomes_sha256,
            "manifest.json": args.response_manifest_sha256,
        },
    )
    require_same_evaluation_set(uplift, response)
    if np.array_equal(uplift.score, response.score):
        raise ContractError("Both policies carry identical scores; wrong bundle.")

    print(
        f"Rows: {len(uplift.y):,} | k={K} | contacts={n_contacts(len(uplift.y), K):,}"
    )
    print(f"Resamples: {N_RESAMPLES} | seed={SEED} | this takes several minutes.")
    uplift_result = policy_metric(uplift)
    response_result = policy_metric(response)
    for bundle, result in ((uplift, uplift_result), (response, response_result)):
        gap = crosscheck_gap(bundle, result.value, k=K)
        print(f"{bundle.label}: uplift@k cross-check gap = {gap:.2e}")
        if not np.isfinite(gap) or gap > CROSSCHECK_TOLERANCE:
            raise ContractError(
                f"{bundle.label}: uplift@k cross-check failed (gap {gap:.2e})."
            )
    difference = paired_difference(uplift_result, response_result)

    print()
    print(format_result(uplift_result, response_result, difference))
    print()
    print(
        f"K1 difference: {difference.value:,.1f} incremental conversions "
        f"(95% CI [{difference.ci_low:,.1f}, {difference.ci_high:,.1f}])"
    )
    print(f"Excludes zero: {difference.ci_low > 0 or difference.ci_high < 0}")
    print(f"Verdict: {verdict(difference)}")
    print(
        "Preliminary M4 result on the validation split; the champion is "
        "confirmed once on the locked test split at T70."
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "protocol": PROTOCOL_PATH,
        "code_commit": code_commit,
        "git_dirty": working_tree_dirty,
        "dataset": DATASET,
        "target": TARGET,
        "split_name": SPLIT_NAME,
        "k": K,
        "selection": "int(k * N) contacts; tie-aware point_uplift_at_k (PR #130)",
        "ties": TIES,
        "n_rows": len(uplift.y),
        "n_contacts": n_contacts(len(uplift.y), K),
        "n_resamples": N_RESAMPLES,
        "seed": SEED,
        "confidence_level": CONFIDENCE_LEVEL,
        "resample_fingerprint": difference.resample_fingerprint,
        "evaluation_fingerprint": difference.evaluation_fingerprint,
        "uplift": {
            "run_id": UPLIFT_RUN_ID,
            "value": uplift_result.value,
            "ci": [uplift_result.ci_low, uplift_result.ci_high],
        },
        "response": {
            "value": response_result.value,
            "ci": [response_result.ci_low, response_result.ci_high],
            "manifest": dict(response.manifest),
        },
        "difference": {
            "value": difference.value,
            "ci": [difference.ci_low, difference.ci_high],
        },
        "verdict": verdict(difference),
        "test_split_opened": False,
    }
    args.output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
