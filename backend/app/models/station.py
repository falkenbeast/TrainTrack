from datetime import datetime
from typing import TYPE_CHECKING, Any

from geoalchemy2 import Geography
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    Identity,
    Index,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.journey import JourneyStop
    from app.models.route import Route, RouteStop
    from app.models.train_position import TrainPosition


class Station(Base):
    """
    Master railway station entity.

    Note: NTES does not provide geographical coordinates, so latitude, longitude,
    and location are nullable. Application services and seed scripts must keep
    latitude/longitude and the PostGIS location point synchronized.
    """

    __tablename__ = "stations"
    __table_args__ = (
        CheckConstraint(
            "(latitude IS NULL) = (longitude IS NULL)",
            name="ck_stations_lat_lon_pair",
        ),
        Index("ix_stations_location", "location", postgresql_using="gist"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    station_code: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        unique=True,
        index=True,
    )
    station_name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
        index=True,
    )

    # Nullable geographical fields (populated via station seed/enrichment)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    location: Mapped[Any | None] = mapped_column(
        Geography(geometry_type="POINT", srid=4326, spatial_index=False),
        nullable=True,
    )

    # Future enrichment fields
    zone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    state: Mapped[str | None] = mapped_column(String(80), nullable=True)
    is_junction: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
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

    route_stops: Mapped[list["RouteStop"]] = relationship(
        "RouteStop",
        back_populates="station",
        passive_deletes=True,
    )
    journey_stops: Mapped[list["JourneyStop"]] = relationship(
        "JourneyStop",
        back_populates="station",
        passive_deletes=True,
    )
    origin_routes: Mapped[list["Route"]] = relationship(
        "Route",
        foreign_keys="Route.origin_station_id",
        back_populates="origin_station",
        passive_deletes=True,
    )
    destination_routes: Mapped[list["Route"]] = relationship(
        "Route",
        foreign_keys="Route.destination_station_id",
        back_populates="destination_station",
        passive_deletes=True,
    )
    last_known_positions: Mapped[list["TrainPosition"]] = relationship(
        "TrainPosition",
        foreign_keys="TrainPosition.last_known_station_id",
        back_populates="last_known_station",
        passive_deletes=True,
    )
    last_departed_positions: Mapped[list["TrainPosition"]] = relationship(
        "TrainPosition",
        foreign_keys="TrainPosition.last_departed_station_id",
        back_populates="last_departed_station",
        passive_deletes=True,
    )
    upcoming_positions: Mapped[list["TrainPosition"]] = relationship(
        "TrainPosition",
        foreign_keys="TrainPosition.upcoming_station_id",
        back_populates="upcoming_station",
        passive_deletes=True,
    )
