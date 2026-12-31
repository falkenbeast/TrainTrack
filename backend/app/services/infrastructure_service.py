import json
from typing import Any

from shapely.geometry import shape
from shapely.validation import make_valid
from sqlalchemy import case, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.infrastructure import RailwayInfrastructureFeature, RailwayTrack
from app.models.route import Route
from app.models.station import Station
from app.services.geospatial_service import _validate_bbox
from app.utils.ntes_normalizer import normalize_station_code


TRACK_RAILWAY_VALUES = {
    "rail",
    "narrow_gauge",
    "light_rail",
    "subway",
    "tram",
    "monorail",
}

FEATURE_RAILWAY_VALUES = {
    "station",
    "halt",
    "junction",
    "yard",
    "depot",
    "platform",
}

SERVICE_TRACK_TYPES = {"siding", "spur", "yard", "crossover"}


def classify_osm_track(tags: dict[str, Any]) -> str | None:
    """Classify an OSM linear railway feature into a TrainTrack track_type."""
    railway = str(tags.get("railway") or "").strip().lower()
    if railway not in TRACK_RAILWAY_VALUES:
        return None

    service = str(tags.get("service") or "").strip().lower()
    if service in SERVICE_TRACK_TYPES:
        return service

    usage = str(tags.get("usage") or "").strip().lower()
    if usage == "main":
        return "mainline"
    if usage in {"branch", "industrial", "military", "tourism"}:
        return usage

    if railway == "narrow_gauge":
        return "narrow_gauge"
    if railway in {"light_rail", "subway", "tram", "monorail"}:
        return railway
    return "rail"


def classify_osm_feature(tags: dict[str, Any]) -> str | None:
    """Classify an OSM non-track railway feature into a TrainTrack feature_type."""
    railway = str(tags.get("railway") or "").strip().lower()
    if railway in FEATURE_RAILWAY_VALUES:
        return railway
    return None


def _coords_valid_wgs84(coords: Any) -> bool:
    """Recursively verify all coordinates in a GeoJSON coordinate array are valid WGS 84."""
    if not isinstance(coords, (list, tuple)) or len(coords) == 0:
        return False
    if isinstance(coords[0], (int, float)):
        if len(coords) < 2:
            return False
        lon, lat = float(coords[0]), float(coords[1])
        return -180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0
    return all(_coords_valid_wgs84(item) for item in coords)


def validate_and_normalize_geometry(
    geom_dict: dict[str, Any] | None,
    allowed_types: set[str] | None = None,
) -> tuple[Any | None, str | None]:
    """
    Validate a GeoJSON geometry dict using Shapely and return (shapely_geom, error).
    Repairs minor self-intersections with make_valid where possible.
    """
    if not isinstance(geom_dict, dict):
        return None, "Missing geometry object."

    gtype = geom_dict.get("type")
    if allowed_types and gtype not in allowed_types:
        return None, f"Unsupported geometry type: {gtype}"

    coords = geom_dict.get("coordinates")
    if not _coords_valid_wgs84(coords):
        return None, "Invalid or out-of-range WGS 84 coordinates."

    try:
        geom = shape(geom_dict)
    except Exception as exc:
        return None, f"Failed to parse geometry: {exc}"

    if geom.is_empty:
        return None, "Empty geometry."

    if not geom.is_valid:
        try:
            geom = make_valid(geom)
        except Exception as exc:
            return None, f"Invalid geometry could not be repaired: {exc}"
        if geom.is_empty or not geom.is_valid:
            return None, "Invalid geometry."

    if allowed_types and geom.geom_type not in allowed_types:
        return None, f"Repaired geometry type {geom.geom_type} not in {allowed_types}"

    return geom, None


def upsert_railway_tracks_batch(
    db: Session,
    rows: list[dict[str, Any]],
) -> int:
    """
    Idempotently upsert a batch of validated railway track records using PostgreSQL
    ON CONFLICT (source_name, source_feature_id) DO UPDATE.
    """
    if not rows:
        return 0

    stmt = pg_insert(RailwayTrack).values(rows)
    upsert_stmt = stmt.on_conflict_do_update(
        constraint="uq_railway_tracks_source_feature",
        set_={
            "track_type": stmt.excluded.track_type,
            "usage": stmt.excluded.usage,
            "service": stmt.excluded.service,
            "gauge": stmt.excluded.gauge,
            "electrified": stmt.excluded.electrified,
            "name": stmt.excluded.name,
            "operator": stmt.excluded.operator,
            "state": stmt.excluded.state,
            "length_km": stmt.excluded.length_km,
            "geometry": stmt.excluded.geometry,
            "metadata_json": stmt.excluded.metadata_json,
            "data_quality_status": stmt.excluded.data_quality_status,
            "source_updated_at": stmt.excluded.source_updated_at,
            "updated_at": func.now(),
        },
    )
    db.execute(upsert_stmt)
    return len(rows)


def upsert_infrastructure_features_batch(
    db: Session,
    rows: list[dict[str, Any]],
) -> int:
    """
    Idempotently upsert a batch of validated railway infrastructure features using
    PostgreSQL ON CONFLICT (source_name, source_feature_id) DO UPDATE.
    """
    if not rows:
        return 0

    stmt = pg_insert(RailwayInfrastructureFeature).values(rows)
    upsert_stmt = stmt.on_conflict_do_update(
        constraint="uq_railway_infra_source_feature",
        set_={
            "feature_type": stmt.excluded.feature_type,
            "railway_classification": stmt.excluded.railway_classification,
            "name": stmt.excluded.name,
            "station_code": stmt.excluded.station_code,
            "station_id": stmt.excluded.station_id,
            "state": stmt.excluded.state,
            "geometry": stmt.excluded.geometry,
            "centroid_lat": stmt.excluded.centroid_lat,
            "centroid_lon": stmt.excluded.centroid_lon,
            "metadata_json": stmt.excluded.metadata_json,
            "data_quality_status": stmt.excluded.data_quality_status,
            "source_updated_at": stmt.excluded.source_updated_at,
            "updated_at": func.now(),
        },
    )
    db.execute(upsert_stmt)
    return len(rows)


def link_infrastructure_to_stations(db: Session) -> dict[str, int]:
    """
    Link railway_infrastructure_features to master stations by normalized station_code
    and mark verified junctions on stations where OSM reports railway=junction.
    """
    linked_res = db.execute(
        text(
            """
            UPDATE railway_infrastructure_features f
            SET station_id = s.id,
                state = COALESCE(f.state, s.state)
            FROM stations s
            WHERE f.station_id IS NULL
              AND f.station_code IS NOT NULL
              AND UPPER(TRIM(f.station_code)) = s.station_code
            """
        )
    )
    junction_res = db.execute(
        text(
            """
            UPDATE stations s
            SET is_junction = TRUE
            FROM railway_infrastructure_features f
            WHERE f.station_id = s.id
              AND f.feature_type = 'junction'
              AND s.is_junction IS FALSE
            """
        )
    )
    return {
        "features_linked": linked_res.rowcount or 0,
        "stations_marked_junction": junction_res.rowcount or 0,
    }


def find_tracks_in_bounds(
    db: Session,
    min_lon: float,
    min_lat: float,
    max_lon: float,
    max_lat: float,
    track_types: list[str] | None = None,
    zoom: float | None = None,
    limit: int = 1500,
    compact: bool = False,
) -> dict[str, Any]:
    """
    Query physical railway tracks intersecting a WGS 84 bounding box.
    Applies zoom-appropriate filtering and topology-preserving simplification.
    When compact=True, emits only the track_type property used by the map style
    and caps coordinate decimal precision to minimize egress bandwidth.
    """
    b_min_lon, b_min_lat, b_max_lon, b_max_lat = _validate_bbox(
        min_lon, min_lat, max_lon, max_lat
    )
    envelope = func.ST_MakeEnvelope(b_min_lon, b_min_lat, b_max_lon, b_max_lat, 4326)

    effective_types = list(track_types) if track_types else None
    simplify_tol = 0.0
    if zoom is not None:
        if zoom < 7.0:
            simplify_tol = 0.004
            if not effective_types:
                effective_types = ["mainline", "rail", "branch", "narrow_gauge"]
        elif zoom < 10.0:
            simplify_tol = 0.001
            if not effective_types:
                effective_types = ["mainline", "rail", "branch", "narrow_gauge"]
        elif zoom < 12.0:
            simplify_tol = 0.0002

    geom_expr = (
        func.ST_SimplifyPreserveTopology(RailwayTrack.geometry, simplify_tol)
        if simplify_tol > 0
        else RailwayTrack.geometry
    )
    if compact:
        coord_digits = 4 if (zoom is not None and zoom < 10.0) else 5
        geojson_expr = func.ST_AsGeoJSON(geom_expr, coord_digits).label("geojson")
        stmt = select(
            RailwayTrack.id,
            RailwayTrack.track_type,
            geojson_expr,
        ).where(func.ST_Intersects(RailwayTrack.geometry, envelope))
    else:
        stmt = select(
            RailwayTrack.id,
            RailwayTrack.source_name,
            RailwayTrack.source_feature_id,
            RailwayTrack.track_type,
            RailwayTrack.usage,
            RailwayTrack.service,
            RailwayTrack.gauge,
            RailwayTrack.electrified,
            RailwayTrack.name,
            RailwayTrack.operator,
            RailwayTrack.state,
            RailwayTrack.length_km,
            func.ST_AsGeoJSON(geom_expr).label("geojson"),
        ).where(func.ST_Intersects(RailwayTrack.geometry, envelope))

    if effective_types:
        stmt = stmt.where(RailwayTrack.track_type.in_(effective_types))

    # Prioritize primary railway corridors ahead of sidings/yards/spurs (deterministic tie-breaker for stable ETags).
    if zoom is not None and zoom < 7.0:
        stmt = stmt.order_by(
            RailwayTrack.length_km.desc().nullslast(),
            RailwayTrack.id.asc(),
        ).limit(limit)
    else:
        primary_priority = case(
            (RailwayTrack.track_type.in_(["mainline", "rail", "branch", "narrow_gauge"]), 0),
            else_=1,
        )
        stmt = stmt.order_by(primary_priority.asc(), RailwayTrack.id.asc()).limit(limit)
    rows = db.execute(stmt).all()

    features: list[dict[str, Any]] = []
    if compact:
        for r in rows:
            if not r.geojson:
                continue
            features.append(
                {
                    "type": "Feature",
                    "id": r.id,
                    "geometry": json.loads(r.geojson),
                    "properties": {"track_type": r.track_type},
                }
            )
    else:
        for r in rows:
            if not r.geojson:
                continue
            features.append(
                {
                    "type": "Feature",
                    "id": r.id,
                    "geometry": json.loads(r.geojson),
                    "properties": {
                        "id": r.id,
                        "source_name": r.source_name,
                        "source_feature_id": r.source_feature_id,
                        "track_type": r.track_type,
                        "usage": r.usage,
                        "service": r.service,
                        "gauge": r.gauge,
                        "electrified": r.electrified,
                        "name": r.name,
                        "operator": r.operator,
                        "state": r.state,
                        "length_km": round(float(r.length_km), 3)
                        if r.length_km is not None
                        else None,
                    },
                }
            )

    return {
        "type": "FeatureCollection",
        "count": len(features),
        "features": features,
    }


def find_infrastructure_in_bounds(
    db: Session,
    min_lon: float,
    min_lat: float,
    max_lon: float,
    max_lat: float,
    feature_types: list[str] | None = None,
    limit: int = 1000,
    compact: bool = False,
) -> dict[str, Any]:
    """
    Query railway infrastructure features (junctions, yards, depots, platforms,
    stations) intersecting a WGS 84 bounding box as a GeoJSON FeatureCollection.
    When compact=True, emits only properties read by map layers and rounds coordinates.
    """
    b_min_lon, b_min_lat, b_max_lon, b_max_lat = _validate_bbox(
        min_lon, min_lat, max_lon, max_lat
    )
    envelope = func.ST_MakeEnvelope(b_min_lon, b_min_lat, b_max_lon, b_max_lat, 4326)

    if compact:
        stmt = select(
            RailwayInfrastructureFeature.id,
            RailwayInfrastructureFeature.feature_type,
            RailwayInfrastructureFeature.name,
            RailwayInfrastructureFeature.station_code,
            func.ST_AsGeoJSON(RailwayInfrastructureFeature.geometry, 5).label("geojson"),
        ).where(func.ST_Intersects(RailwayInfrastructureFeature.geometry, envelope))
    else:
        stmt = select(
            RailwayInfrastructureFeature.id,
            RailwayInfrastructureFeature.source_name,
            RailwayInfrastructureFeature.source_feature_id,
            RailwayInfrastructureFeature.feature_type,
            RailwayInfrastructureFeature.railway_classification,
            RailwayInfrastructureFeature.name,
            RailwayInfrastructureFeature.station_code,
            RailwayInfrastructureFeature.station_id,
            RailwayInfrastructureFeature.state,
            RailwayInfrastructureFeature.centroid_lat,
            RailwayInfrastructureFeature.centroid_lon,
            func.ST_AsGeoJSON(RailwayInfrastructureFeature.geometry).label("geojson"),
        ).where(func.ST_Intersects(RailwayInfrastructureFeature.geometry, envelope))

    if feature_types:
        stmt = stmt.where(RailwayInfrastructureFeature.feature_type.in_(feature_types))

    stmt = stmt.order_by(RailwayInfrastructureFeature.id.asc()).limit(limit)
    rows = db.execute(stmt).all()

    features: list[dict[str, Any]] = []
    if compact:
        for r in rows:
            if not r.geojson:
                continue
            props: dict[str, Any] = {"feature_type": r.feature_type}
            if r.feature_type == "junction":
                if r.name is not None:
                    props["name"] = r.name
                if r.station_code is not None:
                    props["station_code"] = r.station_code
            features.append(
                {
                    "type": "Feature",
                    "id": r.id,
                    "geometry": json.loads(r.geojson),
                    "properties": props,
                }
            )
    else:
        for r in rows:
            if not r.geojson:
                continue
            features.append(
                {
                    "type": "Feature",
                    "id": r.id,
                    "geometry": json.loads(r.geojson),
                    "properties": {
                        "id": r.id,
                        "source_name": r.source_name,
                        "source_feature_id": r.source_feature_id,
                        "feature_type": r.feature_type,
                        "railway_classification": r.railway_classification,
                        "name": r.name,
                        "station_code": r.station_code,
                        "station_id": r.station_id,
                        "state": r.state,
                        "centroid_lat": r.centroid_lat,
                        "centroid_lon": r.centroid_lon,
                    },
                }
            )

    return {
        "type": "FeatureCollection",
        "count": len(features),
        "features": features,
    }


def get_infrastructure_feature_by_id(
    db: Session,
    feature_id: int,
) -> dict[str, Any] | None:
    """Fetch a single railway infrastructure feature with full metadata and GeoJSON."""
    stmt = select(
        RailwayInfrastructureFeature.id,
        RailwayInfrastructureFeature.source_name,
        RailwayInfrastructureFeature.source_feature_id,
        RailwayInfrastructureFeature.feature_type,
        RailwayInfrastructureFeature.railway_classification,
        RailwayInfrastructureFeature.name,
        RailwayInfrastructureFeature.station_code,
        RailwayInfrastructureFeature.station_id,
        RailwayInfrastructureFeature.state,
        RailwayInfrastructureFeature.centroid_lat,
        RailwayInfrastructureFeature.centroid_lon,
        RailwayInfrastructureFeature.metadata_json,
        RailwayInfrastructureFeature.data_quality_status,
        RailwayInfrastructureFeature.imported_at,
        func.ST_AsGeoJSON(RailwayInfrastructureFeature.geometry).label("geojson"),
    ).where(RailwayInfrastructureFeature.id == feature_id)

    row = db.execute(stmt).first()
    if row is None:
        return None

    return {
        "id": row.id,
        "source_name": row.source_name,
        "source_feature_id": row.source_feature_id,
        "feature_type": row.feature_type,
        "railway_classification": row.railway_classification,
        "name": row.name,
        "station_code": row.station_code,
        "station_id": row.station_id,
        "state": row.state,
        "centroid_lat": row.centroid_lat,
        "centroid_lon": row.centroid_lon,
        "metadata": row.metadata_json or {},
        "data_quality_status": row.data_quality_status,
        "imported_at": row.imported_at.isoformat() if row.imported_at else None,
        "geometry": json.loads(row.geojson) if row.geojson else None,
    }


def get_infrastructure_coverage(db: Session) -> dict[str, Any]:
    """Summarize verified railway infrastructure and station coverage in PostgreSQL."""
    track_rows = db.execute(
        select(
            RailwayTrack.track_type,
            func.count(RailwayTrack.id).label("count"),
            func.coalesce(func.sum(RailwayTrack.length_km), 0.0).label("length_km"),
        ).group_by(RailwayTrack.track_type)
    ).all()

    tracks_by_type = {
        r.track_type: {
            "count": int(r.count),
            "length_km": round(float(r.length_km), 2),
        }
        for r in track_rows
    }
    total_track_count = sum(v["count"] for v in tracks_by_type.values())
    total_track_km = round(sum(v["length_km"] for v in tracks_by_type.values()), 2)

    infra_rows = db.execute(
        select(
            RailwayInfrastructureFeature.feature_type,
            func.count(RailwayInfrastructureFeature.id).label("count"),
        ).group_by(RailwayInfrastructureFeature.feature_type)
    ).all()
    features_by_type = {r.feature_type: int(r.count) for r in infra_rows}

    station_stats = db.execute(
        select(
            func.count(Station.id).label("total"),
            func.count(Station.latitude).label("with_coordinates"),
            func.count(Station.id)
            .filter(Station.is_junction.is_(True))
            .label("junctions"),
        )
    ).first()

    state_rows = db.execute(
        select(
            Station.state,
            func.count(Station.id).label("station_count"),
        )
        .where(Station.state.is_not(None))
        .group_by(Station.state)
        .order_by(func.count(Station.id).desc())
    ).all()

    route_stats = db.execute(
        select(
            func.count(Route.id).label("total"),
            func.count(Route.route_geometry).label("with_geometry"),
        )
    ).first()

    return {
        "tracks": {
            "total_segments": total_track_count,
            "total_length_km": total_track_km,
            "by_type": tracks_by_type,
        },
        "infrastructure_features": {
            "total": sum(features_by_type.values()),
            "by_type": features_by_type,
        },
        "stations": {
            "total": int(station_stats.total or 0),
            "with_coordinates": int(station_stats.with_coordinates or 0),
            "without_coordinates": int(
                (station_stats.total or 0) - (station_stats.with_coordinates or 0)
            ),
            "junctions": int(station_stats.junctions or 0),
            "by_state": [
                {"state": r.state, "station_count": int(r.station_count)}
                for r in state_rows
            ],
        },
        "routes": {
            "total": int(route_stats.total or 0),
            "with_geometry": int(route_stats.with_geometry or 0),
        },
    }
