from geoalchemy2.elements import WKTElement
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.station import Station


def get_station_by_code(db: Session, station_code: str) -> Station | None:
    """Fetch an existing Station by its unique station_code."""
    stmt = select(Station).where(Station.station_code == station_code)
    return db.execute(stmt).scalar_one_or_none()


def sync_station_location(
    station: Station,
    latitude: float | None,
    longitude: float | None,
) -> None:
    """
    Keep Station latitude/longitude and PostGIS Geography(POINT, 4326)
    synchronized. Raises ValueError if only one coordinate is supplied.
    """
    if (latitude is None) != (longitude is None):
        raise ValueError("Both latitude and longitude must be provided together.")

    if latitude is None and longitude is None:
        station.latitude = None
        station.longitude = None
        station.location = None
        return

    station.latitude = latitude
    station.longitude = longitude
    station.location = WKTElement(f"POINT({longitude} {latitude})", srid=4326)


def resolve_or_upsert_station(
    db: Session,
    station_code: str | None,
    station_name: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
) -> Station | None:
    """
    Resolve or create a Station using station_code.

    Missing station codes return None without fabricating identifiers or
    merging stations solely by name similarity.
    """
    if not station_code:
        return None

    station = get_station_by_code(db, station_code)
    if station is None:
        station = Station(
            station_code=station_code,
            station_name=station_name or station_code,
        )
        if latitude is not None and longitude is not None:
            sync_station_location(station, latitude, longitude)
        db.add(station)
        db.flush()

        if station.latitude is None or station.longitude is None:
            from app.services.station_geolocation_service import resolve_station_coordinates

            resolved = resolve_station_coordinates(db, station)
            if (
                resolved.get("status") == "RESOLVED"
                and resolved.get("latitude") is not None
                and resolved.get("longitude") is not None
            ):
                sync_station_location(
                    station,
                    resolved["latitude"],
                    resolved["longitude"],
                )
                db.flush()

        return station

    updated = False
    if station_name and station_name != "UNKNOWN" and station.station_name != station_name:
        station.station_name = station_name
        updated = True

    if latitude is not None and longitude is not None:
        sync_station_location(station, latitude, longitude)
        updated = True
    elif station.latitude is None or station.longitude is None:
        from app.services.station_geolocation_service import resolve_station_coordinates

        resolved = resolve_station_coordinates(db, station)
        if (
            resolved.get("status") == "RESOLVED"
            and resolved.get("latitude") is not None
            and resolved.get("longitude") is not None
        ):
            sync_station_location(
                station,
                resolved["latitude"],
                resolved["longitude"],
            )
            updated = True

    if updated:
        db.flush()

    return station
