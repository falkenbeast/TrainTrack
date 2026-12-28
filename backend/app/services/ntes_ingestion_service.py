from datetime import date
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.station import Station
from app.services.journey_service import upsert_journey, upsert_journey_stops
from app.services.position_service import record_ntes_position
from app.services.route_service import upsert_route_for_train
from app.services.station_service import resolve_or_upsert_station
from app.services.train_service import upsert_train
from app.utils.ntes_normalizer import normalize_ntes_payload


def ingest_ntes_payload(
    db: Session,
    payload: dict[str, Any],
    *,
    commit: bool = True,
) -> dict[str, Any]:
    """
    Coordinate normalization and transactional persistence of an NTES train
    status payload into PostgreSQL.

    Owns the transaction boundary when commit=True, rolling back cleanly on any
    error so sessions are never left in a failed transaction state.
    """
    is_already_normalized = (
        isinstance(payload.get("journey_date"), date)
        and isinstance(payload.get("stations"), list)
        and (
            not payload["stations"]
            or "stop_sequence" in payload["stations"][0]
        )
    )
    normalized = payload if is_already_normalized else normalize_ntes_payload(payload)

    train_number = normalized.get("train_number")
    if not train_number:
        raise ValueError("Cannot ingest NTES payload without train_number.")

    try:
        train = upsert_train(
            db,
            train_number=train_number,
            train_name=normalized.get("train_name"),
        )

        station_map: dict[int, Station] = {}
        station_map_by_code: dict[str, Station] = {}
        unresolved_count = 0

        for st in normalized["stations"]:
            station = resolve_or_upsert_station(
                db,
                station_code=st.get("station_code"),
                station_name=st.get("station_name"),
            )
            if station is not None:
                station_map[st["stop_sequence"]] = station
                station_map_by_code[station.station_code] = station
            else:
                unresolved_count += 1

        route = upsert_route_for_train(
            db,
            train=train,
            journey_date=normalized["journey_date"],
            route_name=normalized.get("route"),
            total_distance_km=normalized.get("total_distance_km"),
            normalized_stations=normalized["stations"],
            station_map=station_map,
        )

        journey = upsert_journey(
            db,
            train=train,
            route=route,
            normalized_payload=normalized,
        )

        stops = upsert_journey_stops(
            db,
            journey=journey,
            normalized_stations=normalized["stations"],
            station_map=station_map,
        )

        position = record_ntes_position(
            db,
            journey=journey,
            normalized_payload=normalized,
            station_map_by_code=station_map_by_code,
        )

        if commit:
            db.commit()

        return {
            "train_id": train.id,
            "train_number": train.train_number,
            "route_id": route.id if route is not None else None,
            "journey_id": journey.id,
            "journey_date": journey.journey_date.isoformat(),
            "journey_status": journey.journey_status,
            "stop_count": len(stops),
            "resolved_station_count": len(station_map),
            "unresolved_station_count": unresolved_count,
            "position_id": position.id if position is not None else None,
        }

    except SQLAlchemyError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
