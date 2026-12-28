from datetime import datetime
from typing import TYPE_CHECKING, Any

from geoalchemy2 import Geography
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.journey import Journey
    from app.models.station import Station


class TrainPosition(Base):
    """
    Estimated or confirmed train position snapshot for a Journey.

    Distinguishes confirmed station positions, estimated in-transit positions,
    and stale positions without claiming GPS-level accuracy. A departed station
    is tracked separately via last_departed_station_id and does not imply the
    train is currently physically at that station.
    """

    __tablename__ = "train_positions"
    __table_args__ = (
        CheckConstraint(
            "position_status IN ("
            "'CONFIRMED_AT_STATION', "
            "'ESTIMATED_IN_TRANSIT', "
            "'STALE', "
            "'YET_TO_START', "
            "'COMPLETED'"
            ")",
            name="ck_train_positions_status",
        ),
        CheckConstraint(
            "(estimated_latitude IS NULL) = (estimated_longitude IS NULL)",
            name="ck_train_positions_lat_lon_pair",
        ),
        Index(
            "uq_train_positions_current_per_journey",
            "journey_id",
            unique=True,
            postgresql_where=text("is_current IS TRUE"),
        ),
        Index("ix_train_positions_location", "location", postgresql_using="gist"),
        Index(
            "ix_train_positions_journey_estimated",
            "journey_id",
            text("estimated_at DESC"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    journey_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("journeys.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    position_status: Mapped[str] = mapped_column(String(30), nullable=False)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)

    estimated_latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimated_longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    location: Mapped[Any | None] = mapped_column(
        Geography(geometry_type="POINT", srid=4326, spatial_index=False),
        nullable=True,
    )

    last_known_station_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("stations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    last_departed_station_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("stations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    upcoming_station_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("stations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    last_departed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    source_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    estimated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    is_current: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )

    journey: Mapped["Journey"] = relationship(
        "Journey",
        back_populates="train_positions",
    )
    last_known_station: Mapped["Station | None"] = relationship(
        "Station",
        foreign_keys=[last_known_station_id],
        back_populates="last_known_positions",
    )
    last_departed_station: Mapped["Station | None"] = relationship(
        "Station",
        foreign_keys=[last_departed_station_id],
        back_populates="last_departed_positions",
    )
    upcoming_station: Mapped["Station | None"] = relationship(
        "Station",
        foreign_keys=[upcoming_station_id],
        back_populates="upcoming_positions",
    )
