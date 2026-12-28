from datetime import date, datetime
import re
from typing import Any

from app.utils.date_utils import (
    parse_delay_minutes,
    parse_journey_date,
    parse_ntes_full_datetime,
    parse_ntes_iso_datetime,
    parse_ntes_time_dict,
    resolve_ntes_day_month_datetime,
    to_utc,
)


VALID_JOURNEY_STATUSES = {
    "YET_TO_START",
    "RUNNING",
    "COMPLETED",
    "CANCELLED",
    "DATA_AVAILABLE",
}


def normalize_whitespace(value: str | None) -> str | None:
    """Collapse internal whitespace and trim leading/trailing spaces."""
    if not isinstance(value, str):
        return None
    cleaned = re.sub(r"\s+", " ", value).strip()
    return cleaned or None


def normalize_train_number(value: str | int | None) -> str | None:
    """Normalize a train number string without altering valid digits."""
    if value is None or isinstance(value, bool):
        return None
    cleaned = re.sub(r"\s+", "", str(value)).strip()
    return cleaned or None


def normalize_train_name(value: str | None) -> str | None:
    """Normalize a train name by collapsing whitespace."""
    return normalize_whitespace(value)


def normalize_station_code(value: str | None) -> str | None:
    """
    Normalize an NTES station code (uppercase, alphanumeric).
    Returns None for missing/blank codes without fabricating values.
    """
    if not isinstance(value, str):
        return None
    cleaned = re.sub(r"[^A-Za-z0-9]", "", value).upper()
    return cleaned or None


def normalize_station_name(value: str | None) -> str | None:
    """
    Normalize a station display name without merging distinct names
    (e.g. preserves 'NEW DELHI' vs 'NDLS' when no code is given).
    """
    return normalize_whitespace(value)


def normalize_journey_status(value: str | None) -> str:
    """
    Normalize NTES journey status. Never infers CANCELLED from missing data.
    """
    if not isinstance(value, str):
        return "DATA_AVAILABLE"
    cleaned = value.strip().upper()
    if cleaned in VALID_JOURNEY_STATUSES:
        return cleaned
    return "DATA_AVAILABLE"


def normalize_distance_km(value: int | str | None) -> int | None:
    """Normalize distance in kilometers to a non-negative integer or None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str):
        match = re.search(r"\d+", value)
        if match:
            return int(match.group(0))
    return None


def normalize_platform(value: str | int | None) -> str | None:
    """Normalize platform label to a clean string or None."""
    if value is None or isinstance(value, bool):
        return None
    cleaned = normalize_whitespace(str(value))
    return cleaned


def normalize_delay(
    delay_str: str | None,
    delay_minutes: int | None = None,
) -> int | None:
    """Prefer validated integer delay_minutes, falling back to delay_str."""
    if isinstance(delay_minutes, int) and not isinstance(delay_minutes, bool):
        return delay_minutes if delay_minutes >= 0 else None
    return parse_delay_minutes(delay_str)


def normalize_station_timing(
    timing_dict: dict[str, Any] | None,
    journey_date: date | str,
    reference_dt: datetime | None = None,
) -> dict[str, Any]:
    """
    Normalize an arrival or departure NTES timing block, preserving the
    distinction between scheduled and actual timings and dynamic flags.
    """
    if not isinstance(timing_dict, dict):
        return {
            "scheduled_at": None,
            "actual_at": None,
            "is_dynamic": False,
            "delay_minutes": None,
            "raw_delay": None,
        }

    sched_dt, sched_dynamic = parse_ntes_time_dict(
        timing_dict.get("scheduled"),
        journey_date=journey_date,
        reference_dt=reference_dt,
    )
    actual_ref = sched_dt or reference_dt
    actual_dt, actual_dynamic = parse_ntes_time_dict(
        timing_dict.get("actual"),
        journey_date=journey_date,
        reference_dt=actual_ref,
    )

    raw_delay = normalize_whitespace(timing_dict.get("delay"))
    delay_minutes = normalize_delay(
        raw_delay,
        timing_dict.get("delay_minutes"),
    )

    return {
        "scheduled_at": sched_dt,
        "actual_at": actual_dt,
        "is_dynamic": bool(actual_dynamic or sched_dynamic),
        "delay_minutes": delay_minutes,
        "raw_delay": raw_delay,
    }


def normalize_station_record(
    station: dict[str, Any],
    stop_sequence: int,
    journey_date: date | str,
    reference_dt: datetime | None = None,
) -> dict[str, Any]:
    """
    Normalize a single NTES station stop/non-stopping record without
    discarding incomplete entries.
    """
    raw_name = station.get("station_name")
    raw_code = station.get("station_code")

    station_name = normalize_station_name(raw_name) or "UNKNOWN"
    station_code = normalize_station_code(raw_code)

    is_stopping = bool(station.get("is_stopping", True))
    if station.get("is_non_stopping"):
        is_stopping = False

    arrival = normalize_station_timing(
        station.get("arrival"),
        journey_date=journey_date,
        reference_dt=reference_dt,
    )
    dep_ref = (
        arrival["actual_at"]
        or arrival["scheduled_at"]
        or reference_dt
    )
    departure = normalize_station_timing(
        station.get("departure"),
        journey_date=journey_date,
        reference_dt=dep_ref,
    )

    return {
        "stop_sequence": stop_sequence,
        "raw_station_name": raw_name if isinstance(raw_name, str) else station_name,
        "raw_station_code": raw_code if isinstance(raw_code, str) else None,
        "station_name": station_name,
        "station_code": station_code,
        "is_stopping": is_stopping,
        "platform": normalize_platform(station.get("platform")),
        "distance_km": normalize_distance_km(station.get("distance_km")),
        "arrival": arrival,
        "departure": departure,
    }


def normalize_current_position(
    current_position: dict[str, Any] | None,
    journey_date: date | str,
    reference_dt: datetime | None = None,
) -> dict[str, Any] | None:
    """Normalize NTES current_position block and convert timestamps to UTC."""
    if not isinstance(current_position, dict):
        return None

    departed_ist = resolve_ntes_day_month_datetime(
        time_str=current_position.get("departure_time"),
        date_str=current_position.get("departure_date"),
        journey_date=journey_date,
        reference_dt=reference_dt,
    )
    updated_ist = parse_ntes_full_datetime(current_position.get("updated_at"))

    return {
        "station_name": normalize_station_name(current_position.get("station_name")),
        "station_code": normalize_station_code(current_position.get("station_code")),
        "position_type": current_position.get("position_type") or "DEPARTED_FROM_STATION",
        "last_departed_at": to_utc(departed_ist),
        "source_updated_at": to_utc(updated_ist),
        "raw_departure_time": current_position.get("departure_time"),
        "raw_departure_date": current_position.get("departure_date"),
        "raw_updated_at": current_position.get("updated_at"),
    }


def normalize_ntes_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """
    Normalize a complete ntes_scraper.scrape_train() dictionary for downstream
    persistence and tracking without altering the original payload.
    """
    j_date = parse_journey_date(payload.get("journey_date"))
    if j_date is None:
        raise ValueError("Invalid or missing journey_date in NTES payload.")

    raw_stations = payload.get("stations") or []
    normalized_stations: list[dict[str, Any]] = []
    running_ref: datetime | None = None

    for idx, station in enumerate(raw_stations, start=1):
        if not isinstance(station, dict):
            continue
        norm_station = normalize_station_record(
            station=station,
            stop_sequence=idx,
            journey_date=j_date,
            reference_dt=running_ref,
        )
        normalized_stations.append(norm_station)

        # Advance reference timestamp along the route for multi-day journeys
        for candidate in (
            norm_station["departure"]["actual_at"],
            norm_station["departure"]["scheduled_at"],
            norm_station["arrival"]["actual_at"],
            norm_station["arrival"]["scheduled_at"],
        ):
            if candidate is not None:
                running_ref = candidate
                break

    upcoming_raw = payload.get("upcoming_station")
    upcoming_station = None
    if isinstance(upcoming_raw, dict):
        upcoming_station = {
            "station_name": normalize_station_name(upcoming_raw.get("station_name")),
            "station_code": normalize_station_code(upcoming_raw.get("station_code")),
            "status": normalize_whitespace(upcoming_raw.get("status")),
            "distance_km": normalize_distance_km(upcoming_raw.get("distance_km")),
        }

    return {
        "train_number": normalize_train_number(payload.get("train_number")),
        "train_name": normalize_train_name(payload.get("train_name")),
        "journey_date": j_date,
        "journey_status": normalize_journey_status(payload.get("journey_status")),
        "route": normalize_whitespace(payload.get("route")),
        "progress_percentage": payload.get("progress_percentage"),
        "total_distance_km": normalize_distance_km(payload.get("total_distance_km")),
        "current_distance_km": normalize_distance_km(payload.get("current_distance_km")),
        "source_website": normalize_whitespace(payload.get("source_website")),
        "retrieved_at": parse_ntes_iso_datetime(payload.get("retrieved_at")),
        "current_position": normalize_current_position(
            payload.get("current_position"),
            journey_date=j_date,
            reference_dt=running_ref,
        ),
        "upcoming_station": upcoming_station,
        "stations": normalized_stations,
    }
