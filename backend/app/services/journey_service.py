from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.journey import Journey, JourneyStop
from app.models.route import Route
from app.models.station import Station
from app.models.train import Train


def get_fresh_running_journey_date(
    db: Session,
    train_number: str,
    *,
    now_utc: datetime | None = None,
) -> dict[str, Any] | None:
    """Return an explicitly tracked, recently scraped running journey date."""
    cleaned = (train_number or "").strip()
    if not cleaned:
        return None

    journey = db.execute(
        select(Journey)
        .join(Train, Journey.train_id == Train.id)
        .where(
            Train.train_number == cleaned,
            Train.is_active.is_(True),
            func.upper(Journey.journey_status) == "RUNNING",
        )
        .order_by(Journey.journey_date.desc())
        .limit(1)
    ).scalar_one_or_none()
    if journey is None or journey.last_scraped_at is None:
        return None

    now = now_utc or datetime.now(timezone.utc)
    scraped_at = journey.last_scraped_at
    if scraped_at.tzinfo is None:
        scraped_at = scraped_at.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    age_seconds = (now - scraped_at).total_seconds()
    max_age_seconds = max(int(settings.LIVE_MAP_FRESH_MINUTES), 1) * 60
    if age_seconds < -60 or age_seconds > max_age_seconds:
        return None

    return {
        "train_number": cleaned,
        "journey_date": journey.journey_date.isoformat(),
        "journey_status": "RUNNING",
        "last_scraped_at": scraped_at.isoformat(),
    }


def get_journey_by_train_and_date(
    db: Session,
    train_id: int,
    journey_date: date,
) -> Journey | None:
    """Fetch an existing Journey by (train_id, journey_date)."""
    stmt = select(Journey).where(
        Journey.train_id == train_id,
        Journey.journey_date == journey_date,
    )
    return db.execute(stmt).scalar_one_or_none()


def _extract_journey_endpoints(
    normalized_stations: list[dict[str, Any]],
) -> dict[str, Any]:
    if not normalized_stations:
        return {
            "scheduled_first_departure_at": None,
            "actual_first_departure_at": None,
            "scheduled_final_arrival_at": None,
            "actual_final_arrival_at": None,
            "overall_delay_minutes": None,
        }

    first_stop = normalized_stations[0]
    last_stop = normalized_stations[-1]

    overall_delay = last_stop["arrival"]["delay_minutes"]
    if overall_delay is None:
        for stop in reversed(normalized_stations):
            for candidate in (
                stop["arrival"]["delay_minutes"],
                stop["departure"]["delay_minutes"],
            ):
                if candidate is not None:
                    overall_delay = candidate
                    break
            if overall_delay is not None:
                break

    first_dep = first_stop["departure"]
    last_arr = last_stop["arrival"]

    return {
        "scheduled_first_departure_at": first_dep["scheduled_at"],
        "actual_first_departure_at": (
            first_dep["actual_at"] if not first_dep.get("is_dynamic") else None
        ),
        "scheduled_final_arrival_at": last_arr["scheduled_at"],
        "actual_final_arrival_at": (
            last_arr["actual_at"] if not last_arr.get("is_dynamic") else None
        ),
        "overall_delay_minutes": overall_delay,
    }


def upsert_journey(
    db: Session,
    train: Train,
    route: Route | None,
    normalized_payload: dict[str, Any],
) -> Journey:
    """
    Create or idempotently update a Journey keyed by (train_id, journey_date),
    preserving valid historical fields when later scrapes omit them.
    """
    j_date = normalized_payload["journey_date"]
    status = normalized_payload["journey_status"]
    endpoints = _extract_journey_endpoints(normalized_payload["stations"])
    retrieved_at = normalized_payload.get("retrieved_at")

    journey = get_journey_by_train_and_date(db, train.id, j_date)
    if journey is None:
        completed_at = (
            (retrieved_at or datetime.now(timezone.utc))
            if status == "COMPLETED"
            else None
        )
        journey = Journey(
            train_id=train.id,
            route_id=route.id if route is not None else None,
            journey_date=j_date,
            journey_status=status,
            progress_percentage=normalized_payload.get("progress_percentage"),
            total_distance_km=normalized_payload.get("total_distance_km"),
            current_distance_km=normalized_payload.get("current_distance_km"),
            scheduled_first_departure_at=endpoints["scheduled_first_departure_at"],
            actual_first_departure_at=endpoints["actual_first_departure_at"],
            scheduled_final_arrival_at=endpoints["scheduled_final_arrival_at"],
            actual_final_arrival_at=endpoints["actual_final_arrival_at"],
            overall_delay_minutes=endpoints["overall_delay_minutes"],
            source_website=normalized_payload.get("source_website"),
            last_scraped_at=retrieved_at,
            completed_at=completed_at,
        )
        db.add(journey)
        db.flush()
        return journey

    if route is not None:
        journey.route_id = route.id

    # Preserve COMPLETED status if a later scrape returns only generic DATA_AVAILABLE
    if not (journey.journey_status == "COMPLETED" and status == "DATA_AVAILABLE"):
        journey.journey_status = status

    if status == "COMPLETED" and journey.completed_at is None:
        journey.completed_at = retrieved_at or datetime.now(timezone.utc)

    last_stop_delay = (
        normalized_payload["stations"][-1]["arrival"]["delay_minutes"]
        if normalized_payload["stations"]
        else None
    )

    for attr, value in (
        ("progress_percentage", normalized_payload.get("progress_percentage")),
        ("total_distance_km", normalized_payload.get("total_distance_km")),
        ("current_distance_km", normalized_payload.get("current_distance_km")),
        ("scheduled_first_departure_at", endpoints["scheduled_first_departure_at"]),
        ("actual_first_departure_at", endpoints["actual_first_departure_at"]),
        ("scheduled_final_arrival_at", endpoints["scheduled_final_arrival_at"]),
        ("actual_final_arrival_at", endpoints["actual_final_arrival_at"]),
        ("source_website", normalized_payload.get("source_website")),
        ("last_scraped_at", retrieved_at),
    ):
        if value is not None:
            setattr(journey, attr, value)

    if last_stop_delay is not None:
        journey.overall_delay_minutes = last_stop_delay
    elif journey.overall_delay_minutes is None and endpoints["overall_delay_minutes"] is not None:
        journey.overall_delay_minutes = endpoints["overall_delay_minutes"]

    db.flush()
    return journey


def upsert_journey_stops(
    db: Session,
    journey: Journey,
    normalized_stations: list[dict[str, Any]],
    station_map: dict[int, Station],
) -> list[JourneyStop]:
    """
    Upsert JourneyStop records keyed by (journey_id, stop_sequence), preserving
    repeated station visits and protecting valid historical timings from nulls.
    """
    existing_stmt = select(JourneyStop).where(JourneyStop.journey_id == journey.id)
    existing_by_seq = {
        stop.stop_sequence: stop
        for stop in db.execute(existing_stmt).scalars().all()
    }

    result: list[JourneyStop] = []
    for st in normalized_stations:
        seq = st["stop_sequence"]
        station = station_map.get(seq)
        arr = st["arrival"]
        dep = st["departure"]

        existing = existing_by_seq.get(seq)
        if existing is None:
            stop = JourneyStop(
                journey_id=journey.id,
                station_id=station.id if station is not None else None,
                raw_station_name=st["raw_station_name"],
                raw_station_code=st["raw_station_code"],
                stop_sequence=seq,
                is_stopping=st["is_stopping"],
                platform=st["platform"],
                distance_km=st["distance_km"],
                scheduled_arrival_at=arr["scheduled_at"],
                actual_arrival_at=arr["actual_at"],
                arrival_is_dynamic=arr["is_dynamic"],
                arrival_delay_minutes=arr["delay_minutes"],
                scheduled_departure_at=dep["scheduled_at"],
                actual_departure_at=dep["actual_at"],
                departure_is_dynamic=dep["is_dynamic"],
                departure_delay_minutes=dep["delay_minutes"],
            )
            db.add(stop)
            result.append(stop)
            continue

        if station is not None:
            existing.station_id = station.id
        if st["raw_station_name"]:
            existing.raw_station_name = st["raw_station_name"]
        if st["raw_station_code"] is not None:
            existing.raw_station_code = st["raw_station_code"]

        existing.is_stopping = st["is_stopping"]

        for attr, value in (
            ("platform", st["platform"]),
            ("distance_km", st["distance_km"]),
            ("scheduled_arrival_at", arr["scheduled_at"]),
            ("actual_arrival_at", arr["actual_at"]),
            ("arrival_delay_minutes", arr["delay_minutes"]),
            ("scheduled_departure_at", dep["scheduled_at"]),
            ("actual_departure_at", dep["actual_at"]),
            ("departure_delay_minutes", dep["delay_minutes"]),
        ):
            if value is not None:
                setattr(existing, attr, value)

        if arr["actual_at"] is not None or arr["scheduled_at"] is not None:
            existing.arrival_is_dynamic = arr["is_dynamic"]
        if dep["actual_at"] is not None or dep["scheduled_at"] is not None:
            existing.departure_is_dynamic = dep["is_dynamic"]

        result.append(existing)

    db.flush()
    return result
