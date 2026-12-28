"""
PostGIS-backed Railway Network Topology Intelligence service.

Builds and queries a topology-aware graph (nodes, edges, connected components,
and station-to-track connectivity) from RailwayTrack, RailwayInfrastructureFeature,
and Station records without modifying source geometries.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import time
from typing import Any

from sqlalchemy import func, select, text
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
from app.utils.ntes_normalizer import normalize_station_code

DEFAULT_ENDPOINT_TOLERANCE_METERS = 12.0
DEFAULT_STATION_SNAP_METERS = 120.0
STATION_SEARCH_RADIUS_METERS = 350.0

TRANSIT_TRACK_TYPES = {"subway", "tram", "monorail", "light_rail"}
YARD_TRACK_TYPES = {"yard", "siding", "spur", "industrial", "crossover"}
PRIMARY_RAIL_TYPES = {"mainline", "rail", "branch", "narrow_gauge"}


class _UnionFind:
    """Fast path-compressed disjoint-set structure for component discovery."""

    def __init__(self, n: int) -> None:
        self.parent = list(range(n))
        self.rank = [0] * n

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if self.rank[ra] < self.rank[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        if self.rank[ra] == self.rank[rb]:
            self.rank[ra] += 1


def _junction_class_for_degree(degree: int) -> str:
    if degree <= 0:
        return "UNRESOLVED"
    if degree == 1:
        return "DEGREE_1"
    if degree == 2:
        return "DEGREE_2"
    if degree == 3:
        return "DEGREE_3"
    return "DEGREE_4_PLUS"


def _classify_component(
    edge_count: int,
    station_count: int,
    dominant_type: str | None,
) -> str:
    if dominant_type in TRANSIT_TRACK_TYPES:
        return "TRANSIT_SYSTEM"
    if dominant_type in YARD_TRACK_TYPES and station_count == 0 and edge_count < 50:
        return "YARD_OR_INDUSTRIAL"
    if edge_count >= 1000 and station_count > 0:
        return "MAIN_CORRIDOR"
    if edge_count >= 50 and station_count > 0:
        return "REGIONAL_SUBNETWORK"
    if edge_count >= 2:
        return "ISOLATED_BRANCH"
    return "ISOLATED_SEGMENT"


def run_topology_analysis(
    db: Session,
    *,
    mode: str = "build",
    endpoint_tolerance_meters: float = DEFAULT_ENDPOINT_TOLERANCE_METERS,
    station_snap_meters: float = DEFAULT_STATION_SNAP_METERS,
) -> dict[str, Any]:
    """
    Analyze or build the railway network topology.

    Modes:
    - "dry-run": Computes full topology & quality stats in memory/read-only SQL without writing.
    - "analyze": Same as dry-run, returning full breakdown.
    - "build": Idempotently rebuilds topology tables inside one atomic transaction.
    - "verify": Compares stored topology counts against source railway_tracks & stations.
    """
    norm_mode = (mode or "build").strip().lower()
    if norm_mode == "verify":
        return verify_stored_topology(db)

    dry_run = norm_mode in ("dry-run", "analyze")
    started_at = datetime.now(timezone.utc)
    t0 = time.perf_counter()

    # 1. Extract quantized endpoints directly in PostGIS (no geometry transfer to Python)
    edge_rows = db.execute(
        text(
            """
            SELECT
                id AS track_id,
                track_type,
                COALESCE(length_km, 0.0) AS length_km,
                source_name,
                ROUND(ST_X(ST_StartPoint(geometry))::numeric, 5)::float AS slon,
                ROUND(ST_Y(ST_StartPoint(geometry))::numeric, 5)::float AS slat,
                ROUND(ST_X(ST_EndPoint(geometry))::numeric, 5)::float AS elon,
                ROUND(ST_Y(ST_EndPoint(geometry))::numeric, 5)::float AS elas
            FROM railway_tracks
            WHERE geometry IS NOT NULL
              AND ST_IsValid(geometry)
              AND GeometryType(geometry) = 'LINESTRING'
            ORDER BY id
            """
        )
    ).mappings().all()

    if not edge_rows:
        duration = round(time.perf_counter() - t0, 3)
        return {
            "mode": norm_mode,
            "dry_run": dry_run,
            "duration_seconds": duration,
            "nodes_count": 0,
            "edges_count": 0,
            "components_count": 0,
        }

    # 2. Build deterministic node keys & Union-Find components
    node_key_to_idx: dict[str, int] = {}
    node_coords: list[tuple[str, float, float]] = []
    node_degree: Counter[int] = Counter()
    node_track_types: dict[int, set[str]] = defaultdict(set)

    def _get_node_idx(lon: float, lat: float) -> int:
        key = f"{lon:.5f}:{lat:.5f}"
        idx = node_key_to_idx.get(key)
        if idx is None:
            idx = len(node_coords)
            node_key_to_idx[key] = idx
            node_coords.append((key, lon, lat))
        return idx

    parsed_edges: list[tuple[int, int, int, str, float, str]] = []
    sig_counts: Counter[tuple[int, int, str, float]] = Counter()

    for r in edge_rows:
        s_idx = _get_node_idx(r["slon"], r["slat"])
        t_idx = _get_node_idx(r["elon"], r["elas"])
        tt = r["track_type"]
        lkm = float(r["length_km"] or 0.0)
        parsed_edges.append((r["track_id"], s_idx, t_idx, tt, lkm, r["source_name"]))
        node_degree[s_idx] += 1
        node_degree[t_idx] += 1
        node_track_types[s_idx].add(tt)
        node_track_types[t_idx].add(tt)
        a, b = (s_idx, t_idx) if s_idx <= t_idx else (t_idx, s_idx)
        sig_counts[(a, b, tt, round(lkm, 3))] += 1

    uf = _UnionFind(len(node_coords))
    for _, s_idx, t_idx, _, _, _ in parsed_edges:
        uf.union(s_idx, t_idx)

    # 3. Group into connected components
    comp_edges: dict[int, list[tuple[int, int, int, str, float, str]]] = defaultdict(list)
    comp_nodes: dict[int, set[int]] = defaultdict(set)
    for edge in parsed_edges:
        root = uf.find(edge[1])
        comp_edges[root].append(edge)
        comp_nodes[root].add(edge[1])
        comp_nodes[root].add(edge[2])

    # Sort components largest-first for deterministic component_code
    sorted_roots = sorted(
        comp_edges.keys(),
        key=lambda r: len(comp_edges[r]),
        reverse=True,
    )
    root_to_comp_code: dict[int, str] = {
        root: f"COMP-{idx + 1:06d}" for idx, root in enumerate(sorted_roots)
    }

    # 4. Station-to-track proximity & linked infra features via PostGIS GiST index
    linked_infra_station_ids = set(
        db.execute(
            select(RailwayInfrastructureFeature.station_id).where(
                RailwayInfrastructureFeature.station_id.is_not(None)
            )
        ).scalars().all()
    )

    search_deg = STATION_SEARCH_RADIUS_METERS / 111000.0
    snap_deg = station_snap_meters / 111000.0

    station_rows = db.execute(
        text(
            """
            SELECT
                s.id AS station_id,
                (s.location IS NOT NULL) AS has_location,
                cand.track_id AS nearest_track_id,
                cand.dist_m AS distance_m,
                COALESCE(agg.cand_count, 0) AS cand_count,
                COALESCE(agg.primary_count, 0) AS primary_count,
                agg.cand_ids AS cand_ids,
                COALESCE(junc.junc_count, 0) AS junc_count
            FROM stations s
            LEFT JOIN LATERAL (
                SELECT
                    t.id AS track_id,
                    ST_Distance(t.geometry::geography, s.location) AS dist_m
                FROM railway_tracks t
                WHERE s.location IS NOT NULL
                  AND ST_DWithin(t.geometry, s.location::geometry, :search_deg)
                ORDER BY
                    CASE WHEN t.track_type IN ('mainline', 'rail', 'branch') THEN 0 ELSE 1 END,
                    t.geometry <-> s.location::geometry
                LIMIT 1
            ) cand ON true
            LEFT JOIN LATERAL (
                SELECT
                    count(*) AS cand_count,
                    count(*) FILTER (WHERE t.track_type IN ('mainline', 'rail', 'branch')) AS primary_count,
                    (array_agg(t.id ORDER BY t.geometry <-> s.location::geometry))[1:10] AS cand_ids
                FROM railway_tracks t
                WHERE s.location IS NOT NULL
                  AND ST_DWithin(t.geometry, s.location::geometry, :search_deg)
            ) agg ON true
            LEFT JOIN LATERAL (
                SELECT count(*) AS junc_count
                FROM railway_infrastructure_features f
                WHERE s.location IS NOT NULL
                  AND f.feature_type = 'junction'
                  AND ST_DWithin(f.geometry, s.location::geometry, :snap_deg)
            ) junc ON true
            ORDER BY s.id
            """
        ),
        {
            "search_deg": search_deg,
            "snap_deg": snap_deg,
        },
    ).mappings().all()

    track_to_station_ids: dict[int, list[int]] = defaultdict(list)
    station_conn_records: list[dict[str, Any]] = []
    station_status_counts: Counter[str] = Counter()

    for sr in station_rows:
        sid = sr["station_id"]
        if not sr["has_location"]:
            st_status = "MISSING_COORDINATES"
        elif sr["cand_count"] == 0 or sr["nearest_track_id"] is None:
            st_status = "NO_TRACK_CONNECTION_FOUND"
        else:
            dist_m = float(sr["distance_m"])
            if sid in linked_infra_station_ids and dist_m <= station_snap_meters:
                st_status = "VERIFIED_CONNECTED"
            elif sr["primary_count"] > 1 and dist_m <= 150.0:
                st_status = "MULTIPLE_POSSIBLE_CONNECTIONS"
            elif dist_m <= 60.0 or (sr["cand_count"] == 1 and dist_m <= station_snap_meters):
                st_status = "VERIFIED_CONNECTED"
            elif dist_m <= STATION_SEARCH_RADIUS_METERS:
                st_status = "PROBABLE_CONNECTED"
            else:
                st_status = "AMBIGUOUS"

        station_status_counts[st_status] += 1
        if sr["nearest_track_id"] is not None and st_status in (
            "VERIFIED_CONNECTED",
            "PROBABLE_CONNECTED",
            "MULTIPLE_POSSIBLE_CONNECTIONS",
        ):
            track_to_station_ids[sr["nearest_track_id"]].append(sid)

        station_conn_records.append(
            {
                "station_id": sid,
                "nearest_track_id": sr["nearest_track_id"],
                "distance_to_track_meters": round(float(sr["distance_m"]), 2)
                if sr["distance_m"] is not None
                else None,
                "candidate_track_count": int(sr["cand_count"]),
                "nearby_junction_count": int(sr["junc_count"]),
                "connectivity_status": st_status,
                "candidate_track_ids": [int(x) for x in (sr["cand_ids"] or [])],
            }
        )

    # Map tracks to components to compute component station counts
    track_to_comp_root: dict[int, int] = {}
    for root, elist in comp_edges.items():
        for tid, _, _, _, _, _ in elist:
            track_to_comp_root[tid] = root

    comp_station_counts: Counter[int] = Counter()
    for sr in station_conn_records:
        tid = sr["nearest_track_id"]
        if tid is not None and tid in track_to_comp_root:
            comp_station_counts[track_to_comp_root[tid]] += 1

    # Edge confidence classification
    edge_conf_counts: Counter[str] = Counter()
    duplicate_edges_count = 0
    edge_conf_by_tid: dict[int, tuple[str, bool]] = {}

    for tid, s_idx, t_idx, tt, lkm, _ in parsed_edges:
        a, b = (s_idx, t_idx) if s_idx <= t_idx else (t_idx, s_idx)
        is_dup = sig_counts[(a, b, tt, round(lkm, 3))] > 1
        d_s = node_degree[s_idx]
        d_t = node_degree[t_idx]

        if is_dup:
            conf = "AMBIGUOUS"
            duplicate_edges_count += 1
        elif d_s >= 2 and d_t >= 2:
            conf = "VERIFIED"
        elif d_s == 1 and d_t == 1:
            conf = "DISCONNECTED"
        elif d_s >= 2 or d_t >= 2:
            conf = "PROBABLE"
        else:
            conf = "UNRESOLVED"

        edge_conf_counts[conf] += 1
        edge_conf_by_tid[tid] = (conf, is_dup)

    # Node type, junction classification, and status
    node_junction_counts: Counter[str] = Counter()
    node_status_counts: Counter[str] = Counter()
    comp_summaries: list[dict[str, Any]] = []
    comp_class_counts: Counter[str] = Counter()

    for root in sorted_roots:
        elist = comp_edges[root]
        nset = comp_nodes[root]
        st_cnt = comp_station_counts.get(root, 0)
        dom_type = Counter(e[3] for e in elist).most_common(1)[0][0]
        c_class = _classify_component(len(elist), st_cnt, dom_type)
        comp_class_counts[c_class] += 1
        comp_summaries.append(
            {
                "root": root,
                "component_code": root_to_comp_code[root],
                "edge_count": len(elist),
                "node_count": len(nset),
                "total_length_km": round(sum(e[4] for e in elist), 2),
                "station_count": st_cnt,
                "classification": c_class,
                "has_verified_stations": st_cnt > 0,
                "dominant_track_type": dom_type,
            }
        )

    for idx in range(len(node_coords)):
        deg = node_degree[idx]
        j_cls = _junction_class_for_degree(deg)
        node_junction_counts[j_cls] += 1
        if deg >= 2:
            n_status = "VERIFIED"
        elif deg == 1:
            n_status = "DISCONNECTED"
        else:
            n_status = "UNRESOLVED"
        node_status_counts[n_status] += 1

    # Persist if mode == "build"
    if not dry_run:
        db.execute(
            text(
                """
                TRUNCATE TABLE
                    station_track_connectivity,
                    railway_network_edges,
                    railway_network_nodes,
                    railway_network_components
                RESTART IDENTITY CASCADE
                """
            )
        )

        # Insert components in batches
        comp_objs = [
            RailwayNetworkComponent(
                component_code=c["component_code"],
                edge_count=c["edge_count"],
                node_count=c["node_count"],
                total_length_km=c["total_length_km"],
                station_count=c["station_count"],
                classification=c["classification"],
                has_verified_stations=c["has_verified_stations"],
                dominant_track_type=c["dominant_track_type"],
                analyzed_at=started_at,
            )
            for c in comp_summaries
        ]
        db.add_all(comp_objs)
        db.flush()
        root_to_comp_id = {
            comp_summaries[i]["root"]: comp_objs[i].id
            for i in range(len(comp_objs))
        }

        # Map nodes -> station_id if any connected track has a verified station near it
        node_to_station_id: dict[int, int] = {}
        for tid, s_idx, _, _, _, _ in parsed_edges:
            if tid in track_to_station_ids and s_idx not in node_to_station_id:
                node_to_station_id[s_idx] = track_to_station_ids[tid][0]

        # Bulk-insert nodes via Core INSERT with WKT/ST_Point
        node_dicts = []
        for idx, (key, lon, lat) in enumerate(node_coords):
            deg = node_degree[idx]
            j_cls = _junction_class_for_degree(deg)
            st_id = node_to_station_id.get(idx)
            if st_id is not None:
                n_type = "STATION"
            elif deg >= 3 and bool(node_track_types[idx] & PRIMARY_RAIL_TYPES):
                n_type = "JUNCTION"
            elif deg >= 3:
                n_type = "TRACK_INTERSECTION"
            elif deg == 1:
                n_type = "TRACK_ENDPOINT"
            elif deg == 2:
                n_type = "VERIFIED_INFRA_CONNECTION"
            else:
                n_type = "UNRESOLVED_CONNECTION"

            n_status = "VERIFIED" if deg >= 2 else ("DISCONNECTED" if deg == 1 else "UNRESOLVED")
            node_dicts.append(
                {
                    "node_key": key,
                    "node_type": n_type,
                    "junction_classification": j_cls,
                    "degree": deg,
                    "station_id": st_id,
                    "component_id": root_to_comp_id[uf.find(idx)],
                    "latitude": lat,
                    "longitude": lon,
                    "geometry": f"SRID=4326;POINT({lon} {lat})",
                    "connection_status": n_status,
                    "analyzed_at": started_at,
                }
            )

        for chunk_start in range(0, len(node_dicts), 5000):
            db.execute(
                RailwayNetworkNode.__table__.insert(),
                node_dicts[chunk_start : chunk_start + 5000],
            )
        db.flush()

        # Fetch node_key -> id mapping
        key_id_rows = db.execute(
            select(RailwayNetworkNode.node_key, RailwayNetworkNode.id)
        ).all()
        key_to_node_id = {k: nid for k, nid in key_id_rows}

        # Build edge tuples without loading geometries into Python!
        # Insert edge metadata into a temp table or direct parameterized values + JOIN railway_tracks for geometry
        edge_meta_rows = []
        for tid, s_idx, t_idx, tt, lkm, src_ds in parsed_edges:
            conf, is_dup = edge_conf_by_tid[tid]
            edge_meta_rows.append(
                {
                    "track_id": tid,
                    "source_node_id": key_to_node_id[node_coords[s_idx][0]],
                    "target_node_id": key_to_node_id[node_coords[t_idx][0]],
                    "component_id": root_to_comp_id[uf.find(s_idx)],
                    "track_type": tt,
                    "length_km": lkm,
                    "connection_confidence": conf,
                    "verification_status": conf,
                    "is_duplicate_geometry": is_dup,
                    "source_dataset": src_ds,
                }
            )

        db.execute(
            text(
                """
                CREATE TEMP TABLE _tmp_edge_meta (
                    track_id BIGINT PRIMARY KEY,
                    source_node_id BIGINT,
                    target_node_id BIGINT,
                    component_id BIGINT,
                    track_type VARCHAR(40),
                    length_km DOUBLE PRECISION,
                    connection_confidence VARCHAR(20),
                    verification_status VARCHAR(20),
                    is_duplicate_geometry BOOLEAN,
                    source_dataset VARCHAR(50)
                ) ON COMMIT DROP
                """
            )
        )
        insert_tmp = text(
            """
            INSERT INTO _tmp_edge_meta (
                track_id, source_node_id, target_node_id, component_id,
                track_type, length_km, connection_confidence, verification_status,
                is_duplicate_geometry, source_dataset
            ) VALUES (
                :track_id, :source_node_id, :target_node_id, :component_id,
                :track_type, :length_km, :connection_confidence, :verification_status,
                :is_duplicate_geometry, :source_dataset
            )
            """
        )
        for chunk_start in range(0, len(edge_meta_rows), 5000):
            db.execute(insert_tmp, edge_meta_rows[chunk_start : chunk_start + 5000])

        db.execute(
            text(
                """
                INSERT INTO railway_network_edges (
                    track_id, source_node_id, target_node_id, component_id,
                    track_type, length_km, geometry, connection_confidence,
                    verification_status, is_duplicate_geometry, source_dataset, analyzed_at
                )
                SELECT
                    m.track_id, m.source_node_id, m.target_node_id, m.component_id,
                    m.track_type, m.length_km, t.geometry, m.connection_confidence,
                    m.verification_status, m.is_duplicate_geometry, m.source_dataset, :analyzed_at
                FROM _tmp_edge_meta m
                JOIN railway_tracks t ON t.id = m.track_id
                """
            ),
            {"analyzed_at": started_at},
        )

        # Insert StationTrackConnectivity
        track_to_node_id = {
            e["track_id"]: e["source_node_id"] for e in edge_meta_rows
        }
        stc_dicts = [
            {
                "station_id": sr["station_id"],
                "nearest_track_id": sr["nearest_track_id"],
                "nearest_node_id": (
                    track_to_node_id.get(sr["nearest_track_id"])
                    if sr["nearest_track_id"] is not None
                    else None
                ),
                "distance_to_track_meters": sr["distance_to_track_meters"],
                "candidate_track_count": sr["candidate_track_count"],
                "nearby_junction_count": sr["nearby_junction_count"],
                "connectivity_status": sr["connectivity_status"],
                "candidate_track_ids": sr["candidate_track_ids"],
                "analyzed_at": started_at,
            }
            for sr in station_conn_records
        ]
        for chunk_start in range(0, len(stc_dicts), 2000):
            db.execute(
                StationTrackConnectivity.__table__.insert(),
                stc_dicts[chunk_start : chunk_start + 2000],
            )

    duration = round(time.perf_counter() - t0, 3)
    summary = {
        "mode": norm_mode,
        "dry_run": dry_run,
        "duration_seconds": duration,
        "endpoint_tolerance_meters": endpoint_tolerance_meters,
        "station_snap_tolerance_meters": station_snap_meters,
        "nodes_count": len(node_coords),
        "edges_count": len(parsed_edges),
        "components_count": len(comp_summaries),
        "largest_component_edges": comp_summaries[0]["edge_count"] if comp_summaries else 0,
        "largest_component_length_km": comp_summaries[0]["total_length_km"] if comp_summaries else 0.0,
        "edge_confidence_breakdown": dict(edge_conf_counts),
        "duplicate_geometry_edges": duplicate_edges_count,
        "junction_degree_breakdown": dict(node_junction_counts),
        "node_status_breakdown": dict(node_status_counts),
        "component_classification_breakdown": dict(comp_class_counts),
        "station_connectivity_breakdown": dict(station_status_counts),
    }

    if not dry_run:
        run_rec = RailwayNetworkAnalysisRun(
            status="COMPLETED",
            dry_run=False,
            endpoint_tolerance_meters=endpoint_tolerance_meters,
            station_snap_tolerance_meters=station_snap_meters,
            nodes_count=len(node_coords),
            edges_count=len(parsed_edges),
            components_count=len(comp_summaries),
            verified_edges=edge_conf_counts.get("VERIFIED", 0),
            probable_edges=edge_conf_counts.get("PROBABLE", 0),
            ambiguous_edges=edge_conf_counts.get("AMBIGUOUS", 0),
            disconnected_edges=edge_conf_counts.get("DISCONNECTED", 0),
            unresolved_edges=edge_conf_counts.get("UNRESOLVED", 0),
            duration_seconds=duration,
            summary_json=summary,
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
        )
        db.add(run_rec)
        db.commit()

    return summary


def verify_stored_topology(db: Session) -> dict[str, Any]:
    """Compare stored topology tables against source infrastructure counts."""
    tracks_total = db.execute(select(func.count(RailwayTrack.id))).scalar_one()
    stations_total = db.execute(select(func.count(Station.id))).scalar_one()
    nodes_total = db.execute(select(func.count(RailwayNetworkNode.id))).scalar_one()
    edges_total = db.execute(select(func.count(RailwayNetworkEdge.id))).scalar_one()
    comps_total = db.execute(select(func.count(RailwayNetworkComponent.id))).scalar_one()
    stc_total = db.execute(select(func.count(StationTrackConnectivity.id))).scalar_one()

    return {
        "mode": "verify",
        "source_tracks_total": tracks_total,
        "stored_edges_total": edges_total,
        "edges_match_tracks": tracks_total == edges_total,
        "source_stations_total": stations_total,
        "stored_station_connectivity_total": stc_total,
        "stations_match_connectivity": stations_total == stc_total,
        "stored_nodes_total": nodes_total,
        "stored_components_total": comps_total,
    }


def get_topology_summary(db: Session) -> dict[str, Any]:
    """Return read-only topology summary from stored tables."""
    latest_run = db.execute(
        select(RailwayNetworkAnalysisRun)
        .where(RailwayNetworkAnalysisRun.status == "COMPLETED")
        .order_by(RailwayNetworkAnalysisRun.id.desc())
        .limit(1)
    ).scalar_one_or_none()

    nodes_count = db.execute(select(func.count(RailwayNetworkNode.id))).scalar_one()
    edges_count = db.execute(select(func.count(RailwayNetworkEdge.id))).scalar_one()
    comps_count = db.execute(select(func.count(RailwayNetworkComponent.id))).scalar_one()

    edge_rows = db.execute(
        select(
            RailwayNetworkEdge.connection_confidence,
            func.count(RailwayNetworkEdge.id),
        ).group_by(RailwayNetworkEdge.connection_confidence)
    ).all()
    edge_breakdown = {k: int(v) for k, v in edge_rows}

    return {
        "node_count": int(nodes_count),
        "edge_count": int(edges_count),
        "connected_component_count": int(comps_count),
        "verified_connections": edge_breakdown.get("VERIFIED", 0),
        "probable_connections": edge_breakdown.get("PROBABLE", 0),
        "ambiguous_connections": edge_breakdown.get("AMBIGUOUS", 0),
        "disconnected_segments": edge_breakdown.get("DISCONNECTED", 0),
        "unresolved_connections": edge_breakdown.get("UNRESOLVED", 0),
        "last_analysis_at": (
            latest_run.completed_at.isoformat()
            if latest_run and latest_run.completed_at
            else None
        ),
        "last_duration_seconds": latest_run.duration_seconds if latest_run else None,
        "summary_details": latest_run.summary_json if latest_run else None,
    }


def query_topology_nodes(
    db: Session,
    *,
    min_lon: float | None = None,
    min_lat: float | None = None,
    max_lon: float | None = None,
    max_lat: float | None = None,
    node_type: str | None = None,
    connection_status: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    stmt = select(RailwayNetworkNode)
    if None not in (min_lon, min_lat, max_lon, max_lat):
        env = func.ST_MakeEnvelope(min_lon, min_lat, max_lon, max_lat, 4326)
        stmt = stmt.where(func.ST_Intersects(RailwayNetworkNode.geometry, env))
    if node_type:
        stmt = stmt.where(RailwayNetworkNode.node_type == node_type)
    if connection_status:
        stmt = stmt.where(RailwayNetworkNode.connection_status == connection_status)

    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(RailwayNetworkNode.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()

    return {
        "total": int(total),
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": r.id,
                "node_key": r.node_key,
                "node_type": r.node_type,
                "junction_classification": r.junction_classification,
                "degree": r.degree,
                "station_id": r.station_id,
                "component_id": r.component_id,
                "latitude": r.latitude,
                "longitude": r.longitude,
                "connection_status": r.connection_status,
            }
            for r in rows
        ],
    }


def query_topology_edges(
    db: Session,
    *,
    min_lon: float | None = None,
    min_lat: float | None = None,
    max_lon: float | None = None,
    max_lat: float | None = None,
    connection_status: str | None = None,
    component_id: int | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    stmt = select(RailwayNetworkEdge)
    if None not in (min_lon, min_lat, max_lon, max_lat):
        env = func.ST_MakeEnvelope(min_lon, min_lat, max_lon, max_lat, 4326)
        stmt = stmt.where(func.ST_Intersects(RailwayNetworkEdge.geometry, env))
    if connection_status:
        stmt = stmt.where(RailwayNetworkEdge.connection_confidence == connection_status)
    if component_id is not None:
        stmt = stmt.where(RailwayNetworkEdge.component_id == component_id)

    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(RailwayNetworkEdge.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()

    return {
        "total": int(total),
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": r.id,
                "track_id": r.track_id,
                "source_node_id": r.source_node_id,
                "target_node_id": r.target_node_id,
                "component_id": r.component_id,
                "track_type": r.track_type,
                "length_km": r.length_km,
                "connection_confidence": r.connection_confidence,
                "verification_status": r.verification_status,
                "is_duplicate_geometry": r.is_duplicate_geometry,
                "source_dataset": r.source_dataset,
            }
            for r in rows
        ],
    }


def get_station_topology(db: Session, station_code: str) -> dict[str, Any] | None:
    code = normalize_station_code(station_code)
    if not code:
        return None
    station = db.execute(
        select(Station).where(func.upper(func.trim(Station.station_code)) == code)
    ).scalar_one_or_none()
    if station is None:
        return None

    conn = db.execute(
        select(StationTrackConnectivity).where(
            StationTrackConnectivity.station_id == station.id
        )
    ).scalar_one_or_none()

    candidate_tracks = []
    if conn and conn.candidate_track_ids:
        t_rows = db.execute(
            select(RailwayTrack).where(RailwayTrack.id.in_(conn.candidate_track_ids))
        ).scalars().all()
        candidate_tracks = [
            {
                "track_id": t.id,
                "track_type": t.track_type,
                "name": t.name,
                "length_km": t.length_km,
                "usage": t.usage,
                "electrified": t.electrified,
            }
            for t in t_rows
        ]

    node_info = None
    if conn and conn.nearest_node_id is not None:
        n = db.get(RailwayNetworkNode, conn.nearest_node_id)
        if n is not None:
            node_info = {
                "node_id": n.id,
                "node_type": n.node_type,
                "junction_classification": n.junction_classification,
                "degree": n.degree,
                "component_id": n.component_id,
            }

    return {
        "station": {
            "id": station.id,
            "station_code": station.station_code,
            "station_name": station.station_name,
            "latitude": station.latitude,
            "longitude": station.longitude,
            "is_junction": station.is_junction,
        },
        "connectivity_status": conn.connectivity_status if conn else "UNRESOLVED",
        "distance_to_track_meters": conn.distance_to_track_meters if conn else None,
        "candidate_track_count": conn.candidate_track_count if conn else 0,
        "nearby_junction_count": conn.nearby_junction_count if conn else 0,
        "nearest_node": node_info,
        "candidate_tracks": candidate_tracks,
    }


def query_topology_components(
    db: Session,
    *,
    classification: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    stmt = select(RailwayNetworkComponent)
    if classification:
        stmt = stmt.where(RailwayNetworkComponent.classification == classification)

    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(RailwayNetworkComponent.edge_count.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()

    return {
        "total": int(total),
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": r.id,
                "component_code": r.component_code,
                "edge_count": r.edge_count,
                "node_count": r.node_count,
                "total_length_km": r.total_length_km,
                "station_count": r.station_count,
                "classification": r.classification,
                "has_verified_stations": r.has_verified_stations,
                "dominant_track_type": r.dominant_track_type,
            }
            for r in rows
        ],
    }


def get_topology_quality(db: Session) -> dict[str, Any]:
    """Return topology data-quality findings."""
    edge_counts = dict(
        db.execute(
            select(
                RailwayNetworkEdge.connection_confidence,
                func.count(RailwayNetworkEdge.id),
            ).group_by(RailwayNetworkEdge.connection_confidence)
        ).all()
    )
    dup_count = db.execute(
        select(func.count(RailwayNetworkEdge.id)).where(
            RailwayNetworkEdge.is_duplicate_geometry.is_(True)
        )
    ).scalar_one()
    stc_counts = dict(
        db.execute(
            select(
                StationTrackConnectivity.connectivity_status,
                func.count(StationTrackConnectivity.id),
            ).group_by(StationTrackConnectivity.connectivity_status)
        ).all()
    )
    junc_counts = dict(
        db.execute(
            select(
                RailwayNetworkNode.junction_classification,
                func.count(RailwayNetworkNode.id),
            ).group_by(RailwayNetworkNode.junction_classification)
        ).all()
    )
    comp_counts = dict(
        db.execute(
            select(
                RailwayNetworkComponent.classification,
                func.count(RailwayNetworkComponent.id),
            ).group_by(RailwayNetworkComponent.classification)
        ).all()
    )

    return {
        "edge_confidence_breakdown": {k: int(v) for k, v in edge_counts.items()},
        "duplicate_geometry_edges": int(dup_count),
        "station_connectivity_breakdown": {k: int(v) for k, v in stc_counts.items()},
        "junction_degree_breakdown": {k: int(v) for k, v in junc_counts.items()},
        "component_classification_breakdown": {k: int(v) for k, v in comp_counts.items()},
    }
