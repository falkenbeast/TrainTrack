"""
Station Intelligence service for TrainTrack (Falkenbeast Labs).

Provides:
1. Lightweight bounded station search by code or name (partial matching).
2. Comprehensive station intelligence combining Station metadata,
   Stage 21.1 Railway Network Topology connectivity, linked
   RailwayInfrastructureFeature records, and ingested RouteStop records.

Never fabricates missing metadata or treats proximity alone as verified connectivity.
"""

from __future__ import annotations

from collections import Counter
import math
import re
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models.infrastructure import RailwayInfrastructureFeature, RailwayTrack
from app.models.route import Route, RouteStop
from app.models.station import Station
from app.models.topology import (
    RailwayNetworkComponent,
    RailwayNetworkNode,
    StationTrackConnectivity,
)
from app.models.train_catalogue import TrainCatalogue, TrainCatalogueStop
from app.services.geospatial_service import find_stations_nearby
from app.utils.ntes_normalizer import normalize_station_code

STATION_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,10}$")

CONNECTIVITY_LABELS = {
    "VERIFIED_CONNECTED": "Verified",
    "PROBABLE_CONNECTED": "Probable",
    "MULTIPLE_POSSIBLE_CONNECTIONS": "Multiple possible connections",
    "NO_TRACK_CONNECTION_FOUND": "No track connection found",
    "MISSING_COORDINATES": "Coordinates unavailable",
    "AMBIGUOUS": "Ambiguous",
}


def search_stations_catalog(
    db: Session,
    *,
    query: str,
    limit: int = 15,
) -> list[dict[str, Any]]:
    """
    Search stations by station_code or station_name with ranked partial matching.
    Avoids N+1 queries by left-joining StationTrackConnectivity.
    """
    q = (query or "").strip()
    if not q:
        return []

    q_upper = q.upper()
    pattern = f"%{q}%"
    prefix_pattern = f"{q}%"

    rank_expr = case(
        (func.upper(Station.station_code) == q_upper, 0),
        (Station.station_code.ilike(prefix_pattern), 1),
        (Station.station_name.ilike(prefix_pattern), 2),
        (Station.station_code.ilike(pattern), 3),
        else_=4,
    )

    stmt = (
        select(
            Station.station_code,
            Station.station_name,
            Station.latitude,
            Station.longitude,
            Station.is_junction,
            Station.zone,
            Station.state,
            StationTrackConnectivity.connectivity_status,
        )
        .outerjoin(
            StationTrackConnectivity,
            StationTrackConnectivity.station_id == Station.id,
        )
        .where(
            or_(
                Station.station_code.ilike(pattern),
                Station.station_name.ilike(pattern),
            )
        )
        .order_by(rank_expr.asc(), Station.station_name.asc(), Station.station_code.asc())
        .limit(limit)
    )

    from app.services.station_enrichment_service import get_station_enrichment_map

    rows = db.execute(stmt).all()
    enrichment_map = get_station_enrichment_map(db)
    results: list[dict[str, Any]] = []
    for r in rows:
        enr = enrichment_map.get(str(r.station_code or "").strip().upper(), {})
        results.append(
            {
                "station_code": r.station_code,
                "station_name": r.station_name,
                "latitude": r.latitude,
                "longitude": r.longitude,
                "has_coordinates": r.latitude is not None and r.longitude is not None,
                "is_junction": bool(r.is_junction),
                "zone": enr.get("zone") or (None if r.zone == "?" else r.zone),
                "state": r.state or enr.get("state"),
                "connectivity_status": r.connectivity_status,
                "connectivity_label": CONNECTIVITY_LABELS.get(
                    r.connectivity_status or "", "Information unavailable"
                ),
            }
        )
    return results


def get_station_intelligence(db: Session, station_code: str) -> dict[str, Any] | None:
    """
    Retrieve honest, database-backed intelligence for a single station.
    Raises ValueError on invalid station_code format; returns None if not found.
    """
    cleaned = (station_code or "").strip()
    if not STATION_CODE_RE.fullmatch(cleaned):
        raise ValueError("Invalid station code format.")

    norm_code = normalize_station_code(cleaned) or cleaned.upper()
    station = db.execute(
        select(Station).where(func.upper(func.trim(Station.station_code)) == norm_code)
    ).scalar_one_or_none()
    if station is None:
        return None

    has_coords = station.latitude is not None and station.longitude is not None

    # 1. Network topology connectivity (from Stage 21.1 tables)
    conn = db.execute(
        select(StationTrackConnectivity).where(
            StationTrackConnectivity.station_id == station.id
        )
    ).scalar_one_or_none()

    nearest_node = None
    component_info = None
    if conn and conn.nearest_node_id is not None:
        node = db.get(RailwayNetworkNode, conn.nearest_node_id)
        if node is not None:
            nearest_node = {
                "node_id": node.id,
                "node_type": node.node_type,
                "junction_classification": node.junction_classification,
                "degree": node.degree,
                "connection_status": node.connection_status,
            }
            if node.component_id is not None:
                comp = db.get(RailwayNetworkComponent, node.component_id)
                if comp is not None:
                    component_info = {
                        "component_id": comp.id,
                        "component_code": comp.component_code,
                        "classification": comp.classification,
                        "edge_count": comp.edge_count,
                        "total_length_km": comp.total_length_km,
                        "station_count": comp.station_count,
                    }

    candidate_tracks: list[dict[str, Any]] = []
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

    if not has_coords:
        conn_status = "MISSING_COORDINATES"
    elif conn is not None:
        conn_status = conn.connectivity_status
    else:
        conn_status = "UNRESOLVED"

    # 2. Verified linked infrastructure features (strictly via station_id FK)
    infra_rows = db.execute(
        select(RailwayInfrastructureFeature)
        .where(RailwayInfrastructureFeature.station_id == station.id)
        .order_by(RailwayInfrastructureFeature.feature_type.asc(), RailwayInfrastructureFeature.id.asc())
    ).scalars().all()

    infra_counts = Counter(f.feature_type for f in infra_rows)
    infra_items = [
        {
            "id": f.id,
            "feature_type": f.feature_type,
            "name": f.name,
            "railway_classification": f.railway_classification,
            "source_name": f.source_name,
        }
        for f in infra_rows
    ]

    # 3. Routes passing through this station (from ingested RouteStop + Route + Train)
    route_rows = db.execute(
        select(RouteStop, Route)
        .join(Route, RouteStop.route_id == Route.id)
        .options(selectinload(Route.train))
        .where(
            RouteStop.station_id == station.id,
            Route.is_active.is_(True),
        )
        .order_by(Route.id.asc(), RouteStop.stop_sequence.asc())
    ).all()

    routes_list = [
        {
            "route_id": r.id,
            "route_name": r.route_name,
            "train_number": r.train.train_number if r.train else None,
            "train_name": r.train.train_name if r.train else None,
            "stop_sequence": rs.stop_sequence,
            "stop_type": rs.stop_type,
            "distance_from_origin_km": rs.distance_from_origin_km,
            "halt_minutes": rs.halt_minutes,
            "scheduled_arrival_time": (
                rs.scheduled_arrival_time.strftime("%H:%M")
                if rs.scheduled_arrival_time
                else None
            ),
            "scheduled_departure_time": (
                rs.scheduled_departure_time.strftime("%H:%M")
                if rs.scheduled_departure_time
                else None
            ),
        }
        for rs, r in route_rows
    ]

    nearby_stations: list[dict[str, Any]] = []
    if has_coords:
        nearby_raw = find_stations_nearby(
            db,
            latitude=station.latitude,
            longitude=station.longitude,
            radius_km=35.0,
            limit=7,
        )
        nearby_stations = [
            item
            for item in nearby_raw
            if str(item.get("station_code") or "").strip().upper() != station.station_code.upper()
        ][:6]

    from app.services.station_classification_service import get_station_classification
    from app.services.station_enrichment_service import (
        get_station_enrichment_map,
        get_station_platform_info,
        resolve_station_state_zone,
    )

    cls_info = get_station_classification(db, station.station_code)
    resolved_state, resolved_zone = resolve_station_state_zone(
        db,
        station_code=station.station_code,
        stored_state=station.state,
        stored_zone=station.zone,
        latitude=station.latitude,
        longitude=station.longitude,
    )
    enr_entry = get_station_enrichment_map(db).get(station.station_code.strip().upper(), {})
    platform_info = get_station_platform_info(db, station)

    return {
        "basic": {
            "id": station.id,
            "station_code": station.station_code,
            "station_name": station.station_name,
            "latitude": station.latitude,
            "longitude": station.longitude,
            "has_coordinates": has_coords,
            "zone": resolved_zone,
            "zone_source": enr_entry.get("zone_source"),
            "zone_confidence": enr_entry.get("zone_confidence"),
            "state": resolved_state,
            "state_source": enr_entry.get("state_source"),
            "is_junction": bool(station.is_junction),
            "classification": "Junction" if station.is_junction else "Station / Halt",
            "station_category": (cls_info or {}).get("station_category", "regional_station"),
            "classification_confidence": (cls_info or {}).get("classification_confidence", "LOW"),
            "classification_reason": (cls_info or {}).get("classification_reason"),
            "evidence_sources": (cls_info or {}).get("evidence_sources"),
            "platform_count": platform_info["platform_count"],
            "platform_count_verified": platform_info["platform_count_verified"],
            "mapped_osm_platform_count": platform_info["mapped_osm_platform_count"],
            "platform_source": platform_info["platform_source"],
        },
        "network": {
            "connectivity_status": conn_status,
            "connectivity_label": CONNECTIVITY_LABELS.get(
                conn_status, "Information unavailable"
            ),
            "distance_to_track_meters": conn.distance_to_track_meters if conn else None,
            "candidate_track_count": conn.candidate_track_count if conn else 0,
            "nearby_junction_count": conn.nearby_junction_count if conn else 0,
            "has_multiple_connections": conn_status == "MULTIPLE_POSSIBLE_CONNECTIONS",
            "nearest_node": nearest_node,
            "component": component_info,
            "candidate_tracks": candidate_tracks,
            "proximity_note": (
                "Proximity to nearby mapped tracks does not by itself confirm a physical track connection."
            ),
        },
        "infrastructure": {
            "linked_feature_count": len(infra_items),
            "by_type": {k: int(v) for k, v in infra_counts.items()},
            "features": infra_items,
            "source_note": (
                "Mapped infrastructure is based on available OpenStreetMap-derived data linked to this station."
            ),
        },
        "routes": {
            "known_routes_count": len(routes_list),
            "items": routes_list,
            "completeness_note": (
                "Reflects routes currently ingested in TrainTrack; not an exhaustive list of all Indian Railways services."
            ),
        },
        "nearby_stations": nearby_stations,
    }


def get_station_catalogue_trains(
    db: Session,
    station_code: str,
    *,
    q: str | None = None,
    page: int = 1,
    limit: int = 15,
    sort_by: str = "train_number",
) -> dict[str, Any] | None:
    """
    Paginated, searchable lookup of TrainCatalogue trains serving a station.
    Uses indexed TrainCatalogueStop.station_code lookup, deduplicates trains
    when a train visits the station more than once, and preserves all visit
    stop sequences for the paginated slice without loading all rows into memory.
    """
    cleaned = (station_code or "").strip()
    if not STATION_CODE_RE.fullmatch(cleaned):
        raise ValueError("Invalid station code format.")

    norm_code = normalize_station_code(cleaned) or cleaned.upper()
    station = db.execute(
        select(Station.id, Station.station_code, Station.station_name).where(
            func.upper(func.trim(Station.station_code)) == norm_code
        )
    ).one_or_none()
    if station is None:
        return None

    sort_key = (sort_by or "train_number").strip().lower()
    if sort_key not in {"train_number", "train_name"}:
        raise ValueError("Unsupported sort_by. Use 'train_number' or 'train_name'.")

    search_q = (q or "").strip()
    filters = [
        TrainCatalogue.is_active.is_(True),
        TrainCatalogueStop.station_code == norm_code,
    ]
    if search_q:
        pattern = f"%{search_q}%"
        filters.append(
            or_(
                TrainCatalogue.train_number.ilike(pattern),
                TrainCatalogue.train_name.ilike(pattern),
            )
        )

    total_trains = int(
        db.scalar(
            select(func.count(func.distinct(TrainCatalogue.id)))
            .select_from(TrainCatalogueStop)
            .join(TrainCatalogue, TrainCatalogueStop.catalogue_id == TrainCatalogue.id)
            .where(*filters)
        )
        or 0
    )

    total_pages = max(1, math.ceil(total_trains / limit)) if total_trains > 0 else 1
    safe_page = min(max(1, page), total_pages)
    offset = (safe_page - 1) * limit

    order_cols = (
        [func.lower(TrainCatalogue.train_name).asc(), TrainCatalogue.train_number.asc()]
        if sort_key == "train_name"
        else [TrainCatalogue.train_number.asc(), TrainCatalogue.id.asc()]
    )

    train_rows = db.execute(
        select(
            TrainCatalogue.id,
            TrainCatalogue.train_number,
            TrainCatalogue.train_name,
            TrainCatalogue.train_type,
            TrainCatalogue.source_station_code,
            TrainCatalogue.source_station_name,
            TrainCatalogue.destination_station_code,
            TrainCatalogue.destination_station_name,
        )
        .join(TrainCatalogueStop, TrainCatalogueStop.catalogue_id == TrainCatalogue.id)
        .where(*filters)
        .group_by(TrainCatalogue.id)
        .order_by(*order_cols)
        .offset(offset)
        .limit(limit)
    ).all()

    items: list[dict[str, Any]] = []
    if train_rows:
        cat_ids = [r.id for r in train_rows]

        # Batched stop visits at this station (only for current page <= limit)
        visit_rows = db.execute(
            select(
                TrainCatalogueStop.catalogue_id,
                TrainCatalogueStop.sequence,
                TrainCatalogueStop.scheduled_arrival,
                TrainCatalogueStop.scheduled_departure,
            )
            .where(
                TrainCatalogueStop.catalogue_id.in_(cat_ids),
                TrainCatalogueStop.station_code == norm_code,
            )
            .order_by(
                TrainCatalogueStop.catalogue_id.asc(),
                TrainCatalogueStop.sequence.asc(),
            )
        ).all()

        visits_by_cat: dict[int, list[dict[str, Any]]] = {}
        for vr in visit_rows:
            visits_by_cat.setdefault(vr.catalogue_id, []).append(
                {
                    "sequence": vr.sequence,
                    "scheduled_arrival": vr.scheduled_arrival,
                    "scheduled_departure": vr.scheduled_departure,
                }
            )

        # Batched total stop count per train (only for current page <= limit)
        total_stop_rows = db.execute(
            select(
                TrainCatalogueStop.catalogue_id,
                func.count(TrainCatalogueStop.id).label("cnt"),
            )
            .where(TrainCatalogueStop.catalogue_id.in_(cat_ids))
            .group_by(TrainCatalogueStop.catalogue_id)
        ).all()
        total_stops_map = {r.catalogue_id: int(r.cnt) for r in total_stop_rows}

        from app.services.train_classification_service import classify_train

        for r in train_rows:
            visits = visits_by_cat.get(r.id, [])
            primary = visits[0] if visits else {}
            arr = primary.get("scheduled_arrival")
            dep = primary.get("scheduled_departure")
            cls_res = classify_train(train_number=r.train_number, train_name=r.train_name)
            items.append(
                {
                    "train_number": r.train_number,
                    "train_name": r.train_name,
                    "train_type": cls_res.category_name,
                    "category_id": cls_res.category_id,
                    "category_color": cls_res.category_color,
                    "origin_station_code": r.source_station_code,
                    "origin_station_name": r.source_station_name,
                    "destination_station_code": r.destination_station_code,
                    "destination_station_name": r.destination_station_name,
                    "stop_sequence": primary.get("sequence"),
                    "total_stops": total_stops_map.get(r.id, 0),
                    "scheduled_arrival": arr,
                    "scheduled_departure": dep,
                    "arrival_status": "AVAILABLE" if arr else "UNAVAILABLE",
                    "departure_status": "AVAILABLE" if dep else "UNAVAILABLE",
                    "visit_count": len(visits),
                    "visits": visits,
                }
            )

    return {
        "station_code": station.station_code,
        "station_name": station.station_name,
        "total_trains": total_trains,
        "page": safe_page,
        "limit": limit,
        "total_pages": total_pages,
        "sort_by": sort_key,
        "query": search_q or None,
        "source_note": "Showing trains available in the TrainTrack railway timetable catalogue.",
        "items": items,
    }


def _parse_board_halt_minutes(
    halt_info: str | None,
    arr_str: str | None,
    dep_str: str | None,
) -> int | None:
    if halt_info:
        m = re.search(r"(\d+)", str(halt_info))
        if m:
            mins = int(m.group(1))
            if 0 <= mins <= 240:
                return mins
    if arr_str and dep_str:
        ma = re.match(r"^\s*(\d{1,2}):(\d{2})", str(arr_str))
        mb = re.match(r"^\s*(\d{1,2}):(\d{2})", str(dep_str))
        if ma and mb:
            t1 = int(ma.group(1)) * 60 + int(ma.group(2))
            t2 = int(mb.group(1)) * 60 + int(mb.group(2))
            diff = t2 - t1
            if diff < 0:
                diff += 1440
            if 0 <= diff <= 180:
                return diff
    return None


def _clock_sort_key(val: str | None) -> tuple[int, str]:
    if not val:
        return (99999, "")
    m = re.match(r"^\s*(\d{1,2}):(\d{2})", str(val))
    if not m:
        return (99999, str(val))
    return (int(m.group(1)) * 60 + int(m.group(2)), str(val))


def get_station_timetable_board(
    db: Session,
    station_code: str,
    *,
    board_type: str = "departures",
    board_date: Any = None,
    q: str | None = None,
    category: str | None = None,
    sort_by: str = "time",
    page: int = 1,
    limit: int = 12,
) -> dict[str, Any] | None:
    """
    Date-aware Station Arrivals & Departures Board backed by TrainCatalogueStop,
    running-day & overnight day-offset filtering, 9-category classification,
    verified JourneyStop platform lookup, and three-state passenger lifecycle.
    """
    from datetime import date as date_cls, datetime as dt_cls, timedelta
    from app.models.journey import Journey, JourneyStop
    from app.models.train import Train
    from app.services.journey_lifecycle_service import (
        is_train_operating_on_date,
        now_ist,
        resolve_journey_lifecycle,
    )
    from app.services.train_classification_service import classify_train

    cleaned = (station_code or "").strip()
    if not STATION_CODE_RE.fullmatch(cleaned):
        raise ValueError("Invalid station code format.")

    b_type = (board_type or "departures").strip().lower()
    if b_type not in {"arrivals", "departures"}:
        raise ValueError("Invalid board_type. Use 'arrivals' or 'departures'.")

    sort_key = (sort_by or "time").strip().lower()
    if sort_key not in {"time", "train_number", "train_name"}:
        raise ValueError("Unsupported sort_by. Use 'time', 'train_number', or 'train_name'.")

    now_dt = now_ist()
    if board_date is None:
        target_date = now_dt.date()
    elif isinstance(board_date, dt_cls):
        target_date = board_date.date()
    elif isinstance(board_date, date_cls):
        target_date = board_date
    else:
        target_date = date_cls.fromisoformat(str(board_date).strip())

    norm_code = normalize_station_code(cleaned) or cleaned.upper()
    station = db.execute(
        select(Station.id, Station.station_code, Station.station_name).where(
            func.upper(func.trim(Station.station_code)) == norm_code
        )
    ).one_or_none()
    if station is None:
        return None

    search_q = (q or "").strip()
    cat_filter = (category or "").strip()

    filters = [
        TrainCatalogue.is_active.is_(True),
        func.upper(func.trim(TrainCatalogueStop.station_code)) == norm_code,
    ]
    if b_type == "arrivals":
        filters.append(TrainCatalogueStop.scheduled_arrival.is_not(None))
        filters.append(TrainCatalogueStop.scheduled_arrival != "")
    else:
        filters.append(TrainCatalogueStop.scheduled_departure.is_not(None))
        filters.append(TrainCatalogueStop.scheduled_departure != "")

    if search_q:
        pattern = f"%{search_q}%"
        filters.append(
            or_(
                TrainCatalogue.train_number.ilike(pattern),
                TrainCatalogue.train_name.ilike(pattern),
            )
        )

    raw_rows = db.execute(
        select(
            TrainCatalogue.id,
            TrainCatalogue.train_number,
            TrainCatalogue.train_name,
            TrainCatalogue.running_days,
            TrainCatalogue.source_station_code,
            TrainCatalogue.source_station_name,
            TrainCatalogue.destination_station_code,
            TrainCatalogue.destination_station_name,
            TrainCatalogueStop.sequence,
            TrainCatalogueStop.scheduled_arrival,
            TrainCatalogueStop.scheduled_departure,
            TrainCatalogueStop.journey_day,
            TrainCatalogueStop.halt_information,
        )
        .join(TrainCatalogueStop, TrainCatalogueStop.catalogue_id == TrainCatalogue.id)
        .where(*filters)
    ).all()

    matched: list[dict[str, Any]] = []
    for r in raw_rows:
        day_offset = max(0, int(r.journey_day or 1) - 1)
        origin_date = target_date - timedelta(days=day_offset)
        operates = is_train_operating_on_date(origin_date, r.running_days)
        if operates is False:
            continue

        cls_res = classify_train(train_number=r.train_number, train_name=r.train_name)
        if cat_filter and cls_res.category_name.lower() != cat_filter.lower():
            continue

        primary_time = r.scheduled_arrival if b_type == "arrivals" else r.scheduled_departure
        matched.append(
            {
                "catalogue_id": r.id,
                "train_number": r.train_number,
                "train_name": r.train_name,
                "running_days": r.running_days,
                "category_name": cls_res.category_name,
                "category_id": cls_res.category_id,
                "category_color": cls_res.category_color,
                "origin_station_code": r.source_station_code,
                "origin_station_name": r.source_station_name,
                "destination_station_code": r.destination_station_code,
                "destination_station_name": r.destination_station_name,
                "sequence": r.sequence,
                "scheduled_arrival": r.scheduled_arrival,
                "scheduled_departure": r.scheduled_departure,
                "journey_day": int(r.journey_day or 1),
                "origin_date": origin_date,
                "halt_minutes": _parse_board_halt_minutes(
                    r.halt_information, r.scheduled_arrival, r.scheduled_departure
                ),
                "_primary_time": primary_time,
            }
        )

    if sort_key == "train_number":
        matched.sort(key=lambda x: (x["train_number"], _clock_sort_key(x["_primary_time"])))
    elif sort_key == "train_name":
        matched.sort(
            key=lambda x: ((x["train_name"] or "").lower(), _clock_sort_key(x["_primary_time"]), x["train_number"])
        )
    else:
        matched.sort(key=lambda x: (_clock_sort_key(x["_primary_time"]), x["train_number"], x["sequence"]))

    total_items = len(matched)
    total_pages = max(1, math.ceil(total_items / limit)) if total_items > 0 else 1
    safe_page = min(max(1, page), total_pages)
    offset = (safe_page - 1) * limit
    page_slice = matched[offset : offset + limit]

    if page_slice:
        cat_ids = list({x["catalogue_id"] for x in page_slice})
        train_nums = list({x["train_number"] for x in page_slice})
        origin_dates = list({x["origin_date"] for x in page_slice})

        bound_rows = db.execute(
            select(
                TrainCatalogueStop.catalogue_id,
                TrainCatalogueStop.sequence,
                TrainCatalogueStop.scheduled_arrival,
                TrainCatalogueStop.scheduled_departure,
                TrainCatalogueStop.journey_day,
            )
            .where(TrainCatalogueStop.catalogue_id.in_(cat_ids))
            .order_by(TrainCatalogueStop.catalogue_id.asc(), TrainCatalogueStop.sequence.asc())
        ).all()

        bounds_by_cat: dict[int, tuple[Any, Any, int]] = {}
        stops_by_cat: dict[int, list[Any]] = {}
        for br in bound_rows:
            stops_by_cat.setdefault(br.catalogue_id, []).append(br)
        for cid, slist in stops_by_cat.items():
            first_s, last_s = slist[0], slist[-1]
            bounds_by_cat[cid] = (
                first_s.scheduled_departure or first_s.scheduled_arrival,
                last_s.scheduled_arrival or last_s.scheduled_departure,
                int(last_s.journey_day or 1),
            )

        j_rows = db.execute(
            select(
                Train.train_number,
                Journey.journey_date,
                Journey.journey_status,
                Journey.actual_first_departure_at,
                Journey.actual_final_arrival_at,
                JourneyStop.platform,
            )
            .join(Train, Journey.train_id == Train.id)
            .outerjoin(
                JourneyStop,
                (JourneyStop.journey_id == Journey.id)
                & (JourneyStop.station_id == station.id),
            )
            .where(
                Train.train_number.in_(train_nums),
                Journey.journey_date.in_(origin_dates),
            )
        ).all()
        journey_map: dict[tuple[str, Any], dict[str, Any]] = {}
        for jr in j_rows:
            key = (jr.train_number, jr.journey_date)
            if key not in journey_map:
                journey_map[key] = {
                    "journey_status": jr.journey_status,
                    "actual_first_departure_at": jr.actual_first_departure_at,
                    "actual_final_arrival_at": jr.actual_final_arrival_at,
                    "platform_number": jr.platform,
                }

        for item in page_slice:
            cid = item["catalogue_id"]
            b = bounds_by_cat.get(cid, (None, None, 1))
            jinfo = journey_map.get((item["train_number"], item["origin_date"]), {})
            lc = resolve_journey_lifecycle(
                train_number=item["train_number"],
                service_date=item["origin_date"],
                scheduled_departure_str=b[0],
                scheduled_arrival_str=b[1],
                destination_journey_day=b[2],
                running_days=item["running_days"],
                provider_status=jinfo.get("journey_status"),
                actual_departure_at=jinfo.get("actual_first_departure_at"),
                actual_final_arrival_at=jinfo.get("actual_final_arrival_at"),
                reference_now=now_dt,
            )
            pf = (jinfo.get("platform_number") or "").strip() or None
            item["destination_scheduled_arrival"] = b[1]
            item["platform_number"] = pf
            item["passenger_status"] = lc["passenger_status"]
            item["origin_date"] = item["origin_date"].isoformat()
            item.pop("catalogue_id", None)
            item.pop("_primary_time", None)

    return {
        "station_code": station.station_code,
        "station_name": station.station_name,
        "board_type": b_type,
        "board_date": target_date.isoformat(),
        "q": search_q,
        "category": cat_filter or None,
        "sort_by": sort_key,
        "page": safe_page,
        "limit": limit,
        "total_items": total_items,
        "total_pages": total_pages,
        "items": page_slice,
    }


def get_station_nearby_connectivity(
    db: Session,
    station_code: str,
    *,
    radius_km: float = 50.0,
    limit: int = 20,
) -> dict[str, Any] | None:
    """
    Stage 2.6: PostGIS nearby railway stations intelligence with:
    - radius_km validated to (1, 100], default 50 km
    - selected station excluded & duplicates removed
    - enriched state, railway zone, and 4-tier station classification
    - direct timetable connectivity evidence from TrainCatalogueStop
    - connectivity summary (direct nearby count, reachable destinations,
      nearby junctions, represented railway zones)
    """
    from sqlalchemy import text
    from app.services.station_classification_service import get_station_classification
    from app.services.station_enrichment_service import get_station_enrichment_map

    cleaned = (station_code or "").strip()
    if not STATION_CODE_RE.fullmatch(cleaned):
        raise ValueError("Invalid station code format.")
    if radius_km <= 0 or radius_km > 100.0:
        raise ValueError("radius_km must be between 1 and 100.")
    if limit < 1 or limit > 50:
        raise ValueError("limit must be between 1 and 50.")

    norm_code = normalize_station_code(cleaned) or cleaned.upper()
    station = db.execute(
        select(
            Station.id,
            Station.station_code,
            Station.station_name,
            Station.latitude,
            Station.longitude,
        ).where(func.upper(func.trim(Station.station_code)) == norm_code)
    ).one_or_none()
    if station is None:
        return None

    has_coords = station.latitude is not None and station.longitude is not None
    if not has_coords:
        return {
            "station_code": station.station_code,
            "station_name": station.station_name,
            "radius_km": float(radius_km),
            "has_coordinates": False,
            "summary": {
                "nearby_count": 0,
                "direct_connected_nearby_count": 0,
                "distinct_reachable_destinations": 0,
                "nearby_junction_count": 0,
                "zones_represented": [],
            },
            "items": [],
        }

    # 1. Distinct timetable-connected station codes sharing an active TrainCatalogue train
    direct_rows = db.execute(
        text(
            """
            SELECT upper(trim(b.station_code)) AS code,
                   count(DISTINCT a.catalogue_id) AS train_count
            FROM train_catalogue_stops a
            JOIN train_catalogue_stops b
              ON a.catalogue_id = b.catalogue_id
             AND a.sequence <> b.sequence
            JOIN train_catalogue tc ON tc.id = a.catalogue_id
            WHERE tc.is_active = true
              AND upper(trim(a.station_code)) = :code
              AND b.station_code IS NOT NULL
              AND upper(trim(b.station_code)) <> :code
            GROUP BY upper(trim(b.station_code))
            """
        ),
        {"code": norm_code},
    ).all()
    direct_map: dict[str, int] = {str(r[0]): int(r[1]) for r in direct_rows}

    # 2. PostGIS spatial query for nearby stations (excluding selected station)
    nearby_rows = db.execute(
        text(
            """
            SELECT s.station_code,
                   s.station_name,
                   s.latitude,
                   s.longitude,
                   s.state,
                   s.zone,
                   s.is_junction,
                   ROUND((ST_Distance(
                       s.location,
                       ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography
                   ) / 1000.0)::numeric, 2) AS distance_km
            FROM stations s
            WHERE s.location IS NOT NULL
              AND upper(trim(s.station_code)) <> :code
              AND ST_DWithin(
                  s.location,
                  ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography,
                  :radius_m
              )
            ORDER BY distance_km ASC, s.station_code ASC
            LIMIT :lim
            """
        ),
        {
            "lon": float(station.longitude),
            "lat": float(station.latitude),
            "code": norm_code,
            "radius_m": float(radius_km) * 1000.0,
            "lim": int(limit),
        },
    ).all()

    enrichment_map = get_station_enrichment_map(db)
    seen_codes: set[str] = set()
    items: list[dict[str, Any]] = []
    zones_set: set[str] = set()
    direct_nearby_count = 0
    junction_count = 0

    for r in nearby_rows:
        code = str(r[0] or "").strip().upper()
        if not code or code == norm_code or code in seen_codes:
            continue
        seen_codes.add(code)
        enr = enrichment_map.get(code, {})
        eff_state = r[4] or enr.get("state")
        eff_zone = enr.get("zone") or (None if r[5] == "?" else r[5])
        if eff_zone:
            zones_set.add(eff_zone)
        is_junc = bool(r[6])
        if is_junc:
            junction_count += 1
        train_cnt = direct_map.get(code, 0)
        is_direct = train_cnt > 0
        if is_direct:
            direct_nearby_count += 1
        cls_info = get_station_classification(db, code)
        items.append(
            {
                "station_code": code,
                "station_name": r[1],
                "latitude": float(r[2]) if r[2] is not None else None,
                "longitude": float(r[3]) if r[3] is not None else None,
                "distance_km": float(r[7]) if r[7] is not None else None,
                "state": eff_state,
                "zone": eff_zone,
                "is_junction": is_junc,
                "station_category": (cls_info or {}).get("station_category", "regional_station"),
                "direct_connection": is_direct,
                "direct_train_count": train_cnt,
            }
        )

    return {
        "station_code": station.station_code,
        "station_name": station.station_name,
        "radius_km": float(radius_km),
        "has_coordinates": True,
        "summary": {
            "nearby_count": len(items),
            "direct_connected_nearby_count": direct_nearby_count,
            "distinct_reachable_destinations": len(direct_map),
            "nearby_junction_count": junction_count,
            "zones_represented": sorted(zones_set),
        },
        "items": items,
    }


def get_station_pair_connections(
    db: Session,
    station_code: str,
    target_code: str,
    *,
    limit: int = 12,
) -> dict[str, Any] | None:
    """
    Return direct TrainCatalogue services connecting `station_code` -> `target_code`
    with scheduled departure/arrival, intermediate stop count, and duration.
    """
    from sqlalchemy import text
    from app.services.train_classification_service import classify_train

    c1 = (station_code or "").strip().upper()
    c2 = (target_code or "").strip().upper()
    if not STATION_CODE_RE.fullmatch(c1) or not STATION_CODE_RE.fullmatch(c2):
        raise ValueError("Invalid station code format.")
    if c1 == c2:
        raise ValueError("Origin and destination station codes must differ.")

    src = db.execute(
        select(Station.station_code, Station.station_name).where(
            func.upper(func.trim(Station.station_code)) == c1
        )
    ).one_or_none()
    if src is None:
        return None

    rows = db.execute(
        text(
            """
            SELECT tc.train_number,
                   tc.train_name,
                   a.scheduled_departure,
                   b.scheduled_arrival,
                   a.journey_day AS dep_day,
                   b.journey_day AS arr_day,
                   (b.sequence - a.sequence - 1) AS intermediate_stops
            FROM train_catalogue tc
            JOIN train_catalogue_stops a
              ON a.catalogue_id = tc.id
             AND upper(trim(a.station_code)) = :c1
            JOIN train_catalogue_stops b
              ON b.catalogue_id = tc.id
             AND upper(trim(b.station_code)) = :c2
             AND b.sequence > a.sequence
            WHERE tc.is_active = true
            ORDER BY tc.train_number ASC
            LIMIT :lim
            """
        ),
        {"c1": c1, "c2": c2, "lim": int(limit)},
    ).all()

    items: list[dict[str, Any]] = []
    for r in rows:
        cls_res = classify_train(train_number=r[0], train_name=r[1])
        dep_m = _clock_sort_key(r[2])[0]
        arr_m = _clock_sort_key(r[3])[0]
        dur_min = None
        if dep_m < 99999 and arr_m < 99999:
            d_off = max(0, int((r[5] or 1) - (r[4] or 1)))
            total_m = d_off * 1440 + (arr_m - dep_m)
            if total_m < 0:
                total_m += 1440
            if 0 < total_m <= 14400:
                dur_min = total_m
        items.append(
            {
                "train_number": r[0],
                "train_name": r[1],
                "category_name": cls_res.category_name,
                "category_color": cls_res.category_color,
                "scheduled_departure": r[2],
                "scheduled_arrival": r[3],
                "duration_minutes": dur_min,
                "intermediate_stops": max(0, int(r[6] or 0)),
            }
        )

    return {
        "from_station_code": c1,
        "to_station_code": c2,
        "direct_service_count": len(items),
        "items": items,
    }
