from collections import defaultdict
import heapq
import json
import math
from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import cast, func, select, text
from sqlalchemy.orm import Session

from app.models.route import Route, RouteStop
from app.models.station import Station
from app.models.station_classification import StationClassification
from app.services.station_enrichment_service import get_station_enrichment_map
from app.services.station_geolocation_service import validate_coordinates
from app.utils.ntes_normalizer import normalize_station_code


def _validate_bbox(
    min_lon: float,
    min_lat: float,
    max_lon: float,
    max_lat: float,
) -> tuple[float, float, float, float]:
    min_lat_v, min_lon_v = validate_coordinates(min_lat, min_lon)
    max_lat_v, max_lon_v = validate_coordinates(max_lat, max_lon)
    if min_lon_v >= max_lon_v or min_lat_v >= max_lat_v:
        raise ValueError(
            "Bounding box requires min_lon < max_lon and min_lat < max_lat."
        )
    return min_lon_v, min_lat_v, max_lon_v, max_lat_v


def find_stations_nearby(
    db: Session,
    latitude: float,
    longitude: float,
    radius_km: float = 25.0,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Find geographically located stations within radius_km using PostGIS."""
    lat, lon = validate_coordinates(latitude, longitude)
    if radius_km <= 0 or radius_km > 2000:
        raise ValueError("radius_km must be between 0 and 2000.")

    ref_geog = func.ST_GeogFromText(f"POINT({lon} {lat})")
    distance_expr = (func.ST_Distance(Station.location, ref_geog) / 1000.0).label(
        "distance_km"
    )

    stmt = (
        select(
            Station.station_code,
            Station.station_name,
            Station.latitude,
            Station.longitude,
            Station.zone,
            Station.state,
            distance_expr,
        )
        .where(
            Station.location.is_not(None),
            func.ST_DWithin(Station.location, ref_geog, radius_km * 1000.0),
        )
        .order_by(distance_expr.asc())
        .limit(limit)
    )

    rows = db.execute(stmt).all()
    return [
        {
            "station_code": r.station_code,
            "station_name": r.station_name,
            "latitude": r.latitude,
            "longitude": r.longitude,
            "zone": r.zone,
            "state": r.state,
            "distance_km": round(float(r.distance_km), 3),
        }
        for r in rows
    ]


def find_stations_in_bounds(
    db: Session,
    min_lon: float,
    min_lat: float,
    max_lon: float,
    max_lat: float,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Find stations inside a WGS 84 bounding box using PostGIS GiST index."""
    b_min_lon, b_min_lat, b_max_lon, b_max_lat = _validate_bbox(
        min_lon, min_lat, max_lon, max_lat
    )
    envelope = cast(
        func.ST_MakeEnvelope(b_min_lon, b_min_lat, b_max_lon, b_max_lat, 4326),
        Geography,
    )

    stmt = (
        select(
            Station.station_code,
            Station.station_name,
            Station.latitude,
            Station.longitude,
            Station.zone,
            Station.state,
            StationClassification.station_category,
            StationClassification.confidence.label("classification_confidence"),
        )
        .outerjoin(
            StationClassification,
            StationClassification.station_code == Station.station_code,
        )
        .where(
            Station.location.is_not(None),
            func.ST_Intersects(Station.location, envelope),
        )
        .order_by(Station.station_code.asc())
        .limit(limit)
    )
    rows = db.execute(stmt).all()
    enrichment_map = get_station_enrichment_map(db)
    results = []
    for r in rows:
        code = str(r.station_code or "").strip().upper()
        enr = enrichment_map.get(code, {})
        results.append(
            {
                "station_code": r.station_code,
                "station_name": r.station_name,
                "latitude": r.latitude,
                "longitude": r.longitude,
                "zone": r.zone or enr.get("zone"),
                "state": r.state or enr.get("state"),
                "station_category": r.station_category or "regional_station",
                "classification_confidence": r.classification_confidence or "LOW",
            }
        )
    return results


def find_routes_in_bounds(
    db: Session,
    min_lon: float,
    min_lat: float,
    max_lon: float,
    max_lat: float,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Find active routes whose geometry intersects a WGS 84 bounding box."""
    b_min_lon, b_min_lat, b_max_lon, b_max_lat = _validate_bbox(
        min_lon, min_lat, max_lon, max_lat
    )
    envelope = cast(
        func.ST_MakeEnvelope(b_min_lon, b_min_lat, b_max_lon, b_max_lat, 4326),
        Geography,
    )

    stmt = (
        select(
            Route.id,
            Route.train_id,
            Route.route_name,
            Route.total_distance_km,
            Route.station_count,
            Route.is_active,
        )
        .where(
            Route.route_geometry.is_not(None),
            func.ST_Intersects(Route.route_geometry, envelope),
        )
        .order_by(Route.id.asc())
        .limit(limit)
    )
    rows = db.execute(stmt).all()
    return [
        {
            "route_id": r.id,
            "route_name": r.route_name,
            "total_distance_km": r.total_distance_km,
            "station_count": r.station_count,
            "is_active": r.is_active,
            "geometry_source": "STATION_SEQUENCE_APPROXIMATION",
        }
        for r in rows
    ]


def get_route_geometry(db: Session, route_id: int) -> dict[str, Any] | None:
    """Retrieve GeoJSON geometry for a route, handling missing geometry safely."""
    stmt = select(
        Route.id,
        Route.route_name,
        Route.total_distance_km,
        Route.station_count,
        func.ST_AsGeoJSON(Route.route_geometry).label("geojson"),
    ).where(Route.id == route_id)

    row = db.execute(stmt).one_or_none()
    if row is None:
        return None

    located_count = db.execute(
        select(func.count(RouteStop.id))
        .join(Station, RouteStop.station_id == Station.id)
        .where(
            RouteStop.route_id == route_id,
            Station.location.is_not(None),
        )
    ).scalar_one()

    geojson = json.loads(row.geojson) if row.geojson else None
    return {
        "route_id": row.id,
        "route_name": row.route_name,
        "total_distance_km": row.total_distance_km,
        "station_count": row.station_count,
        "located_stop_count": located_count,
        "geometry_available": geojson is not None,
        "geometry_source": (
            "STATION_SEQUENCE_APPROXIMATION" if geojson is not None else "UNAVAILABLE"
        ),
        "geometry": geojson,
    }


def calculate_station_distance_km(
    db: Session,
    station_code_a: str,
    station_code_b: str,
) -> float | None:
    """Calculate spheroidal PostGIS distance (km) between two located stations."""
    code_a = normalize_station_code(station_code_a)
    code_b = normalize_station_code(station_code_b)
    if not code_a or not code_b:
        return None

    row = db.execute(
        text(
            "SELECT ST_Distance(a.location, b.location) / 1000.0 AS km "
            "FROM stations a, stations b "
            "WHERE a.station_code = :code_a AND b.station_code = :code_b "
            "AND a.location IS NOT NULL AND b.location IS NOT NULL"
        ),
        {"code_a": code_a, "code_b": code_b},
    ).one_or_none()

    return round(float(row[0]), 3) if row is not None else None


def validate_spatial_data(db: Session) -> dict[str, Any]:
    """Audit station and route spatial coverage and PostGIS geometry validity."""
    station_stats = db.execute(
        text(
            "SELECT "
            "COUNT(*) AS total, "
            "COUNT(location) AS located, "
            "COUNT(*) FILTER (WHERE location IS NOT NULL AND NOT ST_IsValid(location::geometry)) AS invalid "
            "FROM stations"
        )
    ).one()

    route_stats = db.execute(
        text(
            "SELECT "
            "COUNT(*) AS total, "
            "COUNT(route_geometry) AS with_geometry, "
            "COUNT(*) FILTER (WHERE route_geometry IS NOT NULL AND NOT ST_IsValid(route_geometry::geometry)) AS invalid "
            "FROM routes"
        )
    ).one()

    return {
        "stations_total": station_stats[0],
        "stations_located": station_stats[1],
        "stations_invalid": station_stats[2],
        "routes_total": route_stats[0],
        "routes_with_geometry": route_stats[1],
        "routes_invalid": route_stats[2],
    }


def _haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def _pt_to_bbox_dist(
    lon: float, lat: float, minx: float, miny: float, maxx: float, maxy: float
) -> float:
    dx = max(minx - lon, 0.0, lon - maxx)
    dy = max(miny - lat, 0.0, lat - maxy)
    return math.hypot(dx, dy)


def get_train_matched_route_geometry(
    db: Session,
    train_number: str,
    journey_date: str | None = None,
) -> dict[str, Any]:
    """
    Match connected physical railway_tracks geometries along a train's ordered
    station sequence.

    1. Serves persisted topology-aware geometry from `catalogue_route_geometries`
       when available (with `geometry_quality`: COMPLETE / PARTIAL / DISCONNECTED / UNAVAILABLE).
    2. Computes and persists on-demand for `TrainCatalogue` trains not yet cached.
    3. Falls back to `journeys` + `journey_stops` for non-catalogue journeys.
    4. Never fabricates straight-line chords for unmapped gaps.
    """
    from app.services.catalogue_route_geometry_service import (
        compute_and_persist_catalogue_route_geometry,
        get_persisted_catalogue_route_geometry,
    )

    persisted = get_persisted_catalogue_route_geometry(db, train_number)
    if persisted is not None:
        persisted["journey_date"] = journey_date
        return persisted

    computed = compute_and_persist_catalogue_route_geometry(
        db, train_number, commit=True
    )
    if computed is not None:
        computed["journey_date"] = journey_date
        return computed

    target_journey_id = db.execute(
        text(
            """
            SELECT j.id
            FROM journeys j
            JOIN trains t ON j.train_id = t.id
            WHERE t.train_number = :tn
              AND (CAST(:jd AS text) IS NULL OR j.journey_date = CAST(:jd AS date))
            ORDER BY j.journey_date DESC
            LIMIT 1
            """
        ),
        {"tn": train_number, "jd": journey_date},
    ).scalar_one_or_none()

    if target_journey_id is None:
        return {
            "train_number": train_number,
            "journey_date": journey_date,
            "total_stops": 0,
            "located_stops": 0,
            "matched_segments": 0,
            "incomplete_coverage": True,
            "geometry_available": False,
            "geometry_source": "UNAVAILABLE",
            "geometry": None,
        }

    stop_rows = db.execute(
        text(
            """
            SELECT js.stop_sequence, s.longitude, s.latitude
            FROM journey_stops js
            LEFT JOIN stations s ON js.station_id = s.id
            WHERE js.journey_id = :jid
            ORDER BY js.stop_sequence ASC
            """
        ),
        {"jid": target_journey_id},
    ).all()

    total_stops = len(stop_rows)
    located = [(int(r[0]), float(r[1]), float(r[2])) for r in stop_rows if r[1] is not None and r[2] is not None]
    located_stops = len(located)

    if located_stops < 2:
        return {
            "train_number": train_number,
            "journey_date": journey_date,
            "total_stops": total_stops,
            "located_stops": located_stops,
            "matched_segments": 0,
            "incomplete_coverage": True,
            "geometry_available": False,
            "geometry_source": "UNAVAILABLE",
            "geometry": None,
        }

    candidate_rows = db.execute(
        text(
            """
            WITH located AS (
                SELECT js.stop_sequence, s.location::geometry AS pt
                FROM journey_stops js
                JOIN stations s ON js.station_id = s.id
                WHERE js.journey_id = :jid
                  AND s.location IS NOT NULL
                ORDER BY js.stop_sequence ASC
            ),
            segs AS (
                SELECT ST_MakeLine(pt, LEAD(pt) OVER (ORDER BY stop_sequence)) AS seg_line
                FROM located
            ),
            valid_segs AS (
                SELECT seg_line
                FROM segs
                WHERE seg_line IS NOT NULL
                  AND ST_Length(seg_line::geography) < 250000
            )
            SELECT DISTINCT
                rt.id,
                rt.track_type,
                rt.name,
                rt.length_km,
                ST_X(ST_StartPoint(ST_GeometryN(rt.geometry, 1))) AS sx,
                ST_Y(ST_StartPoint(ST_GeometryN(rt.geometry, 1))) AS sy,
                ST_X(ST_EndPoint(ST_GeometryN(rt.geometry, 1))) AS ex,
                ST_Y(ST_EndPoint(ST_GeometryN(rt.geometry, 1))) AS ey,
                ST_XMin(rt.geometry) AS minx,
                ST_YMin(rt.geometry) AS miny,
                ST_XMax(rt.geometry) AS maxx,
                ST_YMax(rt.geometry) AS maxy
            FROM railway_tracks rt
            JOIN valid_segs vs
              ON rt.geometry && ST_Expand(vs.seg_line, 0.008)
             AND ST_DWithin(rt.geometry, vs.seg_line, 0.008)
            WHERE rt.track_type IN ('mainline', 'rail', 'branch', 'narrow_gauge', 'crossover')
            """
        ),
        {"jid": target_journey_id},
    ).all()

    if not candidate_rows:
        return {
            "train_number": train_number,
            "journey_date": journey_date,
            "total_stops": total_stops,
            "located_stops": located_stops,
            "matched_segments": 0,
            "incomplete_coverage": True,
            "geometry_available": False,
            "geometry_source": "UNAVAILABLE",
            "geometry": None,
        }

    def _snap(lon: float, lat: float) -> tuple[float, float]:
        return (round(lon, 4), round(lat, 4))

    adj: dict[tuple[float, float], list[tuple[tuple[float, float], float, int]]] = defaultdict(list)
    track_meta: dict[int, tuple[tuple[float, float], tuple[float, float], float, float, float, float, float]] = {}

    for tid, ttype, name, lkm, sx, sy, ex, ey, minx, miny, maxx, maxy in candidate_rows:
        if None in (sx, sy, ex, ey, minx, miny, maxx, maxy):
            continue
        u = _snap(float(sx), float(sy))
        v = _snap(float(ex), float(ey))
        w = max(0.01, float(lkm or _haversine_km(float(sx), float(sy), float(ex), float(ey))))
        if ttype in ("branch", "narrow_gauge", "crossover"):
            w *= 1.15
        if name and "line" in name.lower() and any(
            k in name.lower() for k in ("blue", "metro", "aqua", "magenta", "yellow", "pink", "violet")
        ):
            w *= 20.0
        adj[u].append((v, w, int(tid)))
        adj[v].append((u, w, int(tid)))
        track_meta[int(tid)] = (
            u,
            v,
            float(minx),
            float(miny),
            float(maxx),
            float(maxy),
            w,
        )

    used_ids: list[int] = []
    used_set: set[int] = set()
    covered_hops = 0
    total_hops = 0

    def _add_tid(tid: int) -> None:
        if tid not in used_set:
            used_set.add(tid)
            used_ids.append(tid)

    for i in range(len(located) - 1):
        _, lon1, lat1 = located[i]
        _, lon2, lat2 = located[i + 1]
        d_km = _haversine_km(lon1, lat1, lon2, lat2)
        if d_km > 250.0:
            continue
        total_hops += 1

        near_a = [
            tid
            for tid, m in track_meta.items()
            if _pt_to_bbox_dist(lon1, lat1, m[2], m[3], m[4], m[5]) <= 0.008
        ]
        near_b_list = [
            tid
            for tid, m in track_meta.items()
            if _pt_to_bbox_dist(lon2, lat2, m[2], m[3], m[4], m[5]) <= 0.008
        ]
        near_b = set(near_b_list)

        direct = [tid for tid in near_a if tid in near_b]
        if direct:
            best_tid = min(direct, key=lambda t: track_meta[t][6])
            _add_tid(best_tid)
            covered_hops += 1
            continue

        start_edge: dict[tuple[float, float], int] = {}
        for tid in near_a:
            u, v = track_meta[tid][0], track_meta[tid][1]
            start_edge.setdefault(u, tid)
            start_edge.setdefault(v, tid)

        end_edge: dict[tuple[float, float], int] = {}
        for tid in near_b_list:
            u, v = track_meta[tid][0], track_meta[tid][1]
            end_edge.setdefault(u, tid)
            end_edge.setdefault(v, tid)

        if not start_edge or not end_edge:
            continue

        max_cost = max(d_km * 1.8, d_km + 8.0)
        pq: list[tuple[float, tuple[float, float]]] = []
        dist: dict[tuple[float, float], float] = {}
        parent: dict[tuple[float, float], tuple[tuple[float, float], int]] = {}
        origin_node: dict[tuple[float, float], tuple[float, float]] = {}

        for s in start_edge:
            dist[s] = 0.0
            origin_node[s] = s
            heapq.heappush(pq, (0.0, s))

        found: tuple[float, float] | None = None
        while pq:
            cost, u = heapq.heappop(pq)
            if cost > dist.get(u, 1e18):
                continue
            if u in end_edge:
                found = u
                break
            if cost > max_cost:
                continue
            for v, w, tid in adj[u]:
                nc = cost + w
                if nc < dist.get(v, 1e18) and nc <= max_cost:
                    dist[v] = nc
                    parent[v] = (u, tid)
                    origin_node[v] = origin_node[u]
                    heapq.heappush(pq, (nc, v))

        if found is not None:
            covered_hops += 1
            start_n = origin_node.get(found)
            if start_n and _haversine_km(lon1, lat1, start_n[0], start_n[1]) > 0.25:
                _add_tid(start_edge[start_n])
            if _haversine_km(lon2, lat2, found[0], found[1]) > 0.25:
                _add_tid(end_edge[found])
            cur = found
            while cur in parent:
                prev, tid = parent[cur]
                _add_tid(tid)
                cur = prev

    if not used_ids:
        return {
            "train_number": train_number,
            "journey_date": journey_date,
            "total_stops": total_stops,
            "located_stops": located_stops,
            "matched_segments": 0,
            "incomplete_coverage": True,
            "geometry_available": False,
            "geometry_source": "UNAVAILABLE",
            "geometry": None,
        }

    geojson_str = db.execute(
        text(
            """
            SELECT ST_AsGeoJSON(
                ST_SimplifyPreserveTopology(ST_Collect(geometry), 0.0005)
            )
            FROM railway_tracks
            WHERE id = ANY(:ids)
            """
        ),
        {"ids": used_ids},
    ).scalar_one_or_none()

    if not geojson_str:
        return {
            "train_number": train_number,
            "journey_date": journey_date,
            "total_stops": total_stops,
            "located_stops": located_stops,
            "matched_segments": 0,
            "incomplete_coverage": True,
            "geometry_available": False,
            "geometry_source": "UNAVAILABLE",
            "geometry": None,
        }

    geojson = json.loads(geojson_str)
    incomplete = located_stops < total_stops or covered_hops < total_hops

    return {
        "train_number": train_number,
        "journey_date": journey_date,
        "total_stops": total_stops,
        "located_stops": located_stops,
        "matched_segments": len(used_ids),
        "covered_hops": covered_hops,
        "total_hops": total_hops,
        "incomplete_coverage": incomplete,
        "geometry_available": True,
        "geometry_source": "OSM_CONNECTED_TRACK_GRAPH",
        "geometry": geojson,
    }


def match_located_stops_to_railway_tracks(
    db: Session,
    located_stops: list[tuple[int, float, float]],
) -> dict[str, Any]:
    """
    Match an arbitrary ordered sequence of (sequence, lon, lat) stops to
    connected physical railway_tracks geometries using the topology-aware
    corridor + Dijkstra shortest-path graph.

    Never fabricates straight-line chords for unmapped gaps.
    Returns matched geometry plus per-hop coverage & unmatched hop indices.
    """
    if len(located_stops) < 2:
        return {
            "matched_segments": 0,
            "covered_hops": 0,
            "total_hops": 0,
            "unmatched_hop_indices": [],
            "geometry_available": False,
            "geometry_source": "UNAVAILABLE",
            "geometry": None,
        }

    # Build consecutive segment WKT list (under 250 km) for fast PostGIS corridor query
    seg_wkts: list[str] = []
    for i in range(len(located_stops) - 1):
        _, lon1, lat1 = located_stops[i]
        _, lon2, lat2 = located_stops[i + 1]
        if _haversine_km(lon1, lat1, lon2, lat2) <= 250.0:
            seg_wkts.append(f"LINESTRING({lon1} {lat1}, {lon2} {lat2})")

    if not seg_wkts:
        return {
            "matched_segments": 0,
            "covered_hops": 0,
            "total_hops": 0,
            "unmatched_hop_indices": [],
            "geometry_available": False,
            "geometry_source": "UNAVAILABLE",
            "geometry": None,
        }

    candidate_rows = db.execute(
        text(
            """
            WITH segs AS (
                SELECT ST_GeomFromText(wkt, 4326) AS seg_line
                FROM unnest(CAST(:wkts AS text[])) AS wkt
            )
            SELECT DISTINCT
                rt.id,
                rt.track_type,
                rt.name,
                rt.length_km,
                ST_X(ST_StartPoint(ST_GeometryN(rt.geometry, 1))) AS sx,
                ST_Y(ST_StartPoint(ST_GeometryN(rt.geometry, 1))) AS sy,
                ST_X(ST_EndPoint(ST_GeometryN(rt.geometry, 1))) AS ex,
                ST_Y(ST_EndPoint(ST_GeometryN(rt.geometry, 1))) AS ey,
                ST_XMin(rt.geometry) AS minx,
                ST_YMin(rt.geometry) AS miny,
                ST_XMax(rt.geometry) AS maxx,
                ST_YMax(rt.geometry) AS maxy
            FROM railway_tracks rt
            JOIN segs s
              ON rt.geometry && ST_Expand(s.seg_line, 0.008)
             AND ST_DWithin(rt.geometry, s.seg_line, 0.008)
            WHERE rt.track_type IN ('mainline', 'rail', 'branch', 'narrow_gauge', 'crossover')
            """
        ),
        {"wkts": seg_wkts},
    ).all()

    if not candidate_rows:
        total_hops = len(seg_wkts)
        return {
            "matched_segments": 0,
            "covered_hops": 0,
            "total_hops": total_hops,
            "unmatched_hop_indices": list(range(len(located_stops) - 1)),
            "geometry_available": False,
            "geometry_source": "UNAVAILABLE",
            "geometry": None,
        }

    def _snap(lon: float, lat: float) -> tuple[float, float]:
        return (round(lon, 4), round(lat, 4))

    adj: dict[tuple[float, float], list[tuple[tuple[float, float], float, int]]] = defaultdict(list)
    track_meta: dict[int, tuple[tuple[float, float], tuple[float, float], float, float, float, float, float]] = {}

    for tid, ttype, name, lkm, sx, sy, ex, ey, minx, miny, maxx, maxy in candidate_rows:
        if None in (sx, sy, ex, ey, minx, miny, maxx, maxy):
            continue
        u = _snap(float(sx), float(sy))
        v = _snap(float(ex), float(ey))
        w = max(0.01, float(lkm or _haversine_km(float(sx), float(sy), float(ex), float(ey))))
        if ttype in ("branch", "narrow_gauge", "crossover"):
            w *= 1.15
        if name and "line" in name.lower() and any(
            k in name.lower() for k in ("blue", "metro", "aqua", "magenta", "yellow", "pink", "violet")
        ):
            w *= 20.0
        adj[u].append((v, w, int(tid)))
        adj[v].append((u, w, int(tid)))
        track_meta[int(tid)] = (
            u,
            v,
            float(minx),
            float(miny),
            float(maxx),
            float(maxy),
            w,
        )

    used_ids: list[int] = []
    used_set: set[int] = set()
    covered_hops = 0
    total_hops = 0
    unmatched_hop_indices: list[int] = []

    def _add_tid(tid: int) -> None:
        if tid not in used_set:
            used_set.add(tid)
            used_ids.append(tid)

    for i in range(len(located_stops) - 1):
        _, lon1, lat1 = located_stops[i]
        _, lon2, lat2 = located_stops[i + 1]
        d_km = _haversine_km(lon1, lat1, lon2, lat2)
        if d_km > 250.0:
            unmatched_hop_indices.append(i)
            continue
        total_hops += 1

        near_a = [
            tid
            for tid, m in track_meta.items()
            if _pt_to_bbox_dist(lon1, lat1, m[2], m[3], m[4], m[5]) <= 0.008
        ]
        near_b_list = [
            tid
            for tid, m in track_meta.items()
            if _pt_to_bbox_dist(lon2, lat2, m[2], m[3], m[4], m[5]) <= 0.008
        ]
        near_b = set(near_b_list)

        direct = [tid for tid in near_a if tid in near_b]
        if direct:
            best_tid = min(direct, key=lambda t: track_meta[t][6])
            _add_tid(best_tid)
            covered_hops += 1
            continue

        start_edge: dict[tuple[float, float], int] = {}
        for tid in near_a:
            u, v = track_meta[tid][0], track_meta[tid][1]
            start_edge.setdefault(u, tid)
            start_edge.setdefault(v, tid)

        end_edge: dict[tuple[float, float], int] = {}
        for tid in near_b_list:
            u, v = track_meta[tid][0], track_meta[tid][1]
            end_edge.setdefault(u, tid)
            end_edge.setdefault(v, tid)

        if not start_edge or not end_edge:
            unmatched_hop_indices.append(i)
            continue

        max_cost = max(d_km * 1.8, d_km + 8.0)
        pq: list[tuple[float, tuple[float, float]]] = []
        dist: dict[tuple[float, float], float] = {}
        parent: dict[tuple[float, float], tuple[tuple[float, float], int]] = {}
        origin_node: dict[tuple[float, float], tuple[float, float]] = {}

        for s in start_edge:
            dist[s] = 0.0
            origin_node[s] = s
            heapq.heappush(pq, (0.0, s))

        found: tuple[float, float] | None = None
        while pq:
            cost, u = heapq.heappop(pq)
            if cost > dist.get(u, 1e18):
                continue
            if u in end_edge:
                found = u
                break
            if cost > max_cost:
                continue
            for v, w, tid in adj[u]:
                nc = cost + w
                if nc < dist.get(v, 1e18) and nc <= max_cost:
                    dist[v] = nc
                    parent[v] = (u, tid)
                    origin_node[v] = origin_node[u]
                    heapq.heappush(pq, (nc, v))

        if found is not None:
            covered_hops += 1
            start_n = origin_node.get(found)
            if start_n and _haversine_km(lon1, lat1, start_n[0], start_n[1]) > 0.25:
                _add_tid(start_edge[start_n])
            if _haversine_km(lon2, lat2, found[0], found[1]) > 0.25:
                _add_tid(end_edge[found])
            cur = found
            while cur in parent:
                prev, tid = parent[cur]
                _add_tid(tid)
                cur = prev
        else:
            unmatched_hop_indices.append(i)

    if not used_ids:
        return {
            "matched_segments": 0,
            "covered_hops": covered_hops,
            "total_hops": total_hops,
            "unmatched_hop_indices": unmatched_hop_indices,
            "geometry_available": False,
            "geometry_source": "UNAVAILABLE",
            "geometry": None,
        }

    geojson_str = db.execute(
        text(
            """
            SELECT ST_AsGeoJSON(
                ST_SimplifyPreserveTopology(ST_Collect(geometry), 0.0005)
            )
            FROM railway_tracks
            WHERE id = ANY(:ids)
            """
        ),
        {"ids": used_ids},
    ).scalar_one_or_none()

    if not geojson_str:
        return {
            "matched_segments": 0,
            "covered_hops": covered_hops,
            "total_hops": total_hops,
            "unmatched_hop_indices": unmatched_hop_indices,
            "geometry_available": False,
            "geometry_source": "UNAVAILABLE",
            "geometry": None,
        }

    return {
        "matched_segments": len(used_ids),
        "covered_hops": covered_hops,
        "total_hops": total_hops,
        "unmatched_hop_indices": unmatched_hop_indices,
        "geometry_available": True,
        "geometry_source": "OSM_CONNECTED_TRACK_GRAPH",
        "geometry": json.loads(geojson_str),
    }
