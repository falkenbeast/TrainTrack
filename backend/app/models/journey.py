from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.route import Route
    from app.models.station import Station
    from app.models.train import Train
    from app.models.train_position import TrainPosition


class Journey(Base):
    """
    Central source of truth for both active and historical train journeys.

    Uniquely identified by (train_id, journey_date) to prevent duplicates
    across repeated NTES scrapes.
    """

    __tablename__ = "journeys"
    __table_args__ = (
        UniqueConstraint(
            "train_id",
            "journey_date",
            name="uq_journeys_train_date",
        ),
        Index("ix_journeys_date_status", "journey_date", "journey_status"),
        Index(
            "ix_journeys_train_date_desc",
            "train_id",
            text("journey_date DESC"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    train_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("trains.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    route_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("routes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    journey_date: Mapped[date] = mapped_column(Date, nullable=False)
    journey_status: Mapped[str] = mapped_column(String(30), nullable=False)
    progress_percentage: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    total_distance_km: Mapped[int | None] = mapped_column(Integer, nullable=True)
    current_distance_km: Mapped[int | None] = mapped_column(Integer, nullable=True)

    scheduled_first_departure_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    actual_first_departure_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    scheduled_final_arrival_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    actual_final_arrival_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    overall_delay_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    source_website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_scraped_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    train: Mapped["Train"] = relationship(
        "Train",
        back_populates="journeys",
    )
    route: Mapped["Route | None"] = relationship(
        "Route",
        back_populates="journeys",
    )
    journey_stops: Mapped[list["JourneyStop"]] = relationship(
        "JourneyStop",
        back_populates="journey",
        order_by="JourneyStop.stop_sequence",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    train_positions: Mapped[list["TrainPosition"]] = relationship(
        "TrainPosition",
        back_populates="journey",
        order_by="TrainPosition.estimated_at.desc()",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class JourneyStop(Base):
    """
    Actual and estimated station-level timings and delays for a Journey.

    station_id is nullable and raw_station_name/raw_station_code are preserved
    so incomplete NTES records (e.g. missing station_code) are never lost.
    """

    __tablename__ = "journey_stops"
    __table_args__ = (
        UniqueConstraint(
            "journey_id",
            "stop_sequence",
            name="uq_journey_stops_journey_sequence",
        ),
        Index(
            "ix_journey_stops_station_sched_arr",
            "station_id",
            "scheduled_arrival_at",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    journey_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("journeys.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    station_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("stations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    raw_station_name: Mapped[str] = mapped_column(String(150), nullable=False)
    raw_station_code: Mapped[str | None] = mapped_column(String(10), nullable=True)

    stop_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    is_stopping: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    platform: Mapped[str | None] = mapped_column(String(10), nullable=True)
    distance_km: Mapped[int | None] = mapped_column(Integer, nullable=True)

    scheduled_arrival_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    actual_arrival_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    arrival_is_dynamic: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    arrival_delay_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    scheduled_departure_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    actual_departure_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    departure_is_dynamic: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    departure_delay_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    journey: Mapped["Journey"] = relationship(
        "Journey",
        back_populates="journey_stops",
    )
    station: Mapped["Station | None"] = relationship(
        "Station",
        back_populates="journey_stops",
    )
