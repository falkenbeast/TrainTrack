from datetime import datetime, timezone
from typing import Any

from geoalchemy2.elements import WKTElement
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.journey import Journey
from app.models.station import Station
from app.models.train_position import TrainPosition
from app.services.station_service import resolve_or_upsert_station


def record_ntes_position(
    db: Session,
    journey: Journey,
    normalized_payload: dict[str, Any],
    station_map_by_code: dict[str, Station],
) -> TrainPosition | None:
    """
    Persist NTES position information when supported by source data.

    Does not fabricate coordinates and does not classify a departed station
    as the train's current physical location without confirmation.
    """
    current_pos = normalized_payload.get("current_position")
    upcoming = normalized_payload.get("upcoming_station")
    status = normalized_payload["journey_status"]
    retrieved_at = normalized_payload.get("retrieved_at") or datetime.now(timezone.utc)

    last_departed_station: Station | None = None
    if isinstance(current_pos, dict) and current_pos.get("station_code"):
        code = current_pos["station_code"]
        last_departed_station = station_map_by_code.get(code) or resolve_or_upsert_station(
            db,
            station_code=code,
            station_name=current_pos.get("station_name"),
        )

    upcoming_station: Station | None = None
    if isinstance(upcoming, dict) and upcoming.get("station_code"):
        code = upcoming["station_code"]
        upcoming_station = station_map_by_code.get(code) or resolve_or_upsert_station(
            db,
            station_code=code,
            station_name=upcoming.get("station_name"),
        )

    last_known_station: Station | None = None
    position_status: str | None = None

    if status == "COMPLETED":
        position_status = "COMPLETED"
        stations = normalized_payload.get("stations") or []
        for st in reversed(stations):
            code = st.get("station_code")
            if code and code in station_map_by_code:
                last_known_station = station_map_by_code[code]
                break
    elif status == "YET_TO_START":
        position_status = "YET_TO_START"
    elif (
        isinstance(current_pos, dict)
        and current_pos.get("position_type") == "ARRIVED_AT_STATION"
        and last_departed_station is not None
    ):
        position_status = "CONFIRMED_AT_STATION"
        last_known_station = last_departed_station
    elif last_departed_station is not None or (
        isinstance(current_pos, dict) and current_pos.get("last_departed_at") is not None
    ):
        position_status = "ESTIMATED_IN_TRANSIT"
    else:
        return None

    last_known_id = last_known_station.id if last_known_station else None
    last_departed_id = last_departed_station.id if last_departed_station else None
    upcoming_id = upcoming_station.id if upcoming_station else None
    last_departed_at = (
        current_pos.get("last_departed_at")
        if isinstance(current_pos, dict)
        else None
    )
    source_updated_at = (
        current_pos.get("source_updated_at")
        if isinstance(current_pos, dict)
        else None
    )
    if source_updated_at is None and position_status == "CONFIRMED_AT_STATION":
        source_updated_at = last_departed_at

    existing_current = db.execute(
        select(TrainPosition).where(
            TrainPosition.journey_id == journey.id,
            TrainPosition.is_current.is_(True),
        )
    ).scalar_one_or_none()

    if existing_current is not None:
        # Never allow an older observation to replace a newer observation
        if (
            existing_current.source_updated_at is not None
            and source_updated_at is not None
            and source_updated_at < existing_current.source_updated_at
        ):
            return existing_current

        # Never erase a valid existing position with an incomplete RUNNING observation
        if (
            status == "RUNNING"
            and last_known_id is None
            and last_departed_id is None
            and (
                existing_current.last_known_station_id is not None
                or existing_current.last_departed_station_id is not None
            )
        ):
            return existing_current

        # Preserve upcoming_station_id if still at the same last_departed_station and new scrape omitted upcoming
        if (
            upcoming_id is None
            and last_departed_id is not None
            and last_departed_id == existing_current.last_departed_station_id
            and existing_current.upcoming_station_id is not None
        ):
            upcoming_id = existing_current.upcoming_station_id

    if existing_current is not None and (
        existing_current.position_status in (position_status, "STALE")
        and existing_current.last_known_station_id == last_known_id
        and existing_current.last_departed_station_id == last_departed_id
        and existing_current.upcoming_station_id == upcoming_id
        and existing_current.last_departed_at == last_departed_at
        and existing_current.source_updated_at == source_updated_at
    ):
        return existing_current

    db.execute(
        update(TrainPosition)
        .where(
            TrainPosition.journey_id == journey.id,
            TrainPosition.is_current.is_(True),
        )
        .values(is_current=False)
    )
    db.flush()

    position = TrainPosition(
        journey_id=journey.id,
        position_status=position_status,
        confidence_score=None,
        estimated_latitude=None,
        estimated_longitude=None,
        location=None,
        last_known_station_id=last_known_id,
        last_departed_station_id=last_departed_id,
        upcoming_station_id=upcoming_id,
        last_departed_at=last_departed_at,
        source_updated_at=source_updated_at,
        estimated_at=retrieved_at,
        is_current=True,
    )
    db.add(position)
    db.flush()
    return position


def persist_estimated_position(
    db: Session,
    journey: Journey,
    estimate: dict[str, Any],
) -> TrainPosition | None:
    """
    Persist a calculated position estimate without overwriting valid
    existing coordinates with NULL or creating duplicate snapshots.
    """
    db_status = estimate.get("db_position_status")
    if db_status is None:
        return None

    lat = estimate.get("latitude")
    lon = estimate.get("longitude")
    last_known_id = estimate.get("last_known_station_id")
    last_departed_id = estimate.get("last_departed_station_id")
    upcoming_id = estimate.get("upcoming_station_id")
    last_departed_at = estimate.get("last_departed_at")
    source_updated_at = estimate.get("source_updated_at")
    confidence_score = estimate.get("confidence_score")
    estimated_at = estimate.get("calculated_at") or datetime.now(timezone.utc)

    existing_current = db.execute(
        select(TrainPosition).where(
            TrainPosition.journey_id == journey.id,
            TrainPosition.is_current.is_(True),
        )
    ).scalar_one_or_none()

    # Never overwrite valid coordinates with NULL
    if (
        lat is None
        and lon is None
        and existing_current is not None
        and existing_current.estimated_latitude is not None
        and existing_current.estimated_longitude is not None
    ):
        lat = existing_current.estimated_latitude
        lon = existing_current.estimated_longitude

    if existing_current is not None and (
        existing_current.position_status == db_status
        and existing_current.estimated_latitude == lat
        and existing_current.estimated_longitude == lon
        and existing_current.last_known_station_id == last_known_id
        and existing_current.last_departed_station_id == last_departed_id
        and existing_current.upcoming_station_id == upcoming_id
        and existing_current.source_updated_at == source_updated_at
    ):
        return existing_current

    location_wkt = (
        WKTElement(f"POINT({lon} {lat})", srid=4326)
        if lat is not None and lon is not None
        else None
    )

    db.execute(
        update(TrainPosition)
        .where(
            TrainPosition.journey_id == journey.id,
            TrainPosition.is_current.is_(True),
        )
        .values(is_current=False)
    )
    db.flush()

    pos = TrainPosition(
        journey_id=journey.id,
        position_status=db_status,
        confidence_score=confidence_score,
        estimated_latitude=lat,
        estimated_longitude=lon,
        location=location_wkt,
        last_known_station_id=last_known_id,
        last_departed_station_id=last_departed_id,
        upcoming_station_id=upcoming_id,
        last_departed_at=last_departed_at,
        source_updated_at=source_updated_at,
        estimated_at=estimated_at,
        is_current=True,
    )
    db.add(pos)
    db.flush()
    return pos
