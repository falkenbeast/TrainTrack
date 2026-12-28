from datetime import datetime
from typing import Any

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
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class RailwayNetworkAnalysisRun(Base):
    """Records each topology build/analysis execution and summary metrics."""

    __tablename__ = "railway_network_analysis_runs"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    dry_run: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    endpoint_tolerance_meters: Mapped[float] = mapped_column(Float, nullable=False)
    station_snap_tolerance_meters: Mapped[float] = mapped_column(Float, nullable=False)
    nodes_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    edges_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    components_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    verified_edges: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    probable_edges: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ambiguous_edges: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    disconnected_edges: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unresolved_edges: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    summary_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class RailwayNetworkComponent(Base):
    """Connected component summary in the physical railway network graph."""

    __tablename__ = "railway_network_components"
    __table_args__ = (
        Index("ix_rnc_classification", "classification"),
        Index("ix_rnc_edge_count", "edge_count"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    component_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    edge_count: Mapped[int] = mapped_column(Integer, nullable=False)
    node_count: Mapped[int] = mapped_column(Integer, nullable=False)
    total_length_km: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    station_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    classification: Mapped[str] = mapped_column(String(40), nullable=False)
    has_verified_stations: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    dominant_track_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    analyzed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RailwayNetworkNode(Base):
    """Physical connection node in the railway network graph."""

    __tablename__ = "railway_network_nodes"
    __table_args__ = (
        Index("ix_rnn_geometry", "geometry", postgresql_using="gist"),
        Index("ix_rnn_node_type", "node_type"),
        Index("ix_rnn_junction_class", "junction_classification"),
        Index("ix_rnn_connection_status", "connection_status"),
        Index("ix_rnn_component_id", "component_id"),
        Index("ix_rnn_station_id", "station_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    node_key: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    node_type: Mapped[str] = mapped_column(String(40), nullable=False)
    junction_classification: Mapped[str] = mapped_column(String(20), nullable=False)
    degree: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    station_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("stations.id", ondelete="SET NULL"), nullable=True
    )
    infra_feature_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("railway_infrastructure_features.id", ondelete="SET NULL"),
        nullable=True,
    )
    component_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("railway_network_components.id", ondelete="SET NULL"),
        nullable=True,
    )
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    geometry: Mapped[Any] = mapped_column(
        Geometry(geometry_type="POINT", srid=4326, spatial_index=False),
        nullable=False,
    )
    connection_status: Mapped[str] = mapped_column(String(20), nullable=False)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    analyzed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    station = relationship("Station")
    component = relationship("RailwayNetworkComponent")


class RailwayNetworkEdge(Base):
    """Physical railway track edge linking source and target network nodes."""

    __tablename__ = "railway_network_edges"
    __table_args__ = (
        Index("ix_rne_geometry", "geometry", postgresql_using="gist"),
        Index("ix_rne_source_node", "source_node_id"),
        Index("ix_rne_target_node", "target_node_id"),
        Index("ix_rne_component_id", "component_id"),
        Index("ix_rne_confidence", "connection_confidence"),
        Index("ix_rne_track_type", "track_type"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    track_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("railway_tracks.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    source_node_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("railway_network_nodes.id", ondelete="SET NULL"),
        nullable=True,
    )
    target_node_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("railway_network_nodes.id", ondelete="SET NULL"),
        nullable=True,
    )
    component_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("railway_network_components.id", ondelete="SET NULL"),
        nullable=True,
    )
    track_type: Mapped[str] = mapped_column(String(40), nullable=False)
    length_km: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    geometry: Mapped[Any] = mapped_column(
        Geometry(geometry_type="GEOMETRY", srid=4326, spatial_index=False),
        nullable=False,
    )
    connection_confidence: Mapped[str] = mapped_column(String(20), nullable=False)
    verification_status: Mapped[str] = mapped_column(String(20), nullable=False)
    is_duplicate_geometry: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    source_dataset: Mapped[str] = mapped_column(String(50), nullable=False)
    analyzed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    track = relationship("RailwayTrack")
    source_node = relationship("RailwayNetworkNode", foreign_keys=[source_node_id])
    target_node = relationship("RailwayNetworkNode", foreign_keys=[target_node_id])
    component = relationship("RailwayNetworkComponent")


class StationTrackConnectivity(Base):
    """Maps each Station to nearby physical tracks and verified connectivity status."""

    __tablename__ = "station_track_connectivity"
    __table_args__ = (
        Index("ix_stc_status", "connectivity_status"),
        Index("ix_stc_nearest_track", "nearest_track_id"),
        Index("ix_stc_nearest_node", "nearest_node_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    station_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("stations.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    nearest_track_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("railway_tracks.id", ondelete="SET NULL"), nullable=True
    )
    nearest_node_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("railway_network_nodes.id", ondelete="SET NULL"),
        nullable=True,
    )
    distance_to_track_meters: Mapped[float | None] = mapped_column(Float, nullable=True)
    candidate_track_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    nearby_junction_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    connectivity_status: Mapped[str] = mapped_column(String(40), nullable=False)
    candidate_track_ids: Mapped[list[int] | None] = mapped_column(JSONB, nullable=True)
    analyzed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    station = relationship("Station")
    nearest_track = relationship("RailwayTrack")
    nearest_node = relationship("RailwayNetworkNode")
