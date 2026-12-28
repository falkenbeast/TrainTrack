"""
Route Intelligence service for TrainTrack (Falkenbeast Labs).

Combines:
1. TrainCatalogue + TrainCatalogueStop (primary timetable/catalogue source)
   with Route + RouteStop fallback when catalogue data is unavailable.
2. Station coordinates & Stage 21.1 Railway Network Topology connectivity
   (batched query, zero N+1).
3. Topology-aware physical railway_tracks geometry matching (no straight-line
   interpolation for unmapped gaps).
4. Honest route completeness & network coverage metrics.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.route import Route, RouteStop
from app.models.station import Station
from app.models.topology import (
    RailwayNetworkComponent,
    RailwayNetworkNode,
    StationTrackConnectivity,
)
from app.models.train import Train
from app.models.train_catalogue import TrainCatalogue, TrainCatalogueStop
from app.services.geospatial_service import match_located_stops_to_railway_tracks
from app.services.station_intelligence_service import CONNECTIVITY_LABELS
from app.utils.ntes_normalizer import normalize_station_code

TRAIN_NUMBER_RE = re.compile(r"^\d{4,6}$")
HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?$")


def _parse_hhmm_minutes(val: str | None) -> int | None:
    if not val:
        return None
    cleaned = val.strip()
    m = HHMM_RE.fullmatch(cleaned)
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def _format_hhmm(val: str | None) -> str | None:
    if not val:
        return None
    cleaned = val.strip()
    m = HHMM_RE.fullmatch(cleaned)
    if not m:
        return None
    return f"{int(m.group(1)):02d}:{int(m.group(2)):02d}"


def _parse_halt_minutes(
    halt_info: str | None,
    arr_str: str | None,
    dep_str: str | None,
) -> int | None:
    if halt_info:
        m = re.search(r"(\d+)", halt_info)
        if m:
            mins = int(m.group(1))
            if 0 <= mins <= 240:
                return mins
    arr_m = _parse_hhmm_minutes(arr_str)
    dep_m = _parse_hhmm_minutes(dep_str)
    if arr_m is not None and dep_m is not None:
        diff = dep_m - arr_m
        if diff < 0:
            diff += 1440
        if 0 <= diff <= 180:
            return diff
    return None


def _compute_duration_minutes(stops: list[dict[str, Any]]) -> tuple[int | None, str | None]:
    if len(stops) < 2:
        return None, None
    first = stops[0]
    last = stops[-1]
    dep_m = _parse_hhmm_minutes(first.get("scheduled_departure"))
    arr_m = _parse_hhmm_minutes(last.get("scheduled_arrival"))
    if dep_m is None or arr_m is None:
        return None, None

    day_start = first.get("journey_day")
    day_end = last.get("journey_day")
    if isinstance(day_start, int) and isinstance(day_end, int) and day_end >= day_start:
        total_min = (day_end - day_start) * 1440 + (arr_m - dep_m)
    else:
        total_min = arr_m - dep_m
        if total_min < 0:
            total_min += 1440

    if total_min <= 0 or total_min > 14400:
        return None, None

    hours, mins = divmod(total_min, 60)
    return total_min, f"{hours}h {mins:02d}m"


def get_route_intelligence(db: Session, train_number: str) -> dict[str, Any] | None:
    """
    Build Route Intelligence for a train number.
    Raises ValueError on invalid train number; returns None if not found.
    """
    cleaned = (train_number or "").strip()
    if not TRAIN_NUMBER_RE.fullmatch(cleaned):
        raise ValueError("Invalid train number. Expected 4 to 6 digits.")

    catalogue = db.execute(
        select(TrainCatalogue)
        .options(selectinload(TrainCatalogue.stops))
        .where(
            TrainCatalogue.train_number == cleaned,
            TrainCatalogue.is_active.is_(True),
        )
    ).scalar_one_or_none()

    active_route = db.execute(
        select(Route)
        .join(Train, Route.train_id == Train.id)
        .options(
            selectinload(Route.train),
            selectinload(Route.origin_station),
            selectinload(Route.destination_station),
            selectinload(Route.route_stops).selectinload(RouteStop.station),
        )
        .where(
            Train.train_number == cleaned,
            Route.is_active.is_(True),
        )
        .order_by(Route.id.desc())
        .limit(1)
    ).scalar_one_or_none()

    if catalogue is None and active_route is None:
        return None

    raw_stops: list[dict[str, Any]] = []
    data_source = "TRAIN_CATALOGUE"

    if catalogue is not None and catalogue.stops:
        for s in catalogue.stops:
            code = normalize_station_code(s.station_code) if s.station_code else None
            arr = _format_hhmm(s.scheduled_arrival)
            dep = _format_hhmm(s.scheduled_departure)
            raw_stops.append(
                {
                    "sequence": s.sequence,
                    "station_code": code,
                    "station_name": s.station_name,
                    "scheduled_arrival": arr,
                    "scheduled_departure": dep,
                    "halt_minutes": _parse_halt_minutes(s.halt_information, arr, dep),
                    "journey_day": s.journey_day,
                    "distance_km": s.distance_km,
                }
            )
    elif active_route is not None and active_route.route_stops:
        data_source = "INGESTED_OPERATIONAL_ROUTE"
        for rs in active_route.route_stops:
            arr = (
                rs.scheduled_arrival_time.strftime("%H:%M")
                if rs.scheduled_arrival_time
                else None
            )
            dep = (
                rs.scheduled_departure_time.strftime("%H:%M")
                if rs.scheduled_departure_time
                else None
            )
            is_non_stopping = (
                (rs.stop_type or "").strip().upper() in ("NON_STOPPING", "PASS_THROUGH")
                or rs.halt_minutes == 0
            )
            raw_stops.append(
                {
                    "sequence": rs.stop_sequence,
                    "station_code": rs.station.station_code if rs.station else None,
                    "station_name": (
                        rs.station.station_name
                        if rs.station
                        else rs.raw_station_name or "Unknown Station"
                    ),
                    "scheduled_arrival": arr,
                    "scheduled_departure": dep,
                    "halt_minutes": rs.halt_minutes,
                    "no_halt_scheduled": is_non_stopping,
                    "journey_day": (
                        rs.day_offset + 1 if rs.day_offset is not None else None
                    ),
                    "distance_km": rs.distance_from_origin_km,
                }
            )
    else:
        data_source = "CATALOGUE_METADATA_ONLY"

    # Batch-fetch Station + StationTrackConnectivity + Node + Component
    stop_codes = sorted({s["station_code"] for s in raw_stops if s.get("station_code")})
    station_by_code: dict[str, dict[str, Any]] = {}
    components_map: dict[int, dict[str, Any]] = {}

    if stop_codes:
        rows = db.execute(
            select(
                Station.id,
                Station.station_code,
                Station.station_name,
                Station.latitude,
                Station.longitude,
                Station.is_junction,
                StationTrackConnectivity.connectivity_status,
                RailwayNetworkComponent.id.label("comp_id"),
                RailwayNetworkComponent.component_code,
                RailwayNetworkComponent.classification,
                RailwayNetworkComponent.edge_count,
                RailwayNetworkComponent.station_count,
            )
            .outerjoin(
                StationTrackConnectivity,
                StationTrackConnectivity.station_id == Station.id,
            )
            .outerjoin(
                RailwayNetworkNode,
                RailwayNetworkNode.id == StationTrackConnectivity.nearest_node_id,
            )
            .outerjoin(
                RailwayNetworkComponent,
                RailwayNetworkComponent.id == RailwayNetworkNode.component_id,
            )
            .where(func.upper(func.trim(Station.station_code)).in_(stop_codes))
        ).all()

        for r in rows:
            code_u = r.station_code.strip().upper()
            has_coords = r.latitude is not None and r.longitude is not None
            conn_status = (
                "MISSING_COORDINATES"
                if not has_coords
                else (r.connectivity_status or "UNRESOLVED")
            )
            station_by_code[code_u] = {
                "station_id": r.id,
                "station_code": code_u,
                "station_name": r.station_name,
                "latitude": r.latitude,
                "longitude": r.longitude,
                "has_coordinates": has_coords,
                "is_junction": bool(r.is_junction),
                "connectivity_status": conn_status,
                "connectivity_label": CONNECTIVITY_LABELS.get(
                    conn_status, "Information unavailable"
                ),
                "component_id": r.comp_id,
            }
            if r.comp_id is not None and r.comp_id not in components_map:
                components_map[r.comp_id] = {
                    "component_id": r.comp_id,
                    "component_code": r.component_code,
                    "classification": r.classification,
                    "edge_count": r.edge_count,
                    "station_count": r.station_count,
                }

    enriched_stops: list[dict[str, Any]] = []
    located_stops: list[tuple[int, float, float]] = []
    located_stop_indices: list[int] = []

    stops_with_coords = 0
    stops_with_times = 0
    network_associated_stops = 0
    verified_or_probable_stops = 0
    ambiguous_stops = 0
    unmatched_stops = 0
    missing_coord_stops = 0

    total_stops = len(raw_stops)
    for idx, s in enumerate(raw_stops):
        code = s["station_code"]
        meta = station_by_code.get(code) if code else None
        has_coords = bool(meta and meta["has_coordinates"])
        lat = meta["latitude"] if has_coords else None
        lon = meta["longitude"] if has_coords else None
        conn_status = meta["connectivity_status"] if meta else "MISSING_COORDINATES"
        conn_label = (
            meta["connectivity_label"] if meta else "Coordinates unavailable"
        )

        if has_coords and lat is not None and lon is not None:
            stops_with_coords += 1
            located_stops.append((int(s["sequence"]), float(lon), float(lat)))
            located_stop_indices.append(idx)
        else:
            missing_coord_stops += 1

        if s["scheduled_arrival"] is not None or s["scheduled_departure"] is not None:
            stops_with_times += 1

        if conn_status in ("VERIFIED_CONNECTED", "PROBABLE_CONNECTED"):
            network_associated_stops += 1
            verified_or_probable_stops += 1
        elif conn_status in ("MULTIPLE_POSSIBLE_CONNECTIONS", "AMBIGUOUS"):
            network_associated_stops += 1
            ambiguous_stops += 1
        elif conn_status == "NO_TRACK_CONNECTION_FOUND":
            unmatched_stops += 1

        is_origin = idx == 0
        is_destination = idx == total_stops - 1 and total_stops > 1
        no_halt_scheduled = (
            not is_origin
            and not is_destination
            and s["halt_minutes"] == 0
            and s["scheduled_arrival"] is not None
            and s["scheduled_arrival"] == s["scheduled_departure"]
        )

        enriched_stops.append(
            {
                "sequence": s["sequence"],
                "station_code": code,
                "station_name": meta["station_name"] if meta else s["station_name"],
                "scheduled_arrival": s["scheduled_arrival"],
                "scheduled_departure": s["scheduled_departure"],
                "halt_minutes": s["halt_minutes"],
                "no_halt_scheduled": no_halt_scheduled,
                "is_origin": is_origin,
                "is_destination": is_destination,
                "journey_day": s["journey_day"],
                "distance_km": s["distance_km"],
                "latitude": lat,
                "longitude": lon,
                "has_coordinates": has_coords,
                "is_junction": bool(meta["is_junction"]) if meta else False,
                "connectivity_status": conn_status,
                "connectivity_label": conn_label,
            }
        )

    # Topology-aware track matching (no straight-line fabrication)
    track_match = match_located_stops_to_railway_tracks(db, located_stops)
    unmatched_sections: list[dict[str, Any]] = []
    for hop_idx in track_match.get("unmatched_hop_indices", [])[:10]:
        if 0 <= hop_idx < len(located_stop_indices) - 1:
            s1 = enriched_stops[located_stop_indices[hop_idx]]
            s2 = enriched_stops[located_stop_indices[hop_idx + 1]]
            unmatched_sections.append(
                {
                    "from_code": s1.get("station_code"),
                    "from_name": s1.get("station_name"),
                    "to_code": s2.get("station_code"),
                    "to_name": s2.get("station_name"),
                    "reason": "No connected mapped railway track path found within corridor.",
                }
            )

    # Origin / Destination metadata
    origin_obj = None
    dest_obj = None
    if enriched_stops:
        first = enriched_stops[0]
        last = enriched_stops[-1]
        origin_obj = {
            "station_code": first["station_code"],
            "station_name": first["station_name"],
            "latitude": first["latitude"],
            "longitude": first["longitude"],
            "has_coordinates": first["has_coordinates"],
        }
        if total_stops > 1:
            dest_obj = {
                "station_code": last["station_code"],
                "station_name": last["station_name"],
                "latitude": last["latitude"],
                "longitude": last["longitude"],
                "has_coordinates": last["has_coordinates"],
            }
    elif catalogue is not None and catalogue.source_station_code:
        origin_obj = {
            "station_code": catalogue.source_station_code,
            "station_name": catalogue.source_station_name,
            "latitude": None,
            "longitude": None,
            "has_coordinates": False,
        }
    if dest_obj is None and catalogue is not None and catalogue.destination_station_code:
        dest_obj = {
            "station_code": catalogue.destination_station_code,
            "station_name": catalogue.destination_station_name,
            "latitude": None,
            "longitude": None,
            "has_coordinates": False,
        }

    # Distance & Duration
    total_distance_km = None
    if catalogue and catalogue.total_distance_km and catalogue.total_distance_km > 0:
        total_distance_km = round(float(catalogue.total_distance_km), 1)
    elif enriched_stops and enriched_stops[-1].get("distance_km"):
        d = enriched_stops[-1]["distance_km"]
        if d and d > 0:
            total_distance_km = round(float(d), 1)
    elif active_route and active_route.total_distance_km and active_route.total_distance_km > 0:
        total_distance_km = float(active_route.total_distance_km)

    duration_minutes, duration_label = _compute_duration_minutes(enriched_stops)

    # Completeness classification
    if total_stops == 0:
        comp_status = "UNAVAILABLE"
        comp_label = "Route stops unavailable"
        comp_summary = "Catalogue metadata exists, but no ordered station sequence is recorded."
    elif total_stops < 2 or origin_obj is None or dest_obj is None:
        comp_status = "MISSING_CRITICAL_DATA"
        comp_label = "Missing important station information"
        comp_summary = "Route lacks sufficient ordered stops or origin/destination metadata."
    elif stops_with_coords >= total_stops * 0.9 and stops_with_times >= total_stops * 0.8:
        comp_status = "COMPLETE_CATALOGUE"
        comp_label = "Complete (catalogue data)"
        comp_summary = (
            "Station sequence, timings, and coordinates are available for the route in catalogue data."
        )
    else:
        comp_status = "PARTIAL_CATALOGUE"
        comp_label = "Partially available"
        comp_summary = (
            f"{total_stops - stops_with_coords} stops lack coordinates and "
            f"{total_stops - stops_with_times} stops lack scheduled timings."
        )

    total_hops = track_match.get("total_hops", 0)
    covered_hops = track_match.get("covered_hops", 0)
    hop_coverage_pct = (
        round((covered_hops / total_hops) * 100.0, 1) if total_hops > 0 else None
    )
    station_network_coverage_pct = (
        round((network_associated_stops / total_stops) * 100.0, 1)
        if total_stops > 0
        else None
    )

    train_name = (
        catalogue.train_name
        if catalogue
        else (active_route.train.train_name if active_route and active_route.train else None)
    )
    from app.services.train_classification_service import classify_train_by_name

    cls_res = classify_train_by_name(train_name, cleaned)
    train_type = cls_res.category_name

    return {
        "basic": {
            "train_number": cleaned,
            "train_name": train_name or "Information unavailable",
            "train_type": train_type,
            "running_days": catalogue.running_days if catalogue else None,
            "data_source": data_source,
            "origin": origin_obj,
            "destination": dest_obj,
            "total_stops": total_stops,
            "total_distance_km": total_distance_km,
            "estimated_duration_minutes": duration_minutes,
            "estimated_duration_label": duration_label,
        },
        "completeness": {
            "status": comp_status,
            "label": comp_label,
            "summary": comp_summary,
            "is_officially_verified": False,
            "total_stops": total_stops,
            "stops_with_coordinates": stops_with_coords,
            "stops_with_times": stops_with_times,
            "missing_coordinate_stops": missing_coord_stops,
            "missing_time_stops": total_stops - stops_with_times,
        },
        "network": {
            "total_stops": total_stops,
            "located_stops": len(located_stops),
            "network_associated_stops": network_associated_stops,
            "verified_or_probable_stops": verified_or_probable_stops,
            "ambiguous_stops": ambiguous_stops,
            "unmatched_stops": unmatched_stops,
            "missing_coord_stops": missing_coord_stops,
            "station_network_coverage_pct": station_network_coverage_pct,
            "total_consecutive_hops": total_hops,
            "matched_hops": covered_hops,
            "unmatched_hops": max(total_hops - covered_hops, 0),
            "matched_track_segments": track_match.get("matched_segments", 0),
            "hop_coverage_pct": hop_coverage_pct,
            "components": list(components_map.values()),
            "unmatched_sections": unmatched_sections,
            "limitations": [
                "Station sequence and timings reflect imported catalogue/NTES records and are not officially verified live timetables.",
                "Proximity to mapped railway tracks does not confirm physical track connectivity.",
                "Unmatched track gaps are omitted rather than interpolated with straight lines.",
            ],
        },
        "geometry": {
            "geometry_available": track_match.get("geometry_available", False),
            "geometry_source": track_match.get("geometry_source", "UNAVAILABLE"),
            "incomplete_coverage": (
                len(located_stops) < total_stops or covered_hops < total_hops
            ),
            "geometry": track_match.get("geometry"),
        },
        "stops": enriched_stops,
    }
