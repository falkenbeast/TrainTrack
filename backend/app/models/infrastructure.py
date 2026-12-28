from datetime import datetime
from typing import TYPE_CHECKING, Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.station import Station


class RailwayTrack(Base):
    """
    Physical railway track segment imported from verified GIS sources (e.g. OpenStreetMap).

    Stores LineString or MultiLineString geometries in WGS 84 (SRID 4326) and preserves
    source feature identifiers, track classification, and operational attributes.
    """

    __tablename__ = "railway_tracks"
    __table_args__ = (
        UniqueConstraint(
            "source_name",
            "source_feature_id",
            name="uq_railway_tracks_source_feature",
        ),
        CheckConstraint(
            "GeometryType(geometry) IN ('LINESTRING', 'MULTILINESTRING')",
            name="ck_railway_tracks_geom_type",
        ),
        Index("ix_railway_tracks_geometry", "geometry", postgresql_using="gist"),
        Index("ix_railway_tracks_track_type", "track_type"),
        Index("ix_railway_tracks_usage", "usage"),
        Index("ix_railway_tracks_service", "service"),
        Index("ix_railway_tracks_state", "state"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_name: Mapped[str] = mapped_column(String(50), nullable=False)
    source_feature_id: Mapped[str] = mapped_column(String(100), nullable=False)
    track_type: Mapped[str] = mapped_column(String(40), nullable=False)
    usage: Mapped[str | None] = mapped_column(String(40), nullable=True)
    service: Mapped[str | None] = mapped_column(String(40), nullable=True)
    gauge: Mapped[str | None] = mapped_column(String(30), nullable=True)
    electrified: Mapped[str | None] = mapped_column(String(30), nullable=True)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    operator: Mapped[str | None] = mapped_column(String(100), nullable=True)
    state: Mapped[str | None] = mapped_column(String(80), nullable=True)
    length_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    geometry: Mapped[Any] = mapped_column(
        Geometry(geometry_type="GEOMETRY", srid=4326, spatial_index=False),
        nullable=False,
    )
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    data_quality_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="VERIFIED",
        server_default="VERIFIED",
    )
    source_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    imported_at: Mapped[datetime] = mapped_column(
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


class RailwayInfrastructureFeature(Base):
    """
    Non-track railway infrastructure feature (station, halt, junction, yard, depot, platform).

    Preserves source feature IDs, classifications, and WGS 84 geometry (Point, LineString,
    Polygon, or MultiPolygon), with an optional link to the master stations table.
    """

    __tablename__ = "railway_infrastructure_features"
    __table_args__ = (
        UniqueConstraint(
            "source_name",
            "source_feature_id",
            name="uq_railway_infra_source_feature",
        ),
        Index("ix_railway_infra_geometry", "geometry", postgresql_using="gist"),
        Index("ix_railway_infra_feature_type", "feature_type"),
        Index("ix_railway_infra_station_code", "station_code"),
        Index("ix_railway_infra_station_id", "station_id"),
        Index("ix_railway_infra_state", "state"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_name: Mapped[str] = mapped_column(String(50), nullable=False)
    source_feature_id: Mapped[str] = mapped_column(String(100), nullable=False)
    feature_type: Mapped[str] = mapped_column(String(40), nullable=False)
    railway_classification: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    station_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    station_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("stations.id", ondelete="SET NULL"),
        nullable=True,
    )
    state: Mapped[str | None] = mapped_column(String(80), nullable=True)
    geometry: Mapped[Any] = mapped_column(
        Geometry(geometry_type="GEOMETRY", srid=4326, spatial_index=False),
        nullable=False,
    )
    centroid_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    centroid_lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    data_quality_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="VERIFIED",
        server_default="VERIFIED",
    )
    source_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    imported_at: Mapped[datetime] = mapped_column(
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

    station: Mapped["Station | None"] = relationship("Station")
