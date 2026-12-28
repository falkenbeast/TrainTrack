"""
Centralized journey-stop resolution and active-journey integrity auditing.

Ensures reliable identification of:
1. The last departed JourneyStop.
2. The next valid JourneyStop in strict route sequence.
3. Associated Station records (reconstructing from RouteStop only when verified).
4. Verified station coordinates via station_geolocation_service.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.journey import Journey, JourneyStop
from app.models.route import RouteStop
from app.models.station import Station
from app.models.train_position import TrainPosition
from app.services.station_geolocation_service import resolve_station_coordinates
from app.utils.ntes_normalizer import normalize_station_name


def _ordered_stops_key(stop: JourneyStop) -> tuple[int, int]:
    return (stop.stop_sequence if stop.stop_sequence is not None else 0, stop.id or 0)


def _match_departed_stop(
    ordered_stops: list[JourneyStop],
    last_departed_station_id: int | None,
    current_distance_km: int | None,
) -> JourneyStop | None:
    if not ordered_stops or last_departed_station_id is None:
        return None

    candidates = [s for s in ordered_stops if s.station_id == last_departed_station_id]
    if not candidates:
        return None

    if len(candidates) == 1 or current_distance_km is None:
        return candidates[0]

    return min(
        candidates,
        key=lambda s: abs((s.distance_km or 0) - current_distance_km),
    )


def _try_reconstruct_station_from_route(
    db: Session,
    route_id: int | None,
    stop: JourneyStop,
) -> Station | None:
    """Reconstruct a missing stop.station strictly from the linked RouteStop if present."""
    if stop.station is not None:
        return stop.station
    if route_id is None or stop.stop_sequence is None:
        return None

    rs = db.execute(
        select(RouteStop)
        .options(selectinload(RouteStop.station))
        .where(
            RouteStop.route_id == route_id,
            RouteStop.stop_sequence == stop.stop_sequence,
        )
    ).scalars().first()
    if rs is not None and rs.station is not None:
        return rs.station
    return None


def resolve_journey_segment(
    db: Session,
    ordered_stops: list[JourneyStop],
    last_departed_station_id: int | None,
    upcoming_station_id: int | None,
    *,
    current_distance_km: int | None = None,
    route_id: int | None = None,
) -> tuple[JourneyStop | None, JourneyStop | None, dict[str, Any]]:
    """
    Resolve the active (departed_stop, upcoming_stop) pair and metadata.

    Handles:
    - Missing upcoming_station_id (null in TrainPosition)
    - Inconsistent upcoming_station_id (e.g., NTES 'HALT' parsed instead of 'RIBP')
    - Duplicate stop sequences (deterministic ordering by (stop_sequence, id))
    - Missing station foreign keys (reconstructs from RouteStop if verified, else flags)
    - Unmapped non-stopping passing points (advances past non-stopping halts without
      coordinates to the next valid ordered stop with verified coordinates)
    """
    meta: dict[str, Any] = {
        "upcoming_resolution_source": None,
        "skipped_unmapped_passing_stops": [],
        "reconstructed_from_route_stop": False,
        "departed_station": None,
        "upcoming_station": None,
        "departed_coords": None,
        "upcoming_coords": None,
        "coordinate_resolution_source": {},
        "failure_reason": None,
    }

    sorted_stops = sorted(ordered_stops, key=_ordered_stops_key)
    departed_stop = _match_departed_stop(
        sorted_stops,
        last_departed_station_id,
        current_distance_km,
    )
    if departed_stop is None:
        meta["failure_reason"] = "MISSING_SEGMENT_STATIONS"
        return None, None, meta

    dep_station = _try_reconstruct_station_from_route(db, route_id, departed_stop)
    if dep_station is not None and departed_stop.station is None:
        meta["reconstructed_from_route_stop"] = True
    meta["departed_station"] = dep_station

    after_departed = [
        s for s in sorted_stops if _ordered_stops_key(s) > _ordered_stops_key(departed_stop)
    ]
    if not after_departed:
        meta["failure_reason"] = "MISSING_SEGMENT_STATIONS"
        return departed_stop, None, meta

    # Locate initial candidate upcoming stop
    candidate_idx: int | None = None
    if upcoming_station_id is not None:
        for idx, stop in enumerate(after_departed):
            if stop.station_id == upcoming_station_id:
                candidate_idx = idx
                meta["upcoming_resolution_source"] = "EXACT_UPCOMING_STATION_ID"
                break

        # If upcoming_station_id doesn't match any stop (e.g. 'HALT' vs 'RIBP'),
        # try matching by normalized station name before falling back to next ordered stop.
        if candidate_idx is None:
            up_ref = db.get(Station, upcoming_station_id)
            up_ref_name = normalize_station_name(up_ref.station_name) if up_ref else None
            if up_ref_name and up_ref_name != "UNKNOWN":
                for idx, stop in enumerate(after_departed):
                    st = _try_reconstruct_station_from_route(db, route_id, stop)
                    st_name = normalize_station_name(st.station_name) if st else None
                    if st_name and (up_ref_name in st_name or st_name in up_ref_name):
                        candidate_idx = idx
                        meta["upcoming_resolution_source"] = "NAME_RECONCILED_FALLBACK"
                        break

    if candidate_idx is None:
        candidate_idx = 0
        meta["upcoming_resolution_source"] = (
            "ORDERED_STOP_FALLBACK"
            if upcoming_station_id is None
            else "ORDERED_STOP_MISMATCH_FALLBACK"
        )

    # Validate departed station record & coordinates
    if dep_station is None:
        meta["failure_reason"] = "MISSING_STATION_RECORD"
        return departed_stop, after_departed[candidate_idx], meta

    dep_res = resolve_station_coordinates(db, dep_station)
    if dep_res["status"] == "AMBIGUOUS":
        meta["failure_reason"] = "AMBIGUOUS_STATION_MATCH"
        return departed_stop, after_departed[candidate_idx], meta
    if dep_res["status"] != "RESOLVED":
        meta["failure_reason"] = "MISSING_STATION_COORDINATES"
        return departed_stop, after_departed[candidate_idx], meta

    meta["departed_coords"] = (dep_res["latitude"], dep_res["longitude"])
    if dep_res.get("source") and dep_res["source"] != "STATION_MASTER":
        meta["coordinate_resolution_source"]["departed"] = dep_res["source"]

    # Validate upcoming stop, advancing past unmapped non-stopping passing points only
    chosen_upcoming: JourneyStop | None = None
    chosen_up_station: Station | None = None
    chosen_up_coords: tuple[float, float] | None = None

    for stop in after_departed[candidate_idx:]:
        up_station = _try_reconstruct_station_from_route(db, route_id, stop)
        if up_station is not None and stop.station is None:
            meta["reconstructed_from_route_stop"] = True

        if up_station is None:
            if not stop.is_stopping:
                meta["skipped_unmapped_passing_stops"].append(
                    {"stop_sequence": stop.stop_sequence, "station_code": None, "reason": "MISSING_STATION_RECORD"}
                )
                continue
            chosen_upcoming = stop
            meta["failure_reason"] = "MISSING_STATION_RECORD"
            break

        up_res = resolve_station_coordinates(db, up_station)
        if up_res["status"] == "RESOLVED":
            chosen_upcoming = stop
            chosen_up_station = up_station
            chosen_up_coords = (up_res["latitude"], up_res["longitude"])
            if up_res.get("source") and up_res["source"] != "STATION_MASTER":
                meta["coordinate_resolution_source"]["upcoming"] = up_res["source"]
            break

        if not stop.is_stopping:
            meta["skipped_unmapped_passing_stops"].append(
                {
                    "stop_sequence": stop.stop_sequence,
                    "station_code": up_station.station_code,
                    "reason": "AMBIGUOUS_STATION_MATCH" if up_res["status"] == "AMBIGUOUS" else "MISSING_STATION_COORDINATES",
                }
            )
            continue

        chosen_upcoming = stop
        chosen_up_station = up_station
        meta["failure_reason"] = (
            "AMBIGUOUS_STATION_MATCH"
            if up_res["status"] == "AMBIGUOUS"
            else "MISSING_STATION_COORDINATES"
        )
        break

    if chosen_upcoming is None:
        # All remaining stops were unmapped non-stopping passing points; report the first one
        fallback_stop = after_departed[candidate_idx]
        fallback_st = _try_reconstruct_station_from_route(db, route_id, fallback_stop)
        meta["upcoming_station"] = fallback_st
        meta["failure_reason"] = (
            "MISSING_STATION_RECORD" if fallback_st is None else "MISSING_STATION_COORDINATES"
        )
        return departed_stop, fallback_stop, meta

    meta["upcoming_station"] = chosen_up_station
    meta["upcoming_coords"] = chosen_up_coords
    return departed_stop, chosen_upcoming, meta


def audit_active_journeys(db: Session) -> dict[str, Any]:
    """
    Audit all active (RUNNING and YET_TO_START) journeys for stop,
    sequence, station FK, next-stop, and coordinate integrity.
    """
    journeys = db.execute(
        select(Journey)
        .options(selectinload(Journey.train))
        .where(Journey.journey_status.in_(["RUNNING", "YET_TO_START"]))
        .order_by(Journey.id)
    ).scalars().all()

    journeys_without_stops: list[dict[str, Any]] = []
    stops_missing_station_ref: list[dict[str, Any]] = []
    duplicate_or_invalid_sequences: list[dict[str, Any]] = []
    missing_next_stop_relationships: list[dict[str, Any]] = []
    stops_with_unresolved_coordinates: list[dict[str, Any]] = []

    for j in journeys:
        train_num = j.train.train_number if j.train else None
        stops = db.execute(
            select(JourneyStop)
            .options(selectinload(JourneyStop.station))
            .where(JourneyStop.journey_id == j.id)
            .order_by(JourneyStop.stop_sequence.asc(), JourneyStop.id.asc())
        ).scalars().all()

        if not stops:
            journeys_without_stops.append(
                {
                    "journey_id": j.id,
                    "train_number": train_num,
                    "journey_date": str(j.journey_date),
                    "journey_status": j.journey_status,
                }
            )
            continue

        seq_counts = Counter(s.stop_sequence for s in stops)
        dups = [seq for seq, cnt in seq_counts.items() if seq is not None and cnt > 1]
        invalid = [s.stop_sequence for s in stops if s.stop_sequence is None or s.stop_sequence < 1]
        if dups or invalid:
            duplicate_or_invalid_sequences.append(
                {
                    "journey_id": j.id,
                    "train_number": train_num,
                    "duplicate_sequences": dups,
                    "invalid_sequences": invalid,
                }
            )

        for s in stops:
            if s.station_id is None or s.station is None:
                stops_missing_station_ref.append(
                    {
                        "journey_id": j.id,
                        "train_number": train_num,
                        "stop_id": s.id,
                        "stop_sequence": s.stop_sequence,
                    }
                )
            elif s.station.latitude is None or s.station.longitude is None:
                stops_with_unresolved_coordinates.append(
                    {
                        "journey_id": j.id,
                        "train_number": train_num,
                        "stop_sequence": s.stop_sequence,
                        "station_code": s.station.station_code,
                        "station_name": s.station.station_name,
                        "is_stopping": s.is_stopping,
                    }
                )

        pos = db.execute(
            select(TrainPosition).where(
                TrainPosition.journey_id == j.id,
                TrainPosition.is_current.is_(True),
            )
        ).scalar_one_or_none()
        if pos and j.journey_status == "RUNNING" and pos.last_departed_station_id is not None:
            stop_station_ids = {s.station_id for s in stops if s.station_id is not None}
            if pos.last_departed_station_id not in stop_station_ids:
                missing_next_stop_relationships.append(
                    {
                        "journey_id": j.id,
                        "train_number": train_num,
                        "issue": "LAST_DEPARTED_NOT_IN_STOPS",
                        "station_id": pos.last_departed_station_id,
                    }
                )
            if pos.upcoming_station_id is None:
                missing_next_stop_relationships.append(
                    {
                        "journey_id": j.id,
                        "train_number": train_num,
                        "issue": "UPCOMING_STATION_NULL",
                    }
                )
            elif pos.upcoming_station_id not in stop_station_ids:
                up_st = db.get(Station, pos.upcoming_station_id)
                missing_next_stop_relationships.append(
                    {
                        "journey_id": j.id,
                        "train_number": train_num,
                        "issue": "UPCOMING_STATION_NOT_IN_STOPS",
                        "upcoming_station_id": pos.upcoming_station_id,
                        "upcoming_station_code": up_st.station_code if up_st else None,
                    }
                )

    return {
        "active_journeys_checked": len(journeys),
        "journeys_without_stops_count": len(journeys_without_stops),
        "journeys_without_stops": journeys_without_stops,
        "stops_missing_station_ref_count": len(stops_missing_station_ref),
        "stops_missing_station_ref": stops_missing_station_ref,
        "duplicate_or_invalid_sequences_count": len(duplicate_or_invalid_sequences),
        "duplicate_or_invalid_sequences": duplicate_or_invalid_sequences,
        "missing_next_stop_relationships_count": len(missing_next_stop_relationships),
        "missing_next_stop_relationships": missing_next_stop_relationships,
        "stops_with_unresolved_coordinates_count": len(stops_with_unresolved_coordinates),
        "stops_with_unresolved_coordinates": stops_with_unresolved_coordinates,
    }
