from datetime import datetime, time
from typing import TYPE_CHECKING, Any

from geoalchemy2 import Geography
from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.journey import Journey
    from app.models.station import Station
    from app.models.train import Train


class Route(Base):
    """Train route definition supporting multiple route versions/diversions."""

    __tablename__ = "routes"
    __table_args__ = (
        Index("ix_routes_train_active", "train_id", "is_active"),
        Index("ix_routes_route_geometry", "route_geometry", postgresql_using="gist"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    train_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("trains.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    route_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    origin_station_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("stations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    destination_station_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("stations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    total_distance_km: Mapped[int | None] = mapped_column(Integer, nullable=True)
    station_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    route_geometry: Mapped[Any | None] = mapped_column(
        Geography(geometry_type="LINESTRING", srid=4326, spatial_index=False),
        nullable=True,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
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
        back_populates="routes",
    )
    origin_station: Mapped["Station | None"] = relationship(
        "Station",
        foreign_keys=[origin_station_id],
        back_populates="origin_routes",
    )
    destination_station: Mapped["Station | None"] = relationship(
        "Station",
        foreign_keys=[destination_station_id],
        back_populates="destination_routes",
    )
    route_stops: Mapped[list["RouteStop"]] = relationship(
        "RouteStop",
        back_populates="route",
        order_by="RouteStop.stop_sequence",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    journeys: Mapped[list["Journey"]] = relationship(
        "Journey",
        back_populates="route",
        passive_deletes=True,
    )


class RouteStop(Base):
    """
    Ordered stop or non-stopping point along a Route.

    Repeated station visits on a route are preserved because uniqueness is
    enforced on (route_id, stop_sequence) rather than (route_id, station_id).
    """

    __tablename__ = "route_stops"
    __table_args__ = (
        UniqueConstraint(
            "route_id",
            "stop_sequence",
            name="uq_route_stops_route_sequence",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    route_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("routes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    station_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("stations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    stop_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    stop_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="STOPPING",
        server_default=text("'STOPPING'"),
    )
    distance_from_origin_km: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scheduled_arrival_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    scheduled_departure_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    day_offset: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    halt_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    route: Mapped["Route"] = relationship(
        "Route",
        back_populates="route_stops",
    )
    station: Mapped["Station"] = relationship(
        "Station",
        back_populates="route_stops",
    )
