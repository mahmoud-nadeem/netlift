"""Scoring log (T60): every score is stored with its model version and scoring run.

Implements the logging side of the T48 schema (``docs/design/data-model.md``).
``log_scoring_run`` takes the ``ScoringResponse`` objects produced by the scorer
and writes one ``scoring_run`` row plus one ``score`` row per customer.

The run row is committed first with status ``running``. If storing the scores
fails, the scores are rolled back and the run is marked ``failed`` (so a failed
attempt stays visible in the audit trail), then the error is re-raised.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from netlift.api.schema import ScoringResponse
from netlift.db.models import ModelVersion, Score, ScoringRun
from netlift.utils.errors import ContractError

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


def _to_row(
    scoring_run_id: uuid.UUID, response: ScoringResponse, snapshot_id: uuid.UUID
) -> Score:
    """Convert one scoring response into a ``score`` row."""
    return Score(
        scoring_run_id=scoring_run_id,
        customer_id=response.customer_id,
        snapshot_id=snapshot_id,
        uplift_score=response.uplift_score,
        uplift_ci_lo=response.uplift_ci_95[0],
        uplift_ci_hi=response.uplift_ci_95[1],
        decile=response.decile,
        segment_label=response.segment_label,
        expected_incremental_profit=Decimal(str(response.expected_incremental_profit)),
        recommendation=response.recommendation,
        verdict=response.verdict,
        top_drivers=[
            {"feature": driver.feature, "contribution": driver.contribution}
            for driver in response.top_drivers
        ],
        scored_at=response.scored_at,
    )


def _check_inputs(
    responses: Sequence[ScoringResponse], snapshot_ids: Mapping[str, uuid.UUID]
) -> str:
    """Validate the batch and return its single model version label."""
    if not responses:
        raise ContractError("Nothing to log: the list of responses is empty.")
    labels = {response.model_version for response in responses}
    if len(labels) != 1:
        raise ContractError(
            f"A scoring run uses exactly one model version; got {sorted(labels)}."
        )
    customer_ids = [response.customer_id for response in responses]
    if len(set(customer_ids)) != len(customer_ids):
        raise ContractError(
            "A scoring run holds one score per customer; found duplicates."
        )
    missing = sorted(set(customer_ids) - set(snapshot_ids))
    if missing:
        raise ContractError(f"No snapshot given for customers: {missing[:5]}.")
    return next(iter(labels))


def _get_run(session: Session, run_id: uuid.UUID) -> ScoringRun:
    """Load a scoring run that this module just created."""
    run = session.get(ScoringRun, run_id)
    if run is None:
        raise RuntimeError(f"Scoring run {run_id} disappeared from the database.")
    return run


def log_scoring_run(
    session: Session,
    *,
    campaign_id: uuid.UUID,
    responses: Sequence[ScoringResponse],
    snapshot_ids: Mapping[str, uuid.UUID],
) -> uuid.UUID:
    """Log one scoring run and all its scores; return the ``scoring_run_id``.

    ``snapshot_ids`` maps each ``customer_id`` to the snapshot whose features
    were scored. The model version must already be registered in
    ``model_version``. The function commits the session.
    """
    label = _check_inputs(responses, snapshot_ids)
    model = session.scalar(
        select(ModelVersion).where(ModelVersion.version_label == label)
    )
    if model is None:
        raise ContractError(f"Model version {label!r} is not registered.")

    run_id = uuid.uuid4()
    session.add(
        ScoringRun(
            scoring_run_id=run_id,
            campaign_id=campaign_id,
            model_version_id=model.model_version_id,
            status="running",
            started_at=_now(),
        )
    )
    session.commit()
    logger.info(
        "Scoring run %s started (model %s, %d customers).",
        run_id,
        label,
        len(responses),
    )

    try:
        session.add_all(
            _to_row(run_id, response, snapshot_ids[response.customer_id])
            for response in responses
        )
        run = _get_run(session, run_id)
        run.status = "succeeded"
        run.n_scored = len(responses)
        run.finished_at = _now()
        session.commit()
    except Exception:
        session.rollback()
        run = _get_run(session, run_id)
        run.status = "failed"
        run.finished_at = _now()
        session.commit()
        logger.exception("Scoring run %s failed; its scores were rolled back.", run_id)
        raise

    logger.info("Scoring run %s succeeded (%d scores).", run_id, len(responses))
    return run_id
