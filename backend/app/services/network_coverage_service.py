"""
Network Coverage Intelligence service for TrainTrack (Falkenbeast Labs).

Aggregates actual database metrics across:
- Station records & coordinate coverage
- OSM-derived RailwayTrack & RailwayInfrastructureFeature records
  (separating conventional railway tracks from non-conventional transit/industrial)
- StationTrackConnectivity classifications
- Pre-computed RailwayNetworkTopology (nodes, edges, components, analysis runs)
- TrainCatalogue & TrainCatalogueStop timetable coverage

Never fabricates coverage metrics, never reconstructs topology on read,
and uses safe division when denominators are zero.
"""

from __future__ import annotations

from datetime import datetime, timezone
import threading
import time
from typing import Any

from sqlalchemy import case, exists, func, or_, select
from sqlalchemy.orm import Session

from app.models.infrastructure import RailwayInfrastructureFeature, RailwayTrack
from app.models.station import Station
from app.models.topology import (
    RailwayNetworkAnalysisRun,
    RailwayNetworkComponent,
    RailwayNetworkEdge,
    RailwayNetworkNode,
    StationTrackConnectivity,
)
from app.models.train_catalogue import TrainCatalogue, TrainCatalogueStop

CONVENTIONAL_TRACK_TYPES = frozenset(
    {
        "mainline",
        "rail",
        "branch",
        "narrow_gauge",
        "crossover",
        "yard",
        "siding",
        "spur",
    }
)

_CACHE_LOCK = threading.Lock()
_CACHE_TTL_SECONDS = 60.0
_CACHE_DATA: dict[str, Any] | None = None
_CACHE_TS: float = 0.0


def invalidate_network_coverage_cache() -> None:
    global _CACHE_DATA, _CACHE_TS
    with _CACHE_LOCK:
        _CACHE_DATA = None
        _CACHE_TS = 0.0


def _pct(num: int, den: int) -> float | None:
    if den <= 0:
        return None
    return round((num / den) * 100.0, 1)


def get_network_coverage_summary(
    db: Session,
    *,
    use_cache: bool = True,
) -> dict[str, Any]:
    global _CACHE_DATA, _CACHE_TS
    if use_cache:
        with _CACHE_LOCK:
            if _CACHE_DATA is not None and (time.monotonic() - _CACHE_TS) < _CACHE_TTL_SECONDS:
                return _CACHE_DATA

    # 1. Station coverage & catalogue representation
    station_agg = db.execute(
        select(
            func.count(Station.id).label("total"),
            func.count(
                case(
                    (
                        (Station.latitude.is_not(None)) & (Station.longitude.is_not(None)),
                        1,
                    )
                )
            ).label("with_coords"),
        )
    ).one()
    total_stations = int(station_agg.total or 0)
    with_coords = int(station_agg.with_coords or 0)
    without_coords = max(total_stations - with_coords, 0)

    stations_in_catalogue = int(
        db.scalar(
            select(func.count(Station.id)).where(
                exists(
                    select(1).where(
                        TrainCatalogueStop.station_code
                        == func.upper(func.trim(Station.station_code))
                    )
                )
            )
        )
        or 0
    )
    stations_absent_catalogue = max(total_stations - stations_in_catalogue, 0)

    # 2. Railway tracks (separating conventional vs non-conventional)
    track_rows = db.execute(
        select(
            RailwayTrack.track_type,
            func.count(RailwayTrack.id).label("cnt"),
            func.coalesce(func.sum(RailwayTrack.length_km), 0.0).label("len_km"),
        ).group_by(RailwayTrack.track_type)
    ).all()

    total_track_segments = 0
    total_track_length_km = 0.0
    conv_segments = 0
    conv_length_km = 0.0
    non_conv_segments = 0
    non_conv_length_km = 0.0
    tracks_by_type: list[dict[str, Any]] = []

    for r in sorted(track_rows, key=lambda x: int(x.cnt or 0), reverse=True):
        ttype = (r.track_type or "unknown").lower()
        cnt = int(r.cnt or 0)
        lkm = round(float(r.len_km or 0.0), 2)
        is_conv = ttype in CONVENTIONAL_TRACK_TYPES
        total_track_segments += cnt
        total_track_length_km += lkm
        if is_conv:
            conv_segments += cnt
            conv_length_km += lkm
        else:
            non_conv_segments += cnt
            non_conv_length_km += lkm
        tracks_by_type.append(
            {
                "track_type": ttype,
                "category": "CONVENTIONAL" if is_conv else "NON_CONVENTIONAL",
                "segment_count": cnt,
                "length_km": lkm,
            }
        )

    # 3. Infrastructure features
    feat_rows = db.execute(
        select(
            RailwayInfrastructureFeature.feature_type,
            func.count(RailwayInfrastructureFeature.id).label("cnt"),
        ).group_by(RailwayInfrastructureFeature.feature_type)
    ).all()
    features_by_type = {str(r.feature_type): int(r.cnt or 0) for r in feat_rows}
    total_features = sum(features_by_type.values())

    # 4. Station connectivity
    conn_rows = db.execute(
        select(
            StationTrackConnectivity.connectivity_status,
            func.count(StationTrackConnectivity.id).label("cnt"),
        ).group_by(StationTrackConnectivity.connectivity_status)
    ).all()
    conn_map = {str(r.connectivity_status): int(r.cnt or 0) for r in conn_rows}

    verified_conn = conn_map.get("VERIFIED_CONNECTED", 0)
    probable_conn = conn_map.get("PROBABLE_CONNECTED", 0)
    ambiguous_conn = conn_map.get("MULTIPLE_POSSIBLE_CONNECTIONS", 0) + conn_map.get("AMBIGUOUS", 0)
    no_track_conn = conn_map.get("NO_TRACK_CONNECTION_FOUND", 0)
    missing_coord_conn = conn_map.get("MISSING_COORDINATES", 0)

    # 5. Network topology (pre-computed)
    latest_run = db.execute(
        select(RailwayNetworkAnalysisRun)
        .order_by(RailwayNetworkAnalysisRun.id.desc())
        .limit(1)
    ).scalar_one_or_none()

    total_nodes = int(db.scalar(select(func.count(RailwayNetworkNode.id))) or 0)
    total_edges = int(db.scalar(select(func.count(RailwayNetworkEdge.id))) or 0)
    total_components = int(db.scalar(select(func.count(RailwayNetworkComponent.id))) or 0)

    comp_rows = db.execute(
        select(
            RailwayNetworkComponent.classification,
            func.count(RailwayNetworkComponent.id).label("cnt"),
        ).group_by(RailwayNetworkComponent.classification)
    ).all()
    comp_by_class = {str(r.classification): int(r.cnt or 0) for r in comp_rows}

    deg_agg = db.execute(
        select(
            func.count(case((RailwayNetworkNode.degree == 1, 1))).label("d1"),
            func.count(case((RailwayNetworkNode.degree == 2, 1))).label("d2"),
            func.count(case((RailwayNetworkNode.degree >= 3, 1))).label("d3p"),
        )
    ).one()

    # 6. Train catalogue coverage
    catalogue_trains = int(db.scalar(select(func.count(TrainCatalogue.id))) or 0)
    catalogue_stops = int(db.scalar(select(func.count(TrainCatalogueStop.id))) or 0)
    unique_catalogue_codes = int(
        db.scalar(
            select(func.count(func.distinct(TrainCatalogueStop.station_code))).where(
                TrainCatalogueStop.station_code.is_not(None)
            )
        )
        or 0
    )
    stops_with_times = int(
        db.scalar(
            select(func.count(TrainCatalogueStop.id)).where(
                or_(
                    TrainCatalogueStop.scheduled_arrival.is_not(None),
                    TrainCatalogueStop.scheduled_departure.is_not(None),
                )
            )
        )
        or 0
    )
    stops_missing_times = max(catalogue_stops - stops_with_times, 0)

    payload: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "analysis_run": (
            {
                "id": latest_run.id,
                "status": latest_run.status,
                "completed_at": (
                    latest_run.completed_at.isoformat() if latest_run.completed_at else None
                ),
            }
            if latest_run
            else None
        ),
        "station_coverage": {
            "total_stations": total_stations,
            "with_coordinates": with_coords,
            "without_coordinates": without_coords,
            "coordinate_coverage_pct": _pct(with_coords, total_stations),
            "in_catalogue_count": stations_in_catalogue,
            "absent_from_catalogue_count": stations_absent_catalogue,
            "catalogue_representation_pct": _pct(stations_in_catalogue, total_stations),
            "note": (
                "OSM/DataMeet station records and timetable catalogue station codes are distinct datasets and may not share identical station identities."
            ),
        },
        "infrastructure": {
            "total_track_segments": total_track_segments,
            "total_track_length_km": round(total_track_length_km, 2),
            "conventional_track_segments": conv_segments,
            "conventional_track_length_km": round(conv_length_km, 2),
            "non_conventional_track_segments": non_conv_segments,
            "non_conventional_track_length_km": round(non_conv_length_km, 2),
            "tracks_by_type": tracks_by_type,
            "total_features": total_features,
            "features_by_type": features_by_type,
            "source_note": (
                "OSM-derived mapped features; not an officially verified inventory of Indian Railways infrastructure."
            ),
        },
        "station_connectivity": {
            "verified_connected": verified_conn,
            "probable_connected": probable_conn,
            "multiple_possible_connections": ambiguous_conn,
            "no_track_connection_found": no_track_conn,
            "missing_coordinates": missing_coord_conn,
            "classification_breakdown": [
                {
                    "category": "Mapped and topology-connected",
                    "count": verified_conn,
                },
                {
                    "category": "Mapped with probable connectivity",
                    "count": probable_conn,
                },
                {
                    "category": "Mapped but connectivity ambiguous",
                    "count": ambiguous_conn,
                },
                {
                    "category": "Mapped but no track connection found",
                    "count": no_track_conn,
                },
                {
                    "category": "Coordinates unavailable",
                    "count": missing_coord_conn,
                },
            ],
            "proximity_note": (
                "Proximity to mapped railway tracks does not establish a confirmed physical railway connection."
            ),
        },
        "topology": {
            "analysis_available": latest_run is not None and total_nodes > 0,
            "total_nodes": total_nodes,
            "total_edges": total_edges,
            "total_components": total_components,
            "components_by_classification": comp_by_class,
            "junction_degree_distribution": {
                "degree_1_terminal": int(deg_agg.d1 or 0),
                "degree_2_passthrough": int(deg_agg.d2 or 0),
                "degree_3_plus_junction": int(deg_agg.d3p or 0),
            },
            "note": (
                "Isolated components can represent yards, sidings, industrial railways, incomplete OSM mapping, or genuinely disconnected mapped segments — not necessarily railway network failures."
            ),
        },
        "catalogue_coverage": {
            "total_trains": catalogue_trains,
            "total_stops": catalogue_stops,
            "unique_station_codes": unique_catalogue_codes,
            "stations_absent_from_catalogue": stations_absent_catalogue,
            "stops_with_times": stops_with_times,
            "stops_missing_times": stops_missing_times,
            "timetable_coverage_pct": _pct(stops_with_times, catalogue_stops),
            "source_note": (
                "Coverage reflects the timetable records currently available in TrainTrack."
            ),
        },
        "geographic_coverage": {
            "completeness_measurable": False,
            "completeness_label": "Unavailable",
            "note": (
                "Geographic completeness against the full operational Indian Railways network cannot be measured from OSM imports alone."
            ),
        },
    }

    if use_cache:
        with _CACHE_LOCK:
            _CACHE_DATA = payload
            _CACHE_TS = time.monotonic()

    return payload
