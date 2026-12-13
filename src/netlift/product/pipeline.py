"""Train, evaluate and decide for one campaign: the core of the golden path.

1. Validate the campaign and encode its features (``schema``).
2. Split 60% train, 20% calibration, 20% holdout, stratified on treatment x outcome.
3. Train a T-learner (two LightGBM classifiers) and a response baseline (one LightGBM
   classifier of the outcome, without the treatment) on train.
4. Keep, as the targeting model, whichever of the two has the higher Qini on
   calibration. The holdout part takes no part in the choice: on Criteo's locked test
   split the response model's Qini was higher than every uplift model's (#163), so the
   product does not assume the uplift model wins.
5. Fit the decile table and its verdicts on calibration with the kept model's ranking
   (``netlift.decision``).
6. Report Qini and uplift@20% of both models with within-arm bootstrap intervals on
   holdout (``netlift.evaluation``), both models' uplift curves on holdout
   (scikit-uplift), the decisions' shares, and, for a simulated campaign, how well the
   found segments match the true ones.

The holdout part is passed to ``netlift.evaluation`` as split "validation" (interface 1
knows train, validation and test); the decile table is fitted on a part named
"calibration". Nothing here is ever called "test": that name belongs to the locked
split of ADR 0010.
"""

from __future__ import annotations

import logging
import time
import warnings
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, cast

import numpy as np
import numpy.typing as npt
import pandas as pd
import sklift.metrics as sk_metrics  # type: ignore[import-untyped]
from lightgbm import LGBMClassifier
from scipy.stats import spearmanr
from sklearn.model_selection import train_test_split

from netlift.data.contracts import DatasetName
from netlift.decision.config import DecisionSettings
from netlift.decision.deciles import DecileTable, fit_decile_table, measure_with_edges
from netlift.decision.verdict import Decision, decide
from netlift.evaluation.contracts import MetricResult
from netlift.evaluation.metrics import (
    point_qini_coefficient,
    prepare_inputs,
    qini_coefficient,
    uplift_at_k,
)
from netlift.models.meta_learners import TLearner
from netlift.product.builtin import Campaign, campaign_label
from netlift.product.explain import ACTION_LABELS, action_label, summary_sentence
from netlift.product.schema import (
    ID_COLUMN,
    OUTCOME_COLUMN,
    TREATMENT_COLUMN,
    FeatureEncoder,
    validate_campaign,
)

logger = logging.getLogger(__name__)

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]

SPLIT_SHARES = (0.6, 0.2, 0.2)  # train, calibration, holdout
SPLIT_SEED = 42  # the split's seed
N_RESAMPLES = 200  # bootstrap resamples: lighter than the project's 1,000, for speed
CONFIDENCE_LEVEL = 0.95  # every interval is a 95% percentile interval
BOOTSTRAP_SEED = 42  # the bootstrap's seed
TOP_K = 0.2  # uplift@k reports the top 20% of customers
MIN_CONTROL_EVENTS = 10  # a decile with fewer control conversions gets no verdict
# Fixed, not tuned per campaign. Chosen on the simulated campaign with seed 8 (not the
# reported seed 7) and never on Hillstrom: on seed 8 the rank correlation with the true
# uplift rose from 0.46 (200 trees, 15 leaves, 200 per leaf) to 0.62.
LGBM_PARAMS: dict[str, Any] = {
    "n_estimators": 100,
    "learning_rate": 0.05,
    "num_leaves": 7,
    "min_child_samples": 1000,
    "subsample": 0.8,
    "subsample_freq": 1,
    "colsample_bytree": 0.8,
    "random_state": 42,
    "deterministic": True,
    "force_row_wise": True,
    "verbose": -1,
}
MODEL_NAMES = ("uplift_model", "response_model")  # T-learner, response baseline
MODEL_LABELS = {
    "uplift_model": "Uplift model",
    "response_model": "Purchase likelihood",
}
TARGETING_RULE = (
    "NetLift ranks customers with whichever model had the higher Qini on the "
    "calibration customers; the held-out customers take no part in the choice."
)
MIN_LEAF_SHARE = 20  # small campaigns: a leaf needs at least 1/20 of an arm's rows
MIN_LEAF_FLOOR = 20  # and never fewer than 20 rows
CURVE_POINTS = 50  # the uplift curve is reported at 0%, 2%, ..., 100% contacted
CURVE_SCALE = 1000  # the curve's unit: extra outcomes per 1,000 customers


def lgbm_params(rows: int) -> dict[str, Any]:
    """LGBM_PARAMS, with the leaf size scaled down for campaigns too small for it.

    A model fitted on ``rows`` rows keeps ``min_child_samples`` at 1,000 when it has
    20,000 rows or more; below that, a leaf needs 1/20 of the rows (at least 20), so a
    small upload can still split.
    """
    params = dict(LGBM_PARAMS)
    params["min_child_samples"] = min(
        int(LGBM_PARAMS["min_child_samples"]),
        max(MIN_LEAF_FLOOR, rows // MIN_LEAF_SHARE),
    )
    return params


@dataclass(frozen=True)
class ProductSettings:
    """The pipeline's settings; tests pass fewer resamples."""

    n_resamples: int = N_RESAMPLES
    confidence_level: float = CONFIDENCE_LEVEL
    bootstrap_seed: int = BOOTSTRAP_SEED
    split_seed: int = SPLIT_SEED
    top_k: float = TOP_K
    min_control_events: int = MIN_CONTROL_EVENTS

    def decision_settings(self) -> DecisionSettings:
        """The decision layer's settings with this pipeline's bootstrap."""
        return DecisionSettings(
            min_control_events_per_decile=self.min_control_events,
            n_resamples=self.n_resamples,
            confidence_level=self.confidence_level,
            seed=self.bootstrap_seed,
        )


@dataclass
class Timer:
    """Wall time per phase, in seconds."""

    seconds: dict[str, float] = field(default_factory=dict)

    @contextmanager
    def phase(self, name: str) -> Iterator[None]:
        """Time one phase."""
        start = time.perf_counter()
        try:
            yield
        finally:
            self.seconds[name] = round(time.perf_counter() - start, 3)
            logger.info("phase %s: %.2f s", name, self.seconds[name])


@dataclass(frozen=True)
class Part:
    """One part of the split: positions in the campaign frame, features, t and y."""

    name: str
    positions: IntArray
    X: pd.DataFrame
    t: IntArray
    y: IntArray


@dataclass
class CampaignResult:
    """Everything needed to report, score a new list and plan."""

    campaign: Campaign
    settings: ProductSettings
    encoder: FeatureEncoder
    uplift_model: TLearner
    response_model: LGBMClassifier
    targeting_model: str  # "uplift_model" or "response_model": the kept ranking
    calibration_table: DecileTable  # fitted on the kept model's ranking
    holdout_table: DecileTable
    decisions: tuple[Decision, ...]  # one per decile, from calibration
    holdout: Part
    holdout_scores: dict[str, FloatArray]
    report: dict[str, Any]
    timings: dict[str, float]

    def decision_of(self, deciles: IntArray) -> list[Decision]:
        """The calibration verdict of each decile number (1 = highest ranked)."""
        return [self.decisions[int(d) - 1] for d in deciles]

    def targeting_scores(self, X: pd.DataFrame) -> FloatArray:
        """The kept model's ranking score for encoded customers."""
        if self.targeting_model == "response_model":
            return response_scores(self.response_model, X)
        return self.uplift_model.predict_uplift(X)

    @property
    def holdout_targeting_scores(self) -> FloatArray:
        """The kept model's scores of the holdout customers."""
        return self.holdout_scores[self.targeting_model]


def split_three_ways(t: IntArray, y: IntArray, seed: int) -> dict[str, IntArray]:
    """Positions of train, calibration and holdout, stratified on treatment x outcome."""
    positions = np.arange(len(t))
    cell = t * 2 + y
    train_share, calibration_share, _ = SPLIT_SHARES
    train, rest = train_test_split(
        positions, train_size=train_share, stratify=cell, random_state=seed
    )
    calibration, holdout = train_test_split(
        rest,
        train_size=calibration_share / (1.0 - train_share),
        stratify=cell[rest],
        random_state=seed,
    )
    return {
        "train": np.sort(train).astype(np.int64),
        "calibration": np.sort(calibration).astype(np.int64),
        "holdout": np.sort(holdout).astype(np.int64),
    }


def fit_uplift_model(part: Part) -> TLearner:
    """A T-learner: one LightGBM classifier of the outcome per arm."""
    models = []
    for arm in (0, 1):
        rows = part.t == arm
        model = LGBMClassifier(**lgbm_params(int(rows.sum())))
        model.fit(part.X.loc[rows], part.y[rows])
        models.append(model)
    return TLearner(models[0], models[1], tuple(part.X.columns))


def fit_response_model(part: Part) -> LGBMClassifier:
    """The response baseline: P(outcome) from the features, ignoring the treatment."""
    model = LGBMClassifier(**lgbm_params(len(part.y)))
    model.fit(part.X, part.y)
    return model


def response_scores(model: LGBMClassifier, X: pd.DataFrame) -> FloatArray:
    """The response baseline's probability of the outcome."""
    return np.asarray(model.predict_proba(X), dtype=np.float64)[:, 1]


def choose_targeting_model(
    part: Part, scores: dict[str, FloatArray]
) -> tuple[str, dict[str, float]]:
    """The model with the higher Qini on ``part`` (calibration), and both Qini values.

    scikit-uplift's Qini through ``netlift.evaluation`` (ADR 0001); point values, as
    the choice needs no interval. A tie keeps the uplift model.
    """
    qini: dict[str, float] = {}
    for name in MODEL_NAMES:
        y, score, t = prepare_inputs(
            part.y, scores[name], part.t, require_positive_outcome=True
        )
        qini[name] = point_qini_coefficient(y, score, t)
    kept = (
        "response_model"
        if qini["response_model"] > qini["uplift_model"]
        else "uplift_model"
    )
    logger.info("calibration Qini %s; targeting model: %s", qini, kept)
    return kept, qini


def metric_dict(result: MetricResult) -> dict[str, float]:
    """A metric's point value and interval for the report."""
    return {
        "value": float(result.value),
        "ci_low": float(result.ci_low),
        "ci_high": float(result.ci_high),
    }


def holdout_metrics(
    part: Part, scores: dict[str, FloatArray], dataset: str, settings: ProductSettings
) -> dict[str, dict[str, dict[str, float]]]:
    """Qini and uplift@k of both models on holdout, with bootstrap intervals."""
    common: dict[str, Any] = {
        "n_resamples": settings.n_resamples,
        "confidence_level": settings.confidence_level,
        "seed": settings.bootstrap_seed,
        "split_name": "validation",  # the holdout part, under interface 1's names
        "row_ids": part.positions,
        "dataset": cast(DatasetName, dataset),
    }
    out = {}
    for name in MODEL_NAMES:
        qini = qini_coefficient(part.y, scores[name], part.t, **common)
        at_k = uplift_at_k(part.y, scores[name], part.t, k=settings.top_k, **common)
        out[name] = {"qini": metric_dict(qini), "uplift_at_k": metric_dict(at_k)}
    return out


def uplift_curves(
    part: Part, scores: dict[str, FloatArray], n_points: int = CURVE_POINTS
) -> dict[str, Any]:
    """Both models' uplift curves on holdout, and the random line, on a share grid.

    scikit-uplift's ``uplift_curve`` gives, after the top x customers, (treated rate -
    control rate among them) x x: the extra outcomes the contact caused among them. It
    is rescaled to extra outcomes per 1,000 customers of the holdout, so campaigns of
    any size read alike. Random targeting is the straight line to the same end point.
    """
    grid = np.linspace(0.0, 1.0, n_points + 1)
    n_rows = float(part.y.size)
    curves: dict[str, Any] = {
        "share_contacted": [round(float(g), 4) for g in grid],
        "unit": f"extra outcomes per {CURVE_SCALE:,} customers",
    }
    end = 0.0
    for name in MODEL_NAMES:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            x, values = sk_metrics.uplift_curve(part.y, scores[name], part.t)
        curve = np.interp(
            grid * n_rows,
            np.asarray(x, dtype=np.float64),
            np.asarray(values, dtype=np.float64),
        )
        scaled = curve / n_rows * CURVE_SCALE
        curves[name] = [round(float(v), 4) for v in scaled]
        end = float(scaled[-1])
    curves["random"] = [round(float(g) * end, 4) for g in grid]
    return curves


def truth_block(
    campaign: Campaign,
    part: Part,
    scores: dict[str, FloatArray],
    deciles: IntArray,
    recommendations: Sequence[str],
    top_k: float,
) -> dict[str, Any] | None:
    """How well the found segments match the true ones; simulated campaigns only."""
    if campaign.truth is None:
        return None
    ids = campaign.frame[ID_COLUMN].to_numpy()[part.positions]
    truth = campaign.truth.set_index(ID_COLUMN).loc[ids]
    true_uplift = truth["true_uplift"].to_numpy(dtype=np.float64)
    frame = pd.DataFrame(
        {
            "segment": truth["segment"].to_numpy(),
            "true_uplift": true_uplift,
            "decile": deciles,
            "recommendation": list(recommendations),
        }
    )
    n_top = max(1, int(len(frame) * top_k))
    top: dict[str, float] = {}
    rank_correlation: dict[str, float] = {}
    for name in MODEL_NAMES:
        order = np.argsort(-scores[name], kind="stable")[:n_top]
        top[name] = float(true_uplift[order].mean())
        rank_correlation[name] = float(spearmanr(scores[name], true_uplift).statistic)
    segments = []
    for segment, rows in frame.groupby("segment"):
        shares = rows["recommendation"].value_counts(normalize=True)
        segments.append(
            {
                "segment": str(segment),
                "customers": len(rows),
                "true_uplift": float(rows["true_uplift"].mean()),
                "contact": float(shares.get("contact", 0.0)),
                "suppress": float(shares.get("suppress", 0.0)),
                "no_action": float(shares.get("no_action", 0.0)),
            }
        )
    by_decile = frame.groupby("decile")["true_uplift"].mean()
    return {
        "mean_true_uplift": float(true_uplift.mean()),
        "mean_true_uplift_in_top_k": top,
        "rank_correlation_with_true_uplift": rank_correlation,
        "segments": segments,
        "true_uplift_by_decile": [
            {"decile": int(d), "true_uplift": float(v)} for d, v in by_decile.items()
        ],
    }


def decision_shares(recommendations: Sequence[str]) -> dict[str, float]:
    """Share of customers per recommendation."""
    counts = pd.Series(list(recommendations)).value_counts(normalize=True)
    return {
        name: float(counts.get(name, 0.0))
        for name in ("contact", "suppress", "no_action")
    }


def run_campaign(
    campaign: Campaign, settings: ProductSettings | None = None
) -> CampaignResult:
    """Validate, split, train, evaluate and decide; return the result and its report."""
    settings = settings or ProductSettings()
    timer = Timer()
    total_start = time.perf_counter()
    frame = campaign.frame
    with timer.phase("validate_and_encode"):
        validate_campaign(frame, max_rows=None)  # upload limits apply in the API
        encoder = FeatureEncoder.fit(frame)
        X = encoder.transform(frame)
        t = frame[TREATMENT_COLUMN].to_numpy(dtype=np.int64)
        y = frame[OUTCOME_COLUMN].to_numpy(dtype=np.int64)
    with timer.phase("split"):
        positions = split_three_ways(t, y, settings.split_seed)
        parts = {
            name: Part(
                name, rows, X.iloc[rows].reset_index(drop=True), t[rows], y[rows]
            )
            for name, rows in positions.items()
        }
    with timer.phase("train_uplift_model"):
        uplift_model = fit_uplift_model(parts["train"])
    with timer.phase("train_response_model"):
        response_model = fit_response_model(parts["train"])
    with timer.phase("score"):
        calibration = parts["calibration"]
        calibration_scores = {
            "uplift_model": uplift_model.predict_uplift(calibration.X),
            "response_model": response_scores(response_model, calibration.X),
        }
        holdout = parts["holdout"]
        holdout_scores = {
            "uplift_model": uplift_model.predict_uplift(holdout.X),
            "response_model": response_scores(response_model, holdout.X),
        }
    with timer.phase("choose_model"):
        kept, calibration_qini = choose_targeting_model(calibration, calibration_scores)
    with timer.phase("deciles_and_verdicts"):
        calibration_table = fit_decile_table(
            calibration_scores[kept],
            calibration.y,
            calibration.t,
            settings.decision_settings(),
            split_name="calibration",
        )
        decisions = tuple(
            decide(
                row.ci_low, row.ci_high, row.control_events, settings.min_control_events
            )
            for row in calibration_table.rows
        )
        holdout_table = measure_with_edges(
            calibration_table,
            holdout_scores[kept],
            holdout.y,
            holdout.t,
            split_name="holdout",
        )
    with timer.phase("holdout_metrics"):
        metrics = holdout_metrics(holdout, holdout_scores, campaign.dataset, settings)
    with timer.phase("curves"):
        curves = uplift_curves(holdout, holdout_scores)
    holdout_deciles = calibration_table.decile_of(holdout_scores[kept])
    recommendations = [decisions[int(d) - 1].recommendation for d in holdout_deciles]
    with timer.phase("truth"):
        truth = truth_block(
            campaign,
            holdout,
            holdout_scores,
            holdout_deciles,
            recommendations,
            settings.top_k,
        )
    timer.seconds["total"] = round(time.perf_counter() - total_start, 3)
    report = build_report(
        campaign,
        settings,
        encoder,
        {name: part.positions.size for name, part in parts.items()},
        t,
        y,
        metrics,
        curves,
        targeting_block(kept, calibration_qini),
        calibration_table,
        holdout_table,
        decisions,
        decision_shares(recommendations),
        truth,
        timer.seconds,
    )
    return CampaignResult(
        campaign=campaign,
        settings=settings,
        encoder=encoder,
        uplift_model=uplift_model,
        response_model=response_model,
        targeting_model=kept,
        calibration_table=calibration_table,
        holdout_table=holdout_table,
        decisions=decisions,
        holdout=holdout,
        holdout_scores=holdout_scores,
        report=report,
        timings=timer.seconds,
    )


def targeting_block(kept: str, calibration_qini: dict[str, float]) -> dict[str, Any]:
    """The report's account of which model NetLift targets with, and why."""
    return {
        "kept": kept,
        "label": MODEL_LABELS[kept],
        "calibration_qini": calibration_qini,
        "rule": TARGETING_RULE,
    }


def build_report(
    campaign: Campaign,
    settings: ProductSettings,
    encoder: FeatureEncoder,
    split_rows: dict[str, int],
    t: IntArray,
    y: IntArray,
    metrics: dict[str, dict[str, dict[str, float]]],
    curves: dict[str, Any],
    targeting: dict[str, Any],
    calibration_table: DecileTable,
    holdout_table: DecileTable,
    decisions: tuple[Decision, ...],
    shares: dict[str, float],
    truth: dict[str, Any] | None,
    timings: dict[str, float],
) -> dict[str, Any]:
    """The JSON report: data, split, models, curves, deciles, decisions and truth."""
    deciles = []
    for calibration_row, holdout_row, decision in zip(
        calibration_table.rows, holdout_table.rows, decisions, strict=True
    ):
        deciles.append(
            {
                "decile": calibration_row.decile,
                "calibration": {
                    "uplift": calibration_row.uplift,
                    "ci_low": calibration_row.ci_low,
                    "ci_high": calibration_row.ci_high,
                    "control_events": calibration_row.control_events,
                },
                "holdout": {
                    "uplift": holdout_row.uplift,
                    "ci_low": holdout_row.ci_low,
                    "ci_high": holdout_row.ci_high,
                    "rows": holdout_row.rows,
                },
                "verdict": decision.verdict,
                "recommendation": decision.recommendation,
                "action_label": action_label(decision.recommendation),
                "segment_label": decision.segment_label,
            }
        )
    report: dict[str, Any] = {
        "campaign": campaign.name,
        "campaign_label": campaign_label(campaign.name),
        "dataset": campaign.dataset,
        "outcome_label": campaign.outcome_label,
        "data": {
            "rows": len(t),
            "treated": int(t.sum()),
            "control": int(len(t) - t.sum()),
            "outcome_rate": {
                "treated": float(y[t == 1].mean()),
                "control": float(y[t == 0].mean()),
            },
            "feature_columns": encoder.input_columns,
            "encoded_features": len(encoder.output_columns),
        },
        "split": {
            "rows": split_rows,
            "shares": dict(zip(("train", "calibration", "holdout"), SPLIT_SHARES)),
            "stratified_on": "treatment x outcome",
            "seed": settings.split_seed,
        },
        "bootstrap": {
            "n_resamples": settings.n_resamples,
            "confidence_level": settings.confidence_level,
            "seed": settings.bootstrap_seed,
            "within_arm": True,
        },
        "top_k": settings.top_k,
        "targeting_model": targeting,
        "model_labels": dict(MODEL_LABELS),
        "models": metrics,
        "uplift_curve": curves,
        "deciles": deciles,
        "decisions": shares,
        "decision_labels": dict(ACTION_LABELS),
        "truth": truth,
        "timings_seconds": timings,
    }
    report["summary"] = summary_sentence(report)
    return report
