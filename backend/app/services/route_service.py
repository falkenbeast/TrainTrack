from datetime import date, datetime, time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.route import Route, RouteStop
from app.models.station import Station
from app.models.train import Train
from app.utils.date_utils import to_ist


def _extract_ist_time_and_offset(
    dt: datetime | None,
    journey_date: date,
) -> tuple[time | None, int]:
    if dt is None:
        return None, 0
    ist_dt = to_ist(dt)
    offset = max(0, (ist_dt.date() - journey_date).days)
    return ist_dt.time().replace(tzinfo=None), offset


def _build_stop_signature(
    normalized_stations: list[dict[str, Any]],
    station_map: dict[int, Station],
) -> list[tuple[int, int, str]]:
    signature: list[tuple[int, int, str]] = []
    for st in normalized_stations:
        seq = st["stop_sequence"]
        station = station_map.get(seq)
        if station is None:
            continue
        stop_type = "STOPPING" if st["is_stopping"] else "NON_STOPPING"
        signature.append((seq, station.id, stop_type))
    return signature


def _existing_route_signature(route: Route) -> list[tuple[int, int, str]]:
    return [
        (stop.stop_sequence, stop.station_id, stop.stop_type)
        for stop in sorted(route.route_stops, key=lambda s: s.stop_sequence)
    ]


def upsert_route_for_train(
    db: Session,
    train: Train,
    journey_date: date,
    route_name: str | None,
    total_distance_km: int | None,
    normalized_stations: list[dict[str, Any]],
    station_map: dict[int, Station],
) -> Route | None:
    """
    Identify an existing active Route with matching stop structure, or create
    a new active Route version if the structure changed.
    """
    incoming_sig = _build_stop_signature(normalized_stations, station_map)
    if not incoming_sig:
        return None

    stmt = (
        select(Route)
        .options(selectinload(Route.route_stops))
        .where(Route.train_id == train.id, Route.is_active.is_(True))
        .order_by(Route.id.desc())
    )
    active_routes = db.execute(stmt).scalars().all()
    current_active = active_routes[0] if active_routes else None

    if current_active is not None:
        if _existing_route_signature(current_active) == incoming_sig:
            updated = False
            if route_name and not current_active.route_name:
                current_active.route_name = route_name
                updated = True
            if total_distance_km is not None and current_active.total_distance_km is None:
                current_active.total_distance_km = total_distance_km
                updated = True
            if updated:
                db.flush()
            return current_active

        for route in active_routes:
            route.is_active = False

    origin_station_id = incoming_sig[0][1]
    destination_station_id = incoming_sig[-1][1]

    new_route = Route(
        train_id=train.id,
        route_name=route_name,
        origin_station_id=origin_station_id,
        destination_station_id=destination_station_id,
        total_distance_km=total_distance_km,
        station_count=len(incoming_sig),
        is_active=True,
    )
    db.add(new_route)
    db.flush()

    for st in normalized_stations:
        seq = st["stop_sequence"]
        station = station_map.get(seq)
        if station is None:
            continue

        arr_dt = st["arrival"]["scheduled_at"]
        dep_dt = st["departure"]["scheduled_at"]
        arr_time, arr_offset = _extract_ist_time_and_offset(arr_dt, journey_date)
        dep_time, dep_offset = _extract_ist_time_and_offset(dep_dt, journey_date)

        halt_minutes = None
        if arr_dt is not None and dep_dt is not None and dep_dt >= arr_dt:
            halt_minutes = int((dep_dt - arr_dt).total_seconds() // 60)

        db.add(
            RouteStop(
                route_id=new_route.id,
                station_id=station.id,
                stop_sequence=seq,
                stop_type="STOPPING" if st["is_stopping"] else "NON_STOPPING",
                distance_from_origin_km=st.get("distance_km"),
                scheduled_arrival_time=arr_time,
                scheduled_departure_time=dep_time,
                day_offset=max(arr_offset, dep_offset),
                halt_minutes=halt_minutes,
            )
        )

    db.flush()
    return new_route
