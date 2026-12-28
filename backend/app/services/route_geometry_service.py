from typing import Any

from geoalchemy2.elements import WKTElement
from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from app.models.route import Route, RouteStop


def build_route_geometry_from_stops(
    db: Session,
    route_id: int,
    *,
    min_located_stops: int = 2,
    persist: bool = True,
) -> dict[str, Any]:
    """
    Construct a SRID 4326 LineString approximation from ordered RouteStop
    station coordinates, preserving repeated station visits.

    Explicitly tags the output as STATION_SEQUENCE_APPROXIMATION rather than
    verified physical railway track geometry.
    """
    stmt = (
        select(Route)
        .options(selectinload(Route.route_stops).selectinload(RouteStop.station))
        .where(Route.id == route_id)
    )
    route = db.execute(stmt).scalar_one_or_none()
    if route is None:
        return {
            "route_id": route_id,
            "status": "NOT_FOUND",
            "geometry_source": None,
            "located_stop_count": 0,
            "total_stop_count": 0,
        }

    ordered_stops = sorted(route.route_stops, key=lambda s: s.stop_sequence)
    coords: list[tuple[float, float]] = []

    for stop in ordered_stops:
        station = stop.station
        if (
            station is not None
            and station.latitude is not None
            and station.longitude is not None
        ):
            point = (float(station.longitude), float(station.latitude))
            # Avoid consecutive identical vertices while preserving repeated visits
            # later in the route sequence.
            if not coords or coords[-1] != point:
                coords.append(point)

    if len(coords) < min_located_stops or len(set(coords)) < 2:
        return {
            "route_id": route.id,
            "status": "INSUFFICIENT_COORDINATES",
            "geometry_source": "UNAVAILABLE",
            "located_stop_count": len(coords),
            "total_stop_count": len(ordered_stops),
        }

    coord_text = ", ".join(f"{lon} {lat}" for lon, lat in coords)
    wkt = f"LINESTRING({coord_text})"

    is_valid = db.execute(
        text("SELECT ST_IsValid(ST_GeomFromText(:wkt, 4326))"),
        {"wkt": wkt},
    ).scalar_one()
    if not is_valid:
        return {
            "route_id": route.id,
            "status": "INVALID_GEOMETRY",
            "geometry_source": "UNAVAILABLE",
            "located_stop_count": len(coords),
            "total_stop_count": len(ordered_stops),
        }

    if persist:
        route.route_geometry = WKTElement(wkt, srid=4326)
        db.flush()

    return {
        "route_id": route.id,
        "status": "PERSISTED" if persist else "BUILT",
        "geometry_source": "STATION_SEQUENCE_APPROXIMATION",
        "located_stop_count": len(coords),
        "total_stop_count": len(ordered_stops),
    }
