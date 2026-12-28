from datetime import date, datetime
from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    JSON,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class LiveTrainPosition(Base):
    """
    Lightweight latest-known position per train run for the database-driven Live Map.
    Freshness is always evaluated from observation_timestamp (never recalculated to appear live).
    """

    __tablename__ = "live_train_positions"
    __table_args__ = (
        UniqueConstraint(
            "train_number",
            "journey_date",
            name="uq_live_train_positions_run",
        ),
        CheckConstraint(
            "freshness_status IN ('FRESH', 'AGING', 'STALE', 'UNKNOWN')",
            name="ck_live_train_positions_freshness",
        ),
        Index("ix_live_train_positions_location", "location", postgresql_using="gist"),
        Index("ix_live_train_positions_ingested", text("ingested_at DESC")),
        Index("ix_live_train_positions_freshness", "freshness_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    train_number: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    train_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    train_category: Mapped[str | None] = mapped_column(String(60), nullable=True)
    journey_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)

    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    location: Mapped[Any] = mapped_column(
        Geography(geometry_type="POINT", srid=4326, spatial_index=False),
        nullable=False,
    )

    last_known_station_code: Mapped[str | None] = mapped_column(String(15), nullable=True)
    last_known_station_name: Mapped[str | None] = mapped_column(String(150), nullable=True)

    observation_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    source_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    source_identifier: Mapped[str] = mapped_column(String(60), nullable=False)
    calculation_method: Mapped[str] = mapped_column(String(60), nullable=False)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    freshness_status: Mapped[str] = mapped_column(String(20), nullable=False)

    matched_to_catalogue: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_estimated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    is_eligible: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
        index=True,
    )
    eligibility_reason: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="ELIGIBLE_RUNNING",
        server_default=text("'ELIGIBLE_RUNNING'"),
    )

    source_journey_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("journeys.id", ondelete="SET NULL"), nullable=True
    )
    source_position_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("train_positions.id", ondelete="SET NULL"), nullable=True
    )
    catalogue_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("train_catalogue.id", ondelete="SET NULL"), nullable=True
    )


class LivePositionObservation(Base):
    """
    Append-only historical position observations for reliability evaluation.
    Deduplicated when source observation_timestamp and coordinates are unchanged.
    """

    __tablename__ = "live_position_observations"
    __table_args__ = (
        Index(
            "ix_live_pos_obs_run_ts",
            "train_number",
            "journey_date",
            text("observation_timestamp DESC"),
        ),
        Index("ix_live_pos_obs_ingested", text("ingested_at DESC")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    train_number: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    journey_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)

    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)

    observation_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    source_identifier: Mapped[str] = mapped_column(String(60), nullable=False)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    calculation_method: Mapped[str] = mapped_column(String(60), nullable=False)
    freshness_status: Mapped[str] = mapped_column(String(20), nullable=False)


class TrainCohortRegistry(Base):
    """
    Future train priority cohort registry referencing TrainCatalogue without
    duplicating catalogue entries. Inactive by default (no automated polling).
    """

    __tablename__ = "train_cohort_registry"
    __table_args__ = (
        Index("ix_train_cohort_group_priority", "cohort_group", "priority_rank"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    catalogue_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("train_catalogue.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    train_number: Mapped[str] = mapped_column(
        String(10), nullable=False, unique=True, index=True
    )
    cohort_group: Mapped[str] = mapped_column(String(50), nullable=False)
    cohort_groups: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    priority_rank: Mapped[int] = mapped_column(Integer, nullable=False, default=1000)
    category: Mapped[str | None] = mapped_column(String(60), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    polling_interval_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    next_due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    last_attempted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_succeeded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    retry_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    last_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class FleetIngestionState(Base):
    """
    Database-backed state, overlap lock, quota counters, and health metrics
    per fleet ingestion source for restart-safe observability.
    """

    __tablename__ = "fleet_ingestion_state"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_identifier: Mapped[str] = mapped_column(
        String(60), nullable=False, unique=True, index=True
    )
    is_running: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    last_run_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_run_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_successful_ingestion_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    next_scheduled_run_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    minute_window_start: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    minute_requests: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    hour_window_start: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    hour_requests: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )

    total_succeeded: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    total_failed: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    total_blocked: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    last_error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
