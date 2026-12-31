"""
Centralized, topology-aware route geometry engine and batch builder for
TrainTrack's TrainCatalogue.

Builds and persists railway route geometries from connected physical
`railway_tracks` using an in-memory spatial bbox grid + A* shortest-path graph.
Never fabricates straight-line connections across disconnected components.
"""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from datetime import datetime, timezone
import heapq
import json
import logging
import math
import threading
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.station import Station
from app.models.train_catalogue import (
    CatalogueRouteGeometry,
    TrainCatalogue,
    TrainCatalogueStop,
)

logger = logging.getLogger(__name__)

QUALITY_COMPLETE = "COMPLETE"
QUALITY_PARTIAL = "PARTIAL"
QUALITY_DISCONNECTED = "DISCONNECTED"
QUALITY_UNAVAILABLE = "UNAVAILABLE"

_GRAPH_LOCK = threading.Lock()
_GRAPH_INSTANCE: "TrackGraphIndex | None" = None


def _haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(dlon / 2.0) ** 2
    )
    return r * 2.0 * math.asin(math.sqrt(min(1.0, a)))


def _pt_to_bbox_dist(
    px: float, py: float, minx: float, miny: float, maxx: float, maxy: float
) -> float:
    dx = max(minx - px, 0.0, px - maxx)
    dy = max(miny - py, 0.0, py - maxy)
    return math.hypot(dx, dy)


def _snap_node(lon: float, lat: float) -> tuple[float, float]:
    return (round(lon, 4), round(lat, 4))


class TrackGraphIndex:
    """
    In-memory undirected track-segment graph and 0.1-degree spatial bbox index
    over eligible physical `railway_tracks`.
    """

    def __init__(self, db: Session) -> None:
        rows = db.execute(
            text(
                """
                SELECT id, track_type, name, length_km,
                       ST_X(ST_StartPoint(ST_GeometryN(geometry, 1))),
                       ST_Y(ST_StartPoint(ST_GeometryN(geometry, 1))),
                       ST_X(ST_EndPoint(ST_GeometryN(geometry, 1))),
                       ST_Y(ST_EndPoint(ST_GeometryN(geometry, 1))),
                       ST_XMin(geometry), ST_YMin(geometry),
                       ST_XMax(geometry), ST_YMax(geometry)
                FROM railway_tracks
                WHERE track_type IN ('mainline', 'rail', 'branch', 'narrow_gauge', 'crossover')
                """
            )
        ).all()

        self.adj: dict[tuple[float, float], list[tuple[tuple[float, float], float, int]]] = defaultdict(list)
        self.track_meta: dict[int, tuple[tuple[float, float], tuple[float, float], float, float, float, float, float]] = {}
        self.bbox_grid: dict[tuple[int, int], list[int]] = defaultdict(list)

        for tid, ttype, name, lkm, sx, sy, ex, ey, minx, miny, maxx, maxy in rows:
            if None in (sx, sy, ex, ey, minx, miny, maxx, maxy):
                continue
            tid_i = int(tid)
            u = _snap_node(float(sx), float(sy))
            v = _snap_node(float(ex), float(ey))
            w = max(0.01, float(lkm or _haversine_km(float(sx), float(sy), float(ex), float(ey))))
            if ttype in ("branch", "narrow_gauge", "crossover"):
                w *= 1.15
            if name and "line" in name.lower() and any(
                k in name.lower()
                for k in ("blue", "metro", "aqua", "magenta", "yellow", "pink", "violet")
            ):
                w *= 20.0
            self.adj[u].append((v, w, tid_i))
            self.adj[v].append((u, w, tid_i))
            self.track_meta[tid_i] = (
                u,
                v,
                float(minx),
                float(miny),
                float(maxx),
                float(maxy),
                w,
            )
            gx0, gx1 = int(math.floor(float(minx) / 0.1)), int(math.floor(float(maxx) / 0.1))
            gy0, gy1 = int(math.floor(float(miny) / 0.1)), int(math.floor(float(maxy) / 0.1))
            for gx in range(gx0, gx1 + 1):
                for gy in range(gy0, gy1 + 1):
                    self.bbox_grid[(gx, gy)].append(tid_i)

        self.repaired_gaps_count = 0
        self.rejected_unsafe_gaps_count = 0
        self._repair_dangling_endpoints(max_gap_m=75.0)

    def _repair_dangling_endpoints(self, *, max_gap_m: float = 75.0) -> None:
        """
        Conservatively bridge dangling degree-1 track endpoints across tiny OSM
        discontinuities (<= max_gap_m, e.g. rounding boundaries, level crossings,
        or junction throats) ONLY when connecting different connected components
        or facing degree-1 endpoints. Never connects parallel same-component tracks.
        """
        node_grid: dict[tuple[int, int], list[tuple[float, float]]] = defaultdict(list)
        for u in self.adj:
            node_grid[(int(math.floor(u[0] / 0.002)), int(math.floor(u[1] / 0.002)))].append(u)

        comp_of: dict[tuple[float, float], int] = {}
        cid = 0
        for start in self.adj:
            if start in comp_of:
                continue
            cid += 1
            q = deque([start])
            comp_of[start] = cid
            while q:
                curr = q.popleft()
                for nxt, _, _ in self.adj[curr]:
                    if nxt not in comp_of:
                        comp_of[nxt] = cid
                        q.append(nxt)

        dangling = [u for u, nbrs in self.adj.items() if len(nbrs) == 1]
        seen_pairs: set[tuple[tuple[float, float], tuple[float, float]]] = set()

        for u in dangling:
            gx, gy = int(math.floor(u[0] / 0.002)), int(math.floor(u[1] / 0.002))
            best_v: tuple[float, float] | None = None
            best_m = max_gap_m + 0.01
            nbr_set = {x[0] for x in self.adj[u]}
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for v in node_grid.get((gx + dx, gy + dy), ()):
                        if v == u or v in nbr_set:
                            continue
                        m = _haversine_km(u[0], u[1], v[0], v[1]) * 1000.0
                        if m <= max_gap_m:
                            if comp_of[u] != comp_of[v] or len(self.adj[v]) == 1:
                                if m < best_m:
                                    best_m = m
                                    best_v = v
                            else:
                                self.rejected_unsafe_gaps_count += 1
            if best_v is not None:
                pair = (min(u, best_v), max(u, best_v))
                if pair not in seen_pairs:
                    seen_pairs.add(pair)
                    w_km = max(0.005, best_m / 1000.0)
                    self.adj[u].append((best_v, w_km, -1))
                    self.adj[best_v].append((u, w_km, -1))
                    self.repaired_gaps_count += 1

    def near_tracks(self, lon: float, lat: float, tol: float = 0.01) -> list[int]:
        gx, gy = int(math.floor(lon / 0.1)), int(math.floor(lat / 0.1))
        seen: set[int] = set()
        out: list[int] = []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for tid in self.bbox_grid.get((gx + dx, gy + dy), ()):
                    if tid in seen:
                        continue
                    seen.add(tid)
                    m = self.track_meta[tid]
                    if _pt_to_bbox_dist(lon, lat, m[2], m[3], m[4], m[5]) <= tol:
                        out.append(tid)
        return out

    def route_hop(
        self, lon1: float, lat1: float, lon2: float, lat2: float
    ) -> tuple[list[int] | None, str | None]:
        ta = self.near_tracks(lon1, lat1)
        if not ta:
            return None, "NO_NEARBY_START_TRACK"
        tb = self.near_tracks(lon2, lat2)
        if not tb:
            return None, "NO_NEARBY_END_TRACK"

        tb_set = set(tb)
        direct = [t for t in ta if t in tb_set]
        if direct:
            return [min(direct, key=lambda t: self.track_meta[t][6])], None

        start_edge: dict[tuple[float, float], int] = {}
        for tid in ta:
            u, v = self.track_meta[tid][0], self.track_meta[tid][1]
            start_edge.setdefault(u, tid)
            start_edge.setdefault(v, tid)

        end_edge: dict[tuple[float, float], int] = {}
        for tid in tb:
            u, v = self.track_meta[tid][0], self.track_meta[tid][1]
            end_edge.setdefault(u, tid)
            end_edge.setdefault(v, tid)

        d_km = _haversine_km(lon1, lat1, lon2, lat2)
        max_cost = max(d_km * 1.9, d_km + 15.0)
        pq: list[tuple[float, float, tuple[float, float]]] = []
        g_score: dict[tuple[float, float], float] = {}
        parent: dict[tuple[float, float], tuple[tuple[float, float], int]] = {}
        origin_node: dict[tuple[float, float], tuple[float, float]] = {}

        for s in start_edge:
            g_score[s] = 0.0
            origin_node[s] = s
            heapq.heappush(pq, (_haversine_km(s[0], s[1], lon2, lat2), 0.0, s))

        found: tuple[float, float] | None = None
        while pq:
            _, g, u = heapq.heappop(pq)
            if g > g_score.get(u, 1e18):
                continue
            if u in end_edge:
                found = u
                break
            if g > max_cost:
                continue
            for v, w, tid in self.adj[u]:
                ng = g + w
                if ng <= max_cost and ng < g_score.get(v, 1e18):
                    g_score[v] = ng
                    parent[v] = (u, tid)
                    origin_node[v] = origin_node[u]
                    heapq.heappush(pq, (ng + _haversine_km(v[0], v[1], lon2, lat2), ng, v))

        if found is None:
            return None, "DISCONNECTED_OR_EXCEEDS_MAX_DETOUR"

        tids: list[int] = []
        sn = origin_node.get(found)
        if sn and _haversine_km(lon1, lat1, sn[0], sn[1]) > 0.25:
            tids.append(start_edge[sn])
        if _haversine_km(lon2, lat2, found[0], found[1]) > 0.25:
            tids.append(end_edge[found])
        cur = found
        while cur in parent:
            prev, tid = parent[cur]
            tids.append(tid)
            cur = prev
        return tids, None

    def route_stops(
        self, located_stops: list[tuple[int, float, float]]
    ) -> dict[str, Any]:
        if len(located_stops) < 2:
            return {
                "used_ids": [],
                "covered_hops": 0,
                "total_hops": 0,
                "unmatched_hop_indices": [],
                "hop_failures": ["INSUFFICIENT_LOCATED_STOPS"],
            }

        used_ids: list[int] = []
        used_set: set[int] = set()
        covered_hops = 0
        total_hops = len(located_stops) - 1
        unmatched_hop_indices: list[int] = []
        hop_failures: list[str] = []

        for i in range(total_hops):
            tids, reason = self.route_hop(
                located_stops[i][1],
                located_stops[i][2],
                located_stops[i + 1][1],
                located_stops[i + 1][2],
            )
            if tids is not None:
                covered_hops += 1
                for tid in tids:
                    if tid > 0 and tid not in used_set:
                        used_set.add(tid)
                        used_ids.append(tid)
            else:
                unmatched_hop_indices.append(i)
                if reason:
                    hop_failures.append(reason)

        return {
            "used_ids": used_ids,
            "covered_hops": covered_hops,
            "total_hops": total_hops,
            "unmatched_hop_indices": unmatched_hop_indices,
            "hop_failures": hop_failures,
        }


def get_track_graph_index(db: Session) -> TrackGraphIndex:
    global _GRAPH_INSTANCE
    if _GRAPH_INSTANCE is not None:
        return _GRAPH_INSTANCE
    with _GRAPH_LOCK:
        if _GRAPH_INSTANCE is None:
            _GRAPH_INSTANCE = TrackGraphIndex(db)
        return _GRAPH_INSTANCE


def ensure_catalogue_route_geometry_table(db: Session) -> None:
    CatalogueRouteGeometry.__table__.create(bind=db.get_bind(), checkfirst=True)


def _format_persisted_row(row: CatalogueRouteGeometry, geojson_str: str | None) -> dict[str, Any]:
    geojson = json.loads(geojson_str) if geojson_str else None
    avail = bool(geojson is not None and row.geometry_quality in (QUALITY_COMPLETE, QUALITY_PARTIAL))
    return {
        "train_number": row.train_number,
        "journey_date": None,
        "total_stops": row.total_stops,
        "located_stops": row.located_stops,
        "matched_segments": row.matched_segments,
        "covered_hops": row.covered_hops,
        "total_hops": row.total_hops,
        "unmatched_hop_indices": row.unmatched_hop_indices or [],
        "incomplete_coverage": row.geometry_quality != QUALITY_COMPLETE,
        "geometry_quality": row.geometry_quality,
        "geometry_available": avail,
        "geometry_source": row.geometry_source,
        "failure_reason": row.failure_reason,
        "geometry": geojson,
    }


def get_persisted_catalogue_route_geometry(
    db: Session, train_number: str
) -> dict[str, Any] | None:
    ensure_catalogue_route_geometry_table(db)
    row = db.execute(
        text(
            """
            SELECT id, ST_AsGeoJSON(geometry) AS geojson
            FROM catalogue_route_geometries
            WHERE train_number = :tn
            LIMIT 1
            """
        ),
        {"tn": train_number},
    ).one_or_none()
    if row is None:
        return None
    obj = db.execute(
        select(CatalogueRouteGeometry).where(CatalogueRouteGeometry.id == row[0])
    ).scalar_one_or_none()
    if obj is None:
        return None
    return _format_persisted_row(obj, row[1])


def compute_and_persist_catalogue_route_geometry(
    db: Session,
    train_number: str,
    *,
    graph: TrackGraphIndex | None = None,
    commit: bool = True,
) -> dict[str, Any] | None:
    """
    Compute topology-aware route geometry from TrainCatalogueStop for `train_number`,
    classify quality (COMPLETE / PARTIAL / DISCONNECTED / UNAVAILABLE),
    and persist to `catalogue_route_geometries`.
    """
    ensure_catalogue_route_geometry_table(db)
    cleaned = str(train_number or "").strip()
    cat = db.execute(
        select(TrainCatalogue).where(TrainCatalogue.train_number == cleaned)
    ).scalar_one_or_none()
    if cat is None:
        return None

    stop_rows = db.execute(
        text(
            """
            SELECT tcs.sequence, s.longitude, s.latitude
            FROM train_catalogue_stops tcs
            LEFT JOIN stations s ON upper(s.station_code) = upper(tcs.station_code)
            WHERE tcs.catalogue_id = :cid
            ORDER BY tcs.sequence ASC
            """
        ),
        {"cid": cat.id},
    ).all()

    total_stops = len(stop_rows)
    located = [
        (int(r[0]), float(r[1]), float(r[2]))
        for r in stop_rows
        if r[1] is not None and r[2] is not None
    ]
    located_stops = len(located)

    # Do not persist UNAVAILABLE rows for zero-stop catalogue stubs so they
    # cannot poison catalogue_route_geometries or block journey-based fallbacks.
    if total_stops == 0:
        existing_complete = db.execute(
            select(CatalogueRouteGeometry).where(
                CatalogueRouteGeometry.train_number == cleaned,
                CatalogueRouteGeometry.geometry_quality == QUALITY_COMPLETE,
            )
        ).scalar_one_or_none()
        if existing_complete is not None:
            return get_persisted_catalogue_route_geometry(db, cleaned)
        return {
            "train_number": cleaned,
            "journey_date": None,
            "total_stops": 0,
            "located_stops": 0,
            "matched_segments": 0,
            "covered_hops": 0,
            "total_hops": 0,
            "unmatched_hop_indices": [],
            "incomplete_coverage": True,
            "geometry_quality": QUALITY_UNAVAILABLE,
            "geometry_available": False,
            "geometry_source": "UNAVAILABLE",
            "failure_reason": "INSUFFICIENT_LOCATED_STOPS",
            "geometry": None,
        }

    if located_stops < 2:
        quality = QUALITY_UNAVAILABLE
        source = "UNAVAILABLE"
        failure_reason = "INSUFFICIENT_LOCATED_STOPS"
        used_ids: list[int] = []
        covered_hops = 0
        total_hops = max(0, total_stops - 1)
        unmatched_hops: list[int] = list(range(total_hops))
        wkt_or_geom_expr = None
        geojson_str = None
    else:
        g = graph or get_track_graph_index(db)
        matched = g.route_stops(located)
        used_ids = matched["used_ids"]
        covered_hops = matched["covered_hops"]
        total_hops = matched["total_hops"]
        unmatched_hops = matched["unmatched_hop_indices"]

        if not used_ids or covered_hops == 0:
            has_any_track = any(g.near_tracks(lon, lat) for _, lon, lat in located)
            quality = QUALITY_DISCONNECTED if has_any_track else QUALITY_UNAVAILABLE
            source = "UNAVAILABLE"
            failure_reason = (
                Counter(matched["hop_failures"]).most_common(1)[0][0]
                if matched["hop_failures"]
                else "NO_CONNECTED_PATH"
            )
            geojson_str = None
        else:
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
                quality = QUALITY_UNAVAILABLE
                source = "UNAVAILABLE"
                failure_reason = "EMPTY_SIMPLIFIED_GEOMETRY"
            elif located_stops == total_stops and covered_hops == total_hops:
                quality = QUALITY_COMPLETE
                source = "OSM_CONNECTED_TRACK_GRAPH"
                failure_reason = None
            else:
                quality = QUALITY_PARTIAL
                source = "OSM_CONNECTED_TRACK_GRAPH"
                failure_reason = (
                    Counter(matched["hop_failures"]).most_common(1)[0][0]
                    if matched["hop_failures"]
                    else "PARTIAL_HOP_COVERAGE"
                )

    existing = db.execute(
        select(CatalogueRouteGeometry).where(
            CatalogueRouteGeometry.train_number == cleaned
        )
    ).scalar_one_or_none()

    # Never overwrite an existing COMPLETE geometry with a lower-quality result
    if (
        existing is not None
        and existing.geometry_quality == QUALITY_COMPLETE
        and quality != QUALITY_COMPLETE
    ):
        return get_persisted_catalogue_route_geometry(db, cleaned)

    if existing is None:
        existing = CatalogueRouteGeometry(train_number=cleaned)
        db.add(existing)

    existing.geometry_quality = quality
    existing.geometry_source = source
    existing.total_stops = total_stops
    existing.located_stops = located_stops
    existing.matched_segments = len(used_ids)
    existing.covered_hops = covered_hops
    existing.total_hops = total_hops
    existing.unmatched_hop_indices = unmatched_hops
    existing.failure_reason = failure_reason
    existing.updated_at = datetime.now(timezone.utc)
    db.flush()

    if geojson_str and used_ids:
        db.execute(
            text(
                """
                UPDATE catalogue_route_geometries
                SET geometry = (
                    SELECT ST_SimplifyPreserveTopology(ST_Collect(geometry), 0.0005)
                    FROM railway_tracks
                    WHERE id = ANY(:ids)
                )
                WHERE train_number = :tn
                """
            ),
            {"ids": used_ids, "tn": cleaned},
        )
    else:
        db.execute(
            text(
                "UPDATE catalogue_route_geometries SET geometry = NULL WHERE train_number = :tn"
            ),
            {"tn": cleaned},
        )

    if commit:
        db.commit()

    return _format_persisted_row(existing, geojson_str)


def batch_generate_catalogue_route_geometries(
    db: Session,
    *,
    batch_size: int = 100,
    force: bool = False,
) -> dict[str, Any]:
    """
    Idempotent, resumable batch generator for all active TrainCatalogue trains
    with >= 2 timetable stops. Commits in controlled batches.
    """
    ensure_catalogue_route_geometry_table(db)

    eligible_trains = [
        r[0]
        for r in db.execute(
            text(
                """
                SELECT tc.train_number
                FROM train_catalogue tc
                JOIN train_catalogue_stops tcs ON tcs.catalogue_id = tc.id
                WHERE tc.is_active = true
                GROUP BY tc.id, tc.train_number
                HAVING count(tcs.id) >= 2
                ORDER BY tc.train_number ASC
                """
            )
        ).all()
    ]

    existing_complete: set[str] = set()
    if not force:
        existing_complete = {
            r[0]
            for r in db.execute(
                select(CatalogueRouteGeometry.train_number).where(
                    CatalogueRouteGeometry.geometry_quality == QUALITY_COMPLETE
                )
            ).all()
        }

    to_process = [tn for tn in eligible_trains if tn not in existing_complete]
    graph = get_track_graph_index(db)

    processed = 0
    for idx, tn in enumerate(to_process, start=1):
        compute_and_persist_catalogue_route_geometry(
            db, tn, graph=graph, commit=False
        )
        processed += 1
        if idx % batch_size == 0:
            db.commit()
    db.commit()

    return audit_catalogue_route_geometry_coverage(db, processed_in_run=processed)


def invalidate_track_graph_cache() -> None:
    global _GRAPH_INSTANCE
    with _GRAPH_LOCK:
        _GRAPH_INSTANCE = None


def recover_missing_catalogue_station_coordinates(db: Session) -> dict[str, Any]:
    """
    Recover verified geographical coordinates for unlocated `train_catalogue_stops`
    station codes from existing non-subway OSM `railway_infrastructure_features`.
    Rejects conflicting coordinate candidates (> 2.0 km spread) and preserves
    existing verified station metadata.
    """
    missing_rows = db.execute(
        text(
            """
            SELECT upper(trim(tcs.station_code)) AS code, max(tcs.station_name) AS sample_name
            FROM train_catalogue_stops tcs
            LEFT JOIN stations s ON upper(s.station_code) = upper(trim(tcs.station_code))
            WHERE tcs.station_code IS NOT NULL
              AND trim(tcs.station_code) <> ''
              AND (s.id IS NULL OR s.latitude IS NULL OR s.longitude IS NULL)
            GROUP BY upper(trim(tcs.station_code))
            """
        )
    ).all()
    missing_map = {str(r[0]): str(r[1] or r[0]) for r in missing_rows}
    if not missing_map:
        return {
            "missing_codes_total": 0,
            "recovered_stations": 0,
            "updated_existing": 0,
            "inserted_new": 0,
            "rejected_conflicting": [],
            "remaining_unresolved": 0,
        }

    osm_rows = db.execute(
        text(
            """
            SELECT upper(trim(COALESCE(station_code, metadata_json->>'ref', ''))) AS code,
                   feature_type, name, centroid_lon, centroid_lat
            FROM railway_infrastructure_features
            WHERE centroid_lat IS NOT NULL AND centroid_lon IS NOT NULL
              AND COALESCE(metadata_json->>'subway', '') <> 'yes'
              AND COALESCE(metadata_json->>'station', '') NOT IN ('subway', 'light_rail', 'monorail')
              AND (station_code IS NOT NULL OR metadata_json ? 'ref')
            """
        )
    ).all()

    by_code: dict[str, list[tuple[str, str | None, float, float]]] = defaultdict(list)
    for code, ftype, name, lon, lat in osm_rows:
        c = str(code or "").strip().upper()
        if c in missing_map and 6.0 <= float(lat) <= 38.0 and 68.0 <= float(lon) <= 98.0:
            by_code[c].append((str(ftype or ""), name, float(lon), float(lat)))

    updated_existing = 0
    inserted_new = 0
    rejected_conflicting: list[dict[str, Any]] = []

    for code, items in by_code.items():
        if len(code) > 10:
            continue
        st_items = [x for x in items if x[0] in ("station", "halt")] or items
        lon0, lat0 = st_items[0][2], st_items[0][3]
        max_d = max(_haversine_km(lon0, lat0, x[2], x[3]) for x in st_items)
        if max_d > 2.0:
            rejected_conflicting.append(
                {
                    "station_code": code,
                    "station_name": missing_map[code],
                    "spread_km": round(max_d, 2),
                    "candidate_count": len(st_items),
                }
            )
            continue

        existing_st = db.execute(
            select(Station).where(func.upper(Station.station_code) == code)
        ).scalar_one_or_none()
        if existing_st is not None:
            if existing_st.latitude is None or existing_st.longitude is None:
                existing_st.latitude = lat0
                existing_st.longitude = lon0
                db.flush()
                db.execute(
                    text(
                        "UPDATE stations SET location = ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography WHERE id = :sid"
                    ),
                    {"lon": lon0, "lat": lat0, "sid": existing_st.id},
                )
                updated_existing += 1
        else:
            st_name = (st_items[0][1] or missing_map[code] or code)[:150]
            new_st = Station(
                station_code=code,
                station_name=st_name,
                latitude=lat0,
                longitude=lon0,
            )
            db.add(new_st)
            db.flush()
            db.execute(
                text(
                    "UPDATE stations SET location = ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography WHERE id = :sid"
                ),
                {"lon": lon0, "lat": lat0, "sid": new_st.id},
            )
            inserted_new += 1

    db.commit()

    from app.services.station_enrichment_service import invalidate_enrichment_cache

    invalidate_enrichment_cache()

    recovered = updated_existing + inserted_new
    return {
        "missing_codes_total": len(missing_map),
        "recovered_stations": recovered,
        "updated_existing": updated_existing,
        "inserted_new": inserted_new,
        "rejected_conflicting": rejected_conflicting,
        "remaining_unresolved": len(missing_map) - recovered,
    }


def audit_catalogue_route_geometry_coverage(
    db: Session, *, processed_in_run: int | None = None
) -> dict[str, Any]:
    ensure_catalogue_route_geometry_table(db)
    total_catalogue = int(
        db.execute(text("SELECT count(*) FROM train_catalogue WHERE is_active = true")).scalar() or 0
    )
    eligible_trains = int(
        db.execute(
            text(
                """
                SELECT count(*) FROM (
                    SELECT tc.id
                    FROM train_catalogue tc
                    JOIN train_catalogue_stops tcs ON tcs.catalogue_id = tc.id
                    WHERE tc.is_active = true
                    GROUP BY tc.id
                    HAVING count(tcs.id) >= 2
                ) t
                """
            )
        ).scalar()
        or 0
    )

    quality_rows = db.execute(
        text(
            "SELECT geometry_quality, count(*) FROM catalogue_route_geometries GROUP BY 1"
        )
    ).all()
    q_counts = {str(q): int(c) for q, c in quality_rows}

    failure_rows = db.execute(
        text(
            """
            SELECT failure_reason, count(*)
            FROM catalogue_route_geometries
            WHERE failure_reason IS NOT NULL
            GROUP BY 1
            ORDER BY 2 DESC
            """
        )
    ).all()

    complete = q_counts.get(QUALITY_COMPLETE, 0)
    partial = q_counts.get(QUALITY_PARTIAL, 0)
    disconnected = q_counts.get(QUALITY_DISCONNECTED, 0)
    unavailable = q_counts.get(QUALITY_UNAVAILABLE, 0)
    with_geom = complete + partial

    return {
        "total_catalogue": total_catalogue,
        "eligible_trains": eligible_trains,
        "complete": complete,
        "partial": partial,
        "disconnected": disconnected,
        "unavailable": unavailable,
        "with_geometry": with_geom,
        "geometry_coverage_pct": round((with_geom / eligible_trains) * 100.0, 2)
        if eligible_trains
        else 0.0,
        "complete_coverage_pct": round((complete / eligible_trains) * 100.0, 2)
        if eligible_trains
        else 0.0,
        "failure_reasons": {str(r): int(c) for r, c in failure_rows},
        "processed_in_run": processed_in_run,
    }
