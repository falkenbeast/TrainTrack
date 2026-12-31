from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.http_cache import json_response_with_cache
from app.services.infrastructure_service import (
    find_infrastructure_in_bounds,
    find_tracks_in_bounds,
    get_infrastructure_coverage,
    get_infrastructure_feature_by_id,
)


router = APIRouter(
    prefix="/infrastructure",
    tags=["Infrastructure"],
)


def _parse_csv_filter(value: str | None) -> list[str] | None:
    if not value:
        return None
    items = [part.strip().lower() for part in value.split(",") if part.strip()]
    return items or None


@router.get("/railway-tracks/bounds")
def get_railway_tracks_in_bounds(
    request: Request,
    min_lon: float = Query(..., ge=-180.0, le=180.0),
    min_lat: float = Query(..., ge=-90.0, le=90.0),
    max_lon: float = Query(..., ge=-180.0, le=180.0),
    max_lat: float = Query(..., ge=-90.0, le=90.0),
    track_type: str | None = Query(
        None,
        description="Optional comma-separated track_type filter (e.g. mainline,rail,siding,yard).",
    ),
    zoom: float | None = Query(None, ge=0.0, le=22.0),
    limit: int = Query(15000, ge=1, le=65000),
    compact: bool = Query(False),
    db: Session = Depends(get_db),
):
    try:
        geojson = find_tracks_in_bounds(
            db,
            min_lon=min_lon,
            min_lat=min_lat,
            max_lon=max_lon,
            max_lat=max_lat,
            track_types=_parse_csv_filter(track_type),
            zoom=zoom,
            limit=limit,
            compact=compact,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    return json_response_with_cache(
        {
            "success": True,
            "count": geojson["count"],
            "data": geojson,
        },
        request=request,
        max_age=3600,
        s_maxage=86400,
        stale_while_revalidate=86400,
    )


@router.get("/stations/bounds")
def get_infrastructure_stations_in_bounds(
    request: Request,
    min_lon: float = Query(..., ge=-180.0, le=180.0),
    min_lat: float = Query(..., ge=-90.0, le=90.0),
    max_lon: float = Query(..., ge=-180.0, le=180.0),
    max_lat: float = Query(..., ge=-90.0, le=90.0),
    limit: int = Query(1000, ge=1, le=3000),
    compact: bool = Query(False),
    db: Session = Depends(get_db),
):
    try:
        geojson = find_infrastructure_in_bounds(
            db,
            min_lon=min_lon,
            min_lat=min_lat,
            max_lon=max_lon,
            max_lat=max_lat,
            feature_types=["station", "halt"],
            limit=limit,
            compact=compact,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    return json_response_with_cache(
        {
            "success": True,
            "count": geojson["count"],
            "data": geojson,
        },
        request=request,
        max_age=3600,
        s_maxage=86400,
        stale_while_revalidate=86400,
    )


@router.get("/junctions/bounds")
def get_infrastructure_junctions_in_bounds(
    request: Request,
    min_lon: float = Query(..., ge=-180.0, le=180.0),
    min_lat: float = Query(..., ge=-90.0, le=90.0),
    max_lon: float = Query(..., ge=-180.0, le=180.0),
    max_lat: float = Query(..., ge=-90.0, le=90.0),
    limit: int = Query(500, ge=1, le=2000),
    compact: bool = Query(False),
    db: Session = Depends(get_db),
):
    try:
        geojson = find_infrastructure_in_bounds(
            db,
            min_lon=min_lon,
            min_lat=min_lat,
            max_lon=max_lon,
            max_lat=max_lat,
            feature_types=["junction"],
            limit=limit,
            compact=compact,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    return json_response_with_cache(
        {
            "success": True,
            "count": geojson["count"],
            "data": geojson,
        },
        request=request,
        max_age=3600,
        s_maxage=86400,
        stale_while_revalidate=86400,
    )


@router.get("/yards/bounds")
def get_infrastructure_yards_in_bounds(
    request: Request,
    min_lon: float = Query(..., ge=-180.0, le=180.0),
    min_lat: float = Query(..., ge=-90.0, le=90.0),
    max_lon: float = Query(..., ge=-180.0, le=180.0),
    max_lat: float = Query(..., ge=-90.0, le=90.0),
    feature_type: str | None = Query(
        None,
        description="Optional comma-separated filter among yard,depot,platform.",
    ),
    limit: int = Query(1000, ge=1, le=3000),
    compact: bool = Query(False),
    db: Session = Depends(get_db),
):
    allowed = {"yard", "depot", "platform"}
    requested = _parse_csv_filter(feature_type)
    if requested:
        invalid = [t for t in requested if t not in allowed]
        if invalid:
            raise HTTPException(
                status_code=422,
                detail=f"Unsupported feature_type filter: {', '.join(invalid)}",
            )
        types = requested
    else:
        types = ["yard", "depot", "platform"]

    try:
        geojson = find_infrastructure_in_bounds(
            db,
            min_lon=min_lon,
            min_lat=min_lat,
            max_lon=max_lon,
            max_lat=max_lat,
            feature_types=types,
            limit=limit,
            compact=compact,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    return json_response_with_cache(
        {
            "success": True,
            "count": geojson["count"],
            "data": geojson,
        },
        request=request,
        max_age=3600,
        s_maxage=86400,
        stale_while_revalidate=86400,
    )


@router.get("/features/{feature_id}")
def get_infrastructure_feature(
    feature_id: int,
    db: Session = Depends(get_db),
):
    if feature_id <= 0:
        raise HTTPException(status_code=422, detail="feature_id must be positive.")

    data = get_infrastructure_feature_by_id(db, feature_id)
    if data is None:
        raise HTTPException(status_code=404, detail="Infrastructure feature not found.")

    return {
        "success": True,
        "data": data,
    }


@router.get("/coverage")
def read_infrastructure_coverage(
    request: Request,
    db: Session = Depends(get_db),
):
    return json_response_with_cache(
        {
            "success": True,
            "data": get_infrastructure_coverage(db),
        },
        request=request,
        max_age=300,
        s_maxage=3600,
        stale_while_revalidate=3600,
    )
