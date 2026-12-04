"""Tests for the scoring log (T60), run on SQLite with foreign keys switched on."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from netlift.api.schema import Driver, ScoringResponse
from netlift.db.models import (
    Base,
    Campaign,
    CustomerSnapshot,
    ModelVersion,
    ReplayScenario,
    Score,
    ScoringRun,
)
from netlift.db.scoring_log import log_scoring_run
from netlift.utils.errors import ContractError

LABEL = "netlift-xlearner-2026.11.03"
NOW = datetime(2026, 11, 3, 12, 0, tzinfo=UTC)


@pytest.fixture
def session():
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def _foreign_keys_on(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


@pytest.fixture
def seeded(session):
    """A Hillstrom scenario and campaign, a model, and Hillstrom snapshots."""
    scenario_id, campaign_id, model_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    snapshot_ids = {cid: uuid.uuid4() for cid in ("c_001", "c_002")}
    session.add_all(
        [
            ReplayScenario(
                replay_scenario_id=scenario_id,
                name="demo",
                dataset="hillstrom",
                cost_per_contact=Decimal(1),
                margin=Decimal(10),
                budget=Decimal(1000),
                split_seed=42,
            ),
            ModelVersion(
                model_version_id=model_id,
                version_label=LABEL,
                model_family="xlearner",
                mlflow_run_id="run-1",
                stage="registered",
                evaluation_summary={},
                trained_at=NOW,
            ),
            *[
                CustomerSnapshot(
                    snapshot_id=snapshot_id,
                    dataset="hillstrom",
                    customer_id=cid,
                    as_of_date=date(2026, 11, 3),
                    features={"recency": 3},
                )
                for cid, snapshot_id in snapshot_ids.items()
            ],
        ]
    )
    session.commit()
    # The campaign has a foreign key to the scenario, so it is saved after it.
    session.add(
        Campaign(
            campaign_id=campaign_id,
            replay_scenario_id=scenario_id,
            dataset="hillstrom",
            state="defined",
        )
    )
    session.commit()
    return campaign_id, model_id, snapshot_ids


def make_response(customer_id: str, label: str = LABEL) -> ScoringResponse:
    return ScoringResponse(
        customer_id=customer_id,
        model_version=label,
        uplift_score=0.03,
        uplift_ci_95=(0.01, 0.05),
        decile=10,
        segment_label="persuadable",
        expected_incremental_profit=2.5,
        recommendation="contact",
        verdict="confident",
        top_drivers=(Driver("recency", 0.02),),
        scored_at=NOW,
    )


def test_every_score_is_logged_with_run_and_model_version(session, seeded):
    campaign_id, model_id, snapshot_ids = seeded
    run_id = log_scoring_run(
        session,
        campaign_id=campaign_id,
        responses=[make_response("c_001"), make_response("c_002")],
        snapshot_ids=snapshot_ids,
    )
    run = session.get(ScoringRun, run_id)
    assert run.status == "succeeded"
    assert run.n_scored == 2
    assert run.model_version_id == model_id
    assert run.dataset == "hillstrom"
    scores = session.scalars(select(Score).where(Score.scoring_run_id == run_id)).all()
    assert {score.customer_id for score in scores} == {"c_001", "c_002"}
    assert {score.dataset for score in scores} == {"hillstrom"}
    assert scores[0].top_drivers == [{"feature": "recency", "contribution": 0.02}]


def test_unregistered_model_version_is_rejected(session, seeded):
    campaign_id, _, snapshot_ids = seeded
    with pytest.raises(ContractError):
        log_scoring_run(
            session,
            campaign_id=campaign_id,
            responses=[make_response("c_001", label="unknown-model")],
            snapshot_ids=snapshot_ids,
        )
    assert session.scalar(select(func.count()).select_from(ScoringRun)) == 0


def test_unknown_campaign_is_rejected(session, seeded):
    _, _, snapshot_ids = seeded
    with pytest.raises(ContractError):
        log_scoring_run(
            session,
            campaign_id=uuid.uuid4(),
            responses=[make_response("c_001")],
            snapshot_ids=snapshot_ids,
        )


def test_mixed_model_versions_are_rejected(session, seeded):
    campaign_id, _, snapshot_ids = seeded
    with pytest.raises(ContractError):
        log_scoring_run(
            session,
            campaign_id=campaign_id,
            responses=[make_response("c_001"), make_response("c_002", label="other")],
            snapshot_ids=snapshot_ids,
        )


def test_missing_snapshot_is_rejected(session, seeded):
    campaign_id, _, snapshot_ids = seeded
    with pytest.raises(ContractError):
        log_scoring_run(
            session,
            campaign_id=campaign_id,
            responses=[make_response("c_001")],
            snapshot_ids={"c_002": snapshot_ids["c_002"]},
        )


def test_snapshot_of_another_customer_fails_and_the_run_is_marked_failed(
    session, seeded
):
    campaign_id, _, snapshot_ids = seeded
    wrong = {"c_001": snapshot_ids["c_002"]}  # c_001 pointing at c_002's snapshot
    with pytest.raises(IntegrityError):
        log_scoring_run(
            session,
            campaign_id=campaign_id,
            responses=[make_response("c_001")],
            snapshot_ids=wrong,
        )
    run = session.scalars(select(ScoringRun)).one()
    assert run.status == "failed"
    assert session.scalar(select(func.count()).select_from(Score)) == 0


def test_snapshot_from_another_dataset_is_rejected(session, seeded):
    """Same customer_id in two datasets: the other dataset's snapshot must fail."""
    campaign_id, _, snapshot_ids = seeded  # a Hillstrom campaign
    criteo_snapshot_id = uuid.uuid4()
    session.add(
        CustomerSnapshot(
            snapshot_id=criteo_snapshot_id,
            dataset="criteo",
            customer_id="c_001",  # same customer_id as the Hillstrom snapshot
            as_of_date=date(2026, 11, 3),
            features={"f0": 1.0},
        )
    )
    session.commit()

    with pytest.raises(IntegrityError):
        log_scoring_run(
            session,
            campaign_id=campaign_id,
            responses=[make_response("c_001")],
            snapshot_ids={"c_001": criteo_snapshot_id},
        )
    failed = session.scalars(select(ScoringRun)).one()
    assert failed.status == "failed"
    assert session.scalar(select(func.count()).select_from(Score)) == 0

    # Control: the same customer with the campaign's own dataset snapshot works.
    run_id = log_scoring_run(
        session,
        campaign_id=campaign_id,
        responses=[make_response("c_001")],
        snapshot_ids={"c_001": snapshot_ids["c_001"]},
    )
    assert session.get(ScoringRun, run_id).status == "succeeded"
    assert session.scalar(select(func.count()).select_from(Score)) == 1


def test_campaign_dataset_must_match_its_scenario(session, seeded):
    scenario_id = session.scalars(select(ReplayScenario.replay_scenario_id)).one()
    session.add(
        Campaign(
            campaign_id=uuid.uuid4(),
            replay_scenario_id=scenario_id,
            dataset="criteo",  # the scenario is hillstrom
            state="defined",
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()


def test_scoring_run_dataset_must_match_its_campaign(session, seeded):
    campaign_id, model_id, _ = seeded
    session.add(
        ScoringRun(
            scoring_run_id=uuid.uuid4(),
            campaign_id=campaign_id,
            dataset="criteo",  # the campaign is hillstrom
            model_version_id=model_id,
            status="running",
            started_at=NOW,
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()


def test_score_dataset_must_match_its_run(session, seeded):
    campaign_id, model_id, snapshot_ids = seeded
    run_id = uuid.uuid4()
    session.add(
        ScoringRun(
            scoring_run_id=run_id,
            campaign_id=campaign_id,
            dataset="hillstrom",
            model_version_id=model_id,
            status="running",
            started_at=NOW,
        )
    )
    session.commit()
    session.add(
        Score(
            scoring_run_id=run_id,
            customer_id="c_001",
            dataset="criteo",  # the run is hillstrom
            snapshot_id=snapshot_ids["c_001"],
            uplift_score=0.03,
            uplift_ci_lo=0.01,
            uplift_ci_hi=0.05,
            decile=10,
            segment_label="persuadable",
            recommendation="contact",
            verdict="confident",
            scored_at=NOW,
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()


def test_database_rejects_a_directional_recommendation_without_a_confident_verdict(
    session, seeded
):
    campaign_id, model_id, snapshot_ids = seeded
    run_id = uuid.uuid4()
    session.add(
        ScoringRun(
            scoring_run_id=run_id,
            campaign_id=campaign_id,
            dataset="hillstrom",
            model_version_id=model_id,
            status="running",
            started_at=NOW,
        )
    )
    session.commit()
    session.add(
        Score(
            scoring_run_id=run_id,
            customer_id="c_001",
            dataset="hillstrom",
            snapshot_id=snapshot_ids["c_001"],
            uplift_score=0.0,
            uplift_ci_lo=-0.01,
            uplift_ci_hi=0.01,
            decile=5,
            segment_label="unknown",
            recommendation="contact",
            verdict="insufficient_evidence",
            scored_at=NOW,
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()
