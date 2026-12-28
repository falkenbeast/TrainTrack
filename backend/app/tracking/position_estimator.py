from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.models.journey import Journey, JourneyStop
from app.models.train_position import TrainPosition
from app.utils.date_utils import to_ist


def _confidence_label(score: float) -> str:
    if score >= 0.75:
        return "HIGH"
    if score >= 0.45:
        return "MEDIUM"
    if score > 0.0:
        return "LOW"
    return "NONE"


def _station_summary(stop: JourneyStop | None) -> dict[str, Any] | None:
    if stop is None:
        return None
    station = stop.station
    return {
        "station_code": station.station_code if station else stop.raw_station_code,
        "station_name": station.station_name if station else stop.raw_station_name,
        "stop_sequence": stop.stop_sequence,
        "distance_km": stop.distance_km,
    }


def _find_segment_stops(
    ordered_stops: list[JourneyStop],
    last_departed_station_id: int | None,
    upcoming_station_id: int | None,
    current_distance_km: int | None,
) -> tuple[JourneyStop | None, JourneyStop | None]:
    """
    Identify departed and upcoming JourneyStop objects in strict route sequence,
    handling repeated station visits via current_distance_km proximity.
    """
    if not ordered_stops or last_departed_station_id is None:
        return None, None

    departed_candidates = [
        stop for stop in ordered_stops if stop.station_id == last_departed_station_id
    ]
    if not departed_candidates:
        return None, None

    if len(departed_candidates) == 1 or current_distance_km is None:
        departed_stop = departed_candidates[0]
    else:
        departed_stop = min(
            departed_candidates,
            key=lambda s: abs((s.distance_km or 0) - current_distance_km),
        )

    upcoming_stop: JourneyStop | None = None
    if upcoming_station_id is not None:
        for stop in ordered_stops:
            if (
                stop.stop_sequence > departed_stop.stop_sequence
                and stop.station_id == upcoming_station_id
            ):
                upcoming_stop = stop
                break
    else:
        for stop in ordered_stops:
            if stop.stop_sequence > departed_stop.stop_sequence:
                upcoming_stop = stop
                break

    return departed_stop, upcoming_stop


def _estimate_observed_speed_kmh(
    ordered_stops: list[JourneyStop],
    departed_stop: JourneyStop,
    departed_at: datetime | None = None,
) -> float | None:
    """Estimate observed speed (km/h) from earlier stops with actual timings."""
    first_with_dep: JourneyStop | None = None
    for stop in ordered_stops:
        if stop.stop_sequence >= departed_stop.stop_sequence:
            break
        if (
            stop.actual_departure_at is not None
            and stop.distance_km is not None
        ):
            first_with_dep = stop
            break

    dep_time = (
        departed_at
        or departed_stop.actual_departure_at
        or departed_stop.actual_arrival_at
    )
    if (
        first_with_dep is None
        or dep_time is None
        or departed_stop.distance_km is None
        or first_with_dep.distance_km is None
    ):
        return None

    dist_delta = departed_stop.distance_km - first_with_dep.distance_km
    hours_delta = (dep_time - first_with_dep.actual_departure_at).total_seconds() / 3600.0
    if dist_delta <= 0 or hours_delta <= 0.1:
        return None

    speed = dist_delta / hours_delta
    return speed if 10.0 <= speed <= 180.0 else None


def _interpolate_along_route_geometry(
    db: Session,
    route_id: int,
    lon1: float,
    lat1: float,
    lon2: float,
    lat2: float,
    fraction: float,
) -> tuple[float, float] | None:
    """Interpolate along PostGIS route_geometry between two station points."""
    row = db.execute(
        text(
            "WITH geom AS (SELECT route_geometry::geometry AS g FROM routes WHERE id = :rid AND route_geometry IS NOT NULL), "
            "f1 AS (SELECT ST_LineLocatePoint(g, ST_SetSRID(ST_MakePoint(:lon1, :lat1), 4326)) AS p1, "
            "ST_LineLocatePoint(g, ST_SetSRID(ST_MakePoint(:lon2, :lat2), 4326)) AS p2, g FROM geom), "
            "pt AS (SELECT ST_LineInterpolatePoint(g, p1 + (p2 - p1) * :frac) AS p FROM f1 WHERE p2 > p1) "
            "SELECT ST_Y(p), ST_X(p) FROM pt"
        ),
        {
            "rid": route_id,
            "lon1": lon1,
            "lat1": lat1,
            "lon2": lon2,
            "lat2": lat2,
            "frac": fraction,
        },
    ).one_or_none()

    if row is None or row[0] is None or row[1] is None:
        return None
    return float(row[0]), float(row[1])


def estimate_journey_position(
    db: Session,
    journey: Journey,
    *,
    now_utc: datetime | None = None,
    stale_threshold_minutes: int | None = None,
) -> dict[str, Any]:
    """
    Estimate a train's geographical position using NTES operational updates,
    verified station coordinates, route geometry, and Asia/Kolkata context.
    """
    current_utc = now_utc or datetime.now(timezone.utc)
    _ = to_ist(current_utc)  # Ensure operational IST context is valid
    stale_limit = (
        stale_threshold_minutes
        if stale_threshold_minutes is not None
        else settings.NTES_POSITION_STALE_MINUTES
    )

    stops = db.execute(
        select(JourneyStop)
        .options(selectinload(JourneyStop.station))
        .where(JourneyStop.journey_id == journey.id)
        .order_by(JourneyStop.stop_sequence.asc())
    ).scalars().all()

    current_pos = db.execute(
        select(TrainPosition).where(
            TrainPosition.journey_id == journey.id,
            TrainPosition.is_current.is_(True),
        )
    ).scalar_one_or_none()

    source_updated_at = (
        current_pos.source_updated_at
        if current_pos and current_pos.source_updated_at is not None
        else (
            current_pos.last_departed_at
            if current_pos and current_pos.last_departed_at is not None
            else journey.last_scraped_at
        )
    )

    base_result: dict[str, Any] = {
        "journey_id": journey.id,
        "journey_date": journey.journey_date.isoformat(),
        "journey_status": journey.journey_status,
        "position_status": "POSITION_UNAVAILABLE",
        "db_position_status": None,
        "latitude": None,
        "longitude": None,
        "last_departed_station": None,
        "last_departed_station_id": None,
        "upcoming_station": None,
        "upcoming_station_id": None,
        "last_known_station_id": None,
        "last_departed_at": current_pos.last_departed_at if current_pos else None,
        "segment_progress": None,
        "source_updated_at": source_updated_at,
        "calculated_at": current_utc,
        "confidence_score": 0.0,
        "confidence_level": "NONE",
        "approximation_method": "UNAVAILABLE",
        "is_stale": False,
        "staleness": {
            "age_minutes": None,
            "threshold_minutes": stale_limit,
            "reason": None,
        },
    }

    if journey.journey_status == "YET_TO_START":
        base_result["db_position_status"] = "YET_TO_START"
        base_result["approximation_method"] = "NOT_STARTED"
        return base_result

    if journey.journey_status == "CANCELLED":
        base_result["approximation_method"] = "CANCELLED"
        return base_result

    if journey.journey_status == "COMPLETED":
        base_result["db_position_status"] = "COMPLETED"
        final_stop = stops[-1] if stops else None
        if (
            final_stop is not None
            and final_stop.station is not None
            and final_stop.station.latitude is not None
            and final_stop.station.longitude is not None
        ):
            base_result.update(
                {
                    "position_status": "CONFIRMED_AT_STATION",
                    "latitude": final_stop.station.latitude,
                    "longitude": final_stop.station.longitude,
                    "last_known_station_id": final_stop.station.id,
                    "last_departed_station": _station_summary(final_stop),
                    "segment_progress": 1.0,
                    "confidence_score": 0.95,
                    "confidence_level": "HIGH",
                    "approximation_method": "COMPLETED_AT_DESTINATION",
                }
            )
        else:
            base_result["approximation_method"] = "MISSING_STATION_COORDINATES"
        return base_result

    # Evaluate staleness from source_updated_at
    if source_updated_at is None:
        base_result["is_stale"] = True
        base_result["staleness"]["reason"] = "Missing source update timestamp."
    elif source_updated_at > current_utc:
        base_result["is_stale"] = True
        base_result["position_status"] = "POSITION_STALE"
        base_result["db_position_status"] = "STALE"
        base_result["approximation_method"] = "INVALID_FUTURE_TIMESTAMP"
        base_result["confidence_score"] = 0.0
        base_result["staleness"]["reason"] = "Source timestamp is in the future."
        return base_result
    else:
        age_minutes = round(
            (current_utc - source_updated_at).total_seconds() / 60.0,
            2,
        )
        base_result["staleness"]["age_minutes"] = age_minutes
        if age_minutes > stale_limit:
            base_result["is_stale"] = True
            base_result["staleness"]["reason"] = (
                f"Source update is {age_minutes} minutes old (threshold: {stale_limit}m)."
            )

    if current_pos is None or (
        current_pos.last_departed_station_id is None
        and current_pos.last_known_station_id is None
    ):
        # Recover from the latest valid persisted TrainPosition snapshot if available
        recovered_pos = db.execute(
            select(TrainPosition)
            .where(
                TrainPosition.journey_id == journey.id,
                (
                    TrainPosition.last_departed_station_id.is_not(None)
                    | TrainPosition.last_known_station_id.is_not(None)
                ),
            )
            .order_by(TrainPosition.id.desc())
        ).scalars().first()
        if recovered_pos is not None:
            current_pos = recovered_pos
            base_result["is_stale"] = True
            base_result["staleness"]["reason"] = (
                "Recovered from last valid persisted position; latest observation was incomplete."
            )
            if recovered_pos.source_updated_at is not None:
                base_result["source_updated_at"] = recovered_pos.source_updated_at
                age_minutes = round(
                    (current_utc - recovered_pos.source_updated_at).total_seconds() / 60.0,
                    2,
                )
                base_result["staleness"]["age_minutes"] = age_minutes
        else:
            if journey.journey_status == "RUNNING" and (
                current_pos is not None or journey.progress_percentage is not None
            ):
                base_result["approximation_method"] = "SOURCE_DATA_INCOMPLETE"
            else:
                base_result["approximation_method"] = "NO_POSITION_EVIDENCE"
            return base_result

    # Confirmed at station when last_known_station_id is set without transit departure
    if (
        current_pos.position_status == "CONFIRMED_AT_STATION"
        and current_pos.last_known_station_id is not None
    ):
        known_stop = next(
            (s for s in stops if s.station_id == current_pos.last_known_station_id),
            None,
        )
        if (
            known_stop is not None
            and known_stop.station is not None
            and known_stop.station.latitude is not None
            and known_stop.station.longitude is not None
        ):
            next_stop = next(
                (s for s in stops if s.stop_sequence > known_stop.stop_sequence),
                None,
            )
            score = 0.30 if base_result["is_stale"] else 0.90
            base_result.update(
                {
                    "position_status": (
                        "POSITION_STALE"
                        if base_result["is_stale"]
                        else "CONFIRMED_AT_STATION"
                    ),
                    "db_position_status": (
                        "STALE" if base_result["is_stale"] else "CONFIRMED_AT_STATION"
                    ),
                    "latitude": known_stop.station.latitude,
                    "longitude": known_stop.station.longitude,
                    "last_known_station_id": known_stop.station.id,
                    "last_departed_station": _station_summary(known_stop),
                    "last_departed_station_id": known_stop.station.id,
                    "upcoming_station": _station_summary(next_stop) if next_stop else None,
                    "upcoming_station_id": next_stop.station_id if next_stop else None,
                    "confidence_score": score,
                    "confidence_level": _confidence_label(score),
                    "approximation_method": "CONFIRMED_STATION_COORDINATES",
                }
            )
            return base_result

    from app.services.journey_stop_service import resolve_journey_segment

    departed_stop, upcoming_stop, seg_meta = resolve_journey_segment(
        db,
        stops,
        current_pos.last_departed_station_id,
        current_pos.upcoming_station_id,
        current_distance_km=journey.current_distance_km,
        route_id=journey.route_id,
    )
    dep_st = seg_meta.get("departed_station") or (departed_stop.station if departed_stop else None)
    up_st = seg_meta.get("upcoming_station") or (upcoming_stop.station if upcoming_stop else None)

    base_result["last_departed_station"] = (
        {
            "station_id": dep_st.id,
            "station_code": dep_st.station_code,
            "station_name": dep_st.station_name,
            "stop_sequence": departed_stop.stop_sequence,
        }
        if departed_stop and dep_st
        else _station_summary(departed_stop)
    )
    base_result["last_departed_station_id"] = (
        dep_st.id if dep_st else (departed_stop.station_id if departed_stop else current_pos.last_departed_station_id)
    )
    base_result["upcoming_station"] = (
        {
            "station_id": up_st.id,
            "station_code": up_st.station_code,
            "station_name": up_st.station_name,
            "stop_sequence": upcoming_stop.stop_sequence,
        }
        if upcoming_stop and up_st
        else _station_summary(upcoming_stop)
    )
    base_result["upcoming_station_id"] = (
        up_st.id if up_st else (upcoming_stop.station_id if upcoming_stop else current_pos.upcoming_station_id)
    )

    if seg_meta.get("coordinate_resolution_source"):
        base_result["coordinate_resolution_source"] = seg_meta["coordinate_resolution_source"]
    if (
        seg_meta.get("upcoming_resolution_source")
        and seg_meta["upcoming_resolution_source"] != "EXACT_UPCOMING_STATION_ID"
    ) or seg_meta.get("skipped_unmapped_passing_stops") or seg_meta.get("reconstructed_from_route_stop"):
        base_result["segment_resolution"] = {
            "upcoming_resolution_source": seg_meta.get("upcoming_resolution_source"),
            "skipped_unmapped_passing_stops": seg_meta.get("skipped_unmapped_passing_stops", []),
            "reconstructed_from_route_stop": seg_meta.get("reconstructed_from_route_stop", False),
        }

    failure_reason = seg_meta.get("failure_reason")
    if failure_reason or departed_stop is None or upcoming_stop is None:
        base_result["approximation_method"] = failure_reason or "MISSING_SEGMENT_STATIONS"
        if base_result["is_stale"] and source_updated_at is not None:
            base_result["position_status"] = "POSITION_STALE"
            base_result["db_position_status"] = "STALE"
        return base_result

    dep_coords = seg_meta.get("departed_coords")
    up_coords = seg_meta.get("upcoming_coords")
    if not dep_coords or not up_coords:
        base_result["approximation_method"] = "MISSING_STATION_COORDINATES"
        if base_result["is_stale"] and source_updated_at is not None:
            base_result["position_status"] = "POSITION_STALE"
            base_result["db_position_status"] = "STALE"
        return base_result

    dep_lat, dep_lon = dep_coords
    up_lat, up_lon = up_coords

    departed_at = (
        current_pos.last_departed_at
        or departed_stop.actual_departure_at
        or departed_stop.scheduled_departure_at
    )
    if departed_at is None:
        base_result["approximation_method"] = "MISSING_DEPARTURE_TIMESTAMP"
        return base_result

    # Priority 1: Actual / scheduled operational timing evidence
    fraction: float | None = None
    used_distance_fallback = False
    eta_quality_bonus = 0.0

    candidate_arrival = upcoming_stop.actual_arrival_at
    if candidate_arrival is not None and candidate_arrival > departed_at:
        eta_quality_bonus = 0.20
    else:
        candidate_arrival = None

    if candidate_arrival is None and upcoming_stop.scheduled_arrival_at is not None:
        delay_mins = (
            departed_stop.departure_delay_minutes
            or journey.overall_delay_minutes
            or 0
        )
        sched_eta = upcoming_stop.scheduled_arrival_at + timedelta(minutes=delay_mins)
        if sched_eta > departed_at:
            candidate_arrival = sched_eta
            eta_quality_bonus = 0.10

    if candidate_arrival is not None:
        total_seconds = (candidate_arrival - departed_at).total_seconds()
        elapsed_seconds = (current_utc - departed_at).total_seconds()
        fraction = max(0.0, min(1.0, elapsed_seconds / total_seconds))

    # Priority 2: Reliable segment-distance evidence
    if (
        fraction is None
        and departed_stop.distance_km is not None
        and upcoming_stop.distance_km is not None
        and upcoming_stop.distance_km > departed_stop.distance_km
        and journey.current_distance_km is not None
        and departed_stop.distance_km
        <= journey.current_distance_km
        <= upcoming_stop.distance_km
    ):
        seg_len = upcoming_stop.distance_km - departed_stop.distance_km
        fraction = max(
            0.0,
            min(1.0, (journey.current_distance_km - departed_stop.distance_km) / seg_len),
        )
        used_distance_fallback = True

    # Priority 3: Historical running-speed evidence
    if (
        fraction is None
        and departed_stop.distance_km is not None
        and upcoming_stop.distance_km is not None
    ):
        seg_dist = upcoming_stop.distance_km - departed_stop.distance_km
        speed_kmh = _estimate_observed_speed_kmh(stops, departed_stop, departed_at=departed_at)
        if seg_dist > 0 and speed_kmh is not None:
            speed_eta = departed_at + timedelta(hours=seg_dist / speed_kmh)
            total_seconds = (speed_eta - departed_at).total_seconds()
            elapsed_seconds = (current_utc - departed_at).total_seconds()
            fraction = max(0.0, min(1.0, elapsed_seconds / total_seconds))
            eta_quality_bonus = 0.10

    # Priority 4: No defensible evidence
    if fraction is None:
        missing_segment_dist = (
            departed_stop.distance_km is None
            or upcoming_stop.distance_km is None
            or upcoming_stop.distance_km <= departed_stop.distance_km
        )
        base_result["approximation_method"] = (
            "INSUFFICIENT_DISTANCE_EVIDENCE"
            if missing_segment_dist
            else "INSUFFICIENT_TIMING_EVIDENCE"
        )
        return base_result

    lat: float | None = None
    lon: float | None = None
    method = (
        "SEGMENT_DISTANCE_APPROXIMATION"
        if used_distance_fallback
        else "STATION_TO_STATION_APPROXIMATION"
    )

    if journey.route_id is not None:
        geom_pt = _interpolate_along_route_geometry(
            db,
            journey.route_id,
            dep_lon,
            dep_lat,
            up_lon,
            up_lat,
            fraction,
        )
        if geom_pt is not None:
            lat, lon = geom_pt
            method = (
                "ROUTE_GEOMETRY_DISTANCE_APPROXIMATION"
                if used_distance_fallback
                else "ROUTE_GEOMETRY_INTERPOLATION"
            )

    if lat is None or lon is None:
        lat = dep_lat + (up_lat - dep_lat) * fraction
        lon = dep_lon + (up_lon - dep_lon) * fraction
        method = (
            "SEGMENT_DISTANCE_APPROXIMATION"
            if used_distance_fallback
            else "STATION_TO_STATION_APPROXIMATION"
        )

    # Confidence calculation
    age_mins = base_result["staleness"]["age_minutes"]
    if base_result["is_stale"] or age_mins is None:
        freshness_score = 0.0
    elif age_mins <= 10.0:
        freshness_score = 0.30
    elif age_mins <= 20.0:
        freshness_score = 0.20
    else:
        freshness_score = 0.10

    has_valid_dist = (
        departed_stop.distance_km is not None
        and upcoming_stop.distance_km is not None
        and upcoming_stop.distance_km > departed_stop.distance_km
    )
    score = (
        freshness_score
        + (0.25 if current_pos.last_departed_at is not None else 0.10)
        + eta_quality_bonus
        + (0.15 if has_valid_dist else 0.05)
        + (0.10 if method == "ROUTE_GEOMETRY_INTERPOLATION" else 0.0)
    )
    if base_result["is_stale"]:
        score = min(score, 0.35)
    score = round(min(1.0, max(0.0, score)), 2)

    pos_status = (
        "POSITION_STALE" if base_result["is_stale"] else "ESTIMATED_IN_TRANSIT"
    )
    db_status = "STALE" if base_result["is_stale"] else "ESTIMATED_IN_TRANSIT"

    base_result.update(
        {
            "position_status": pos_status,
            "db_position_status": db_status,
            "latitude": round(lat, 6),
            "longitude": round(lon, 6),
            "segment_progress": round(fraction, 4),
            "confidence_score": score,
            "confidence_level": _confidence_label(score),
            "approximation_method": method,
        }
    )
    return base_result
