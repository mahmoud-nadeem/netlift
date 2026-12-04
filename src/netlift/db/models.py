"""SQLAlchemy tables for the scoring log (T60), implementing the T48 schema.

Source of truth: ``docs/design/data-model.md``. Only the tables needed to log a
scoring run are here: ``replay_scenario``, ``campaign``, ``customer_snapshot``,
``model_version``, ``scoring_run`` and ``score``. Critical rules are enforced in
the database, not only in the application:

* a score can only point to a snapshot of its own customer and its own dataset;
* the dataset is carried down the chain replay_scenario -> campaign ->
  scoring_run -> score by composite foreign keys, so a score can never use
  features from another dataset than its campaign's scenario;
* a non-confident verdict can never carry ``contact`` or ``suppress`` (CHECK);
* every foreign key is RESTRICT, so audit rows never disappear by cascade.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# jsonb on PostgreSQL, plain JSON elsewhere (the tests run on SQLite).
JsonType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    """Base class for all tables."""


class ReplayScenario(Base):
    __tablename__ = "replay_scenario"
    __table_args__ = (
        CheckConstraint(
            "dataset IN ('criteo', 'hillstrom')",
            name="ck_replay_scenario_dataset",
        ),
        CheckConstraint("cost_per_contact >= 0", name="ck_replay_scenario_cost"),
        CheckConstraint("margin >= 0", name="ck_replay_scenario_margin"),
        CheckConstraint("budget >= 0", name="ck_replay_scenario_budget"),
        # Target of the composite FK from campaign.
        UniqueConstraint(
            "replay_scenario_id", "dataset", name="uq_replay_scenario_id_dataset"
        ),
    )

    replay_scenario_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    dataset: Mapped[str] = mapped_column(Text, nullable=False)
    cost_per_contact: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    margin: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    budget: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    split_seed: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Campaign(Base):
    __tablename__ = "campaign"
    __table_args__ = (
        # The campaign's dataset is a copy of its scenario's dataset; the
        # composite FK makes the database reject any mismatch.
        ForeignKeyConstraint(
            ["replay_scenario_id", "dataset"],
            ["replay_scenario.replay_scenario_id", "replay_scenario.dataset"],
            name="fk_campaign_scenario_dataset",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "state IN ('defined', 'scored', 'allocated', 'revealed', 'measured')",
            name="ck_campaign_state",
        ),
        # Target of the composite FK from scoring_run.
        UniqueConstraint("campaign_id", "dataset", name="uq_campaign_id_dataset"),
        Index("ix_campaign_replay_scenario_id", "replay_scenario_id"),
        Index("ix_campaign_state", "state"),
    )

    campaign_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    replay_scenario_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    dataset: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CustomerSnapshot(Base):
    __tablename__ = "customer_snapshot"
    __table_args__ = (
        CheckConstraint(
            "dataset IN ('criteo', 'hillstrom')",
            name="ck_customer_snapshot_dataset",
        ),
        UniqueConstraint(
            "dataset", "customer_id", "as_of_date", name="uq_customer_snapshot_natural"
        ),
        # Target of the composite FK from score: same snapshot, customer and dataset.
        UniqueConstraint(
            "snapshot_id",
            "customer_id",
            "dataset",
            name="uq_customer_snapshot_id_customer_dataset",
        ),
    )

    snapshot_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    dataset: Mapped[str] = mapped_column(Text, nullable=False)
    customer_id: Mapped[str] = mapped_column(Text, nullable=False)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    features: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False)


class ModelVersion(Base):
    __tablename__ = "model_version"
    __table_args__ = (
        CheckConstraint(
            "stage IN ('registered', 'staging', 'production', 'archived')",
            name="ck_model_version_stage",
        ),
    )

    model_version_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    version_label: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    model_family: Mapped[str] = mapped_column(Text, nullable=False)
    mlflow_run_id: Mapped[str] = mapped_column(Text, nullable=False)
    stage: Mapped[str] = mapped_column(Text, nullable=False)
    evaluation_summary: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False)
    trained_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class ScoringRun(Base):
    __tablename__ = "scoring_run"
    __table_args__ = (
        ForeignKeyConstraint(
            ["campaign_id", "dataset"],
            ["campaign.campaign_id", "campaign.dataset"],
            name="fk_scoring_run_campaign_dataset",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('running', 'succeeded', 'failed', 'blocked_data_quality')",
            name="ck_scoring_run_status",
        ),
        CheckConstraint("n_scored >= 0", name="ck_scoring_run_n_scored"),
        CheckConstraint("finished_at >= started_at", name="ck_scoring_run_finished"),
        # Target of the composite FK from score.
        UniqueConstraint("scoring_run_id", "dataset", name="uq_scoring_run_id_dataset"),
        Index("ix_scoring_run_campaign_started", "campaign_id", "started_at"),
        Index("ix_scoring_run_model_version_id", "model_version_id"),
    )

    scoring_run_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    campaign_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    dataset: Mapped[str] = mapped_column(Text, nullable=False)
    model_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("model_version.model_version_id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    n_scored: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Score(Base):
    __tablename__ = "score"
    __table_args__ = (
        # The score's dataset must be its run's dataset (and so its campaign's
        # and scenario's) ...
        ForeignKeyConstraint(
            ["scoring_run_id", "dataset"],
            ["scoring_run.scoring_run_id", "scoring_run.dataset"],
            name="fk_score_run_dataset",
            ondelete="RESTRICT",
        ),
        # ... and the snapshot must be of the same customer in the same dataset.
        ForeignKeyConstraint(
            ["snapshot_id", "customer_id", "dataset"],
            [
                "customer_snapshot.snapshot_id",
                "customer_snapshot.customer_id",
                "customer_snapshot.dataset",
            ],
            name="fk_score_snapshot_customer_dataset",
            ondelete="RESTRICT",
        ),
        CheckConstraint("uplift_ci_hi >= uplift_ci_lo", name="ck_score_ci_order"),
        CheckConstraint("decile BETWEEN 1 AND 10", name="ck_score_decile"),
        CheckConstraint(
            "segment_label IN "
            "('persuadable', 'sure_thing', 'lost_cause', 'sleeping_dog', 'unknown')",
            name="ck_score_segment_label",
        ),
        CheckConstraint(
            "recommendation IN ('contact', 'suppress', 'no_action')",
            name="ck_score_recommendation",
        ),
        CheckConstraint(
            "verdict IN "
            "('confident', 'insufficient_evidence', 'insufficient_control_data')",
            name="ck_score_verdict",
        ),
        CheckConstraint(
            "verdict = 'confident' OR recommendation = 'no_action'",
            name="ck_score_verdict_recommendation",
        ),
        Index("ix_score_run_uplift", "scoring_run_id", "uplift_score"),
        Index("ix_score_run_decile", "scoring_run_id", "decile"),
        Index("ix_score_snapshot_customer", "snapshot_id", "customer_id"),
    )

    scoring_run_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    customer_id: Mapped[str] = mapped_column(Text, primary_key=True)
    dataset: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    uplift_score: Mapped[float] = mapped_column(Float, nullable=False)
    uplift_ci_lo: Mapped[float] = mapped_column(Float, nullable=False)
    uplift_ci_hi: Mapped[float] = mapped_column(Float, nullable=False)
    decile: Mapped[int | None] = mapped_column(SmallInteger)
    segment_label: Mapped[str] = mapped_column(Text, nullable=False)
    expected_incremental_profit: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    recommendation: Mapped[str] = mapped_column(Text, nullable=False)
    verdict: Mapped[str] = mapped_column(Text, nullable=False)
    top_drivers: Mapped[list[dict[str, Any]] | None] = mapped_column(JsonType)
    scored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
