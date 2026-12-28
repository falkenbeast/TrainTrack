from datetime import datetime
from typing import TYPE_CHECKING, Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class TrainCatalogue(Base):
    """
    Independent Indian Railways train catalogue for global autocomplete and
    reference lookup, separate from operational NTES journeys and search history.
    """

    __tablename__ = "train_catalogue"
    __table_args__ = (
        Index("ix_train_catalogue_train_number", "train_number", unique=True),
        Index("ix_train_catalogue_train_name", "train_name"),
        Index("ix_train_catalogue_src_code", "source_station_code"),
        Index("ix_train_catalogue_dst_code", "destination_station_code"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    train_number: Mapped[str] = mapped_column(String(10), nullable=False, unique=True)
    train_name: Mapped[str] = mapped_column(String(200), nullable=False)
    train_type: Mapped[str | None] = mapped_column(String(60), nullable=True)
    service_type: Mapped[str | None] = mapped_column(String(60), nullable=True)
    speed_class: Mapped[str | None] = mapped_column(String(30), nullable=True)
    operational_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    classification_source: Mapped[str | None] = mapped_column(String(80), nullable=True)
    classification_confidence: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source_station_code: Mapped[str | None] = mapped_column(String(15), nullable=True)
    source_station_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    destination_station_code: Mapped[str | None] = mapped_column(String(15), nullable=True)
    destination_station_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    total_distance_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    running_days: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source_name: Mapped[str] = mapped_column(String(80), nullable=False)
    source_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    stops: Mapped[list["TrainCatalogueStop"]] = relationship(
        "TrainCatalogueStop",
        back_populates="train",
        cascade="all, delete-orphan",
        order_by="TrainCatalogueStop.sequence",
    )


class TrainCatalogueStop(Base):
    """Ordered timetable stop belonging to a TrainCatalogue entry."""

    __tablename__ = "train_catalogue_stops"
    __table_args__ = (
        UniqueConstraint(
            "train_number",
            "sequence",
            name="uq_train_catalogue_stops_num_seq",
        ),
        Index("ix_train_catalogue_stops_catalogue_id", "catalogue_id"),
        Index("ix_train_catalogue_stops_train_number", "train_number"),
        Index("ix_train_catalogue_stops_station_code", "station_code"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    catalogue_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("train_catalogue.id", ondelete="CASCADE"),
        nullable=False,
    )
    train_number: Mapped[str] = mapped_column(String(10), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    station_code: Mapped[str | None] = mapped_column(String(15), nullable=True)
    station_name: Mapped[str] = mapped_column(String(150), nullable=False)
    scheduled_arrival: Mapped[str | None] = mapped_column(String(20), nullable=True)
    scheduled_departure: Mapped[str | None] = mapped_column(String(20), nullable=True)
    journey_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    distance_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    halt_information: Mapped[str | None] = mapped_column(String(50), nullable=True)

    train: Mapped["TrainCatalogue"] = relationship(
        "TrainCatalogue", back_populates="stops"
    )


class CatalogueRouteGeometry(Base):
    """
    Persisted topology-aware railway route geometry and quality classification
    for TrainCatalogue trains, derived from connected physical railway_tracks.
    """

    __tablename__ = "catalogue_route_geometries"
    __table_args__ = (
        Index("ix_catalogue_route_geometries_quality", "geometry_quality"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    train_number: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        unique=True,
        index=True,
    )
    geometry: Mapped[Any | None] = mapped_column(
        Geometry(geometry_type="GEOMETRY", srid=4326, spatial_index=True),
        nullable=True,
    )
    geometry_quality: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="UNAVAILABLE",
    )
    geometry_source: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="UNAVAILABLE",
    )
    total_stops: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    located_stops: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    matched_segments: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    covered_hops: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_hops: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unmatched_hop_indices: Mapped[list[int]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    failure_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
