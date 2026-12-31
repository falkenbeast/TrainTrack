import re

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.http_cache import json_response_with_cache
from app.services.geospatial_service import (
    find_routes_in_bounds,
    get_route_geometry,
)
from app.services.route_intelligence_service import get_route_intelligence


router = APIRouter(
    prefix="/routes",
    tags=["Routes"],
)


@router.get("/train/{train_number}/intelligence")
def read_train_route_intelligence(
    request: Request,
    train_number: str,
    db: Session = Depends(get_db),
):
    cleaned = train_number.strip()
    if not re.fullmatch(r"\d{4,6}", cleaned):
        raise HTTPException(
            status_code=422,
            detail="Invalid train number. Expected 4 to 6 digits.",
        )

    try:
        data = get_route_intelligence(db, cleaned)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    if data is None:
        raise HTTPException(
            status_code=404,
            detail=f"No route intelligence found for train {cleaned}.",
        )

    return json_response_with_cache(
        {
            "success": True,
            "data": data,
        },
        request=request,
        max_age=1800,
        s_maxage=86400,
        stale_while_revalidate=86400,
    )


@router.get("/bounds")
def get_routes_in_bounds(
    request: Request,
    min_lon: float = Query(..., ge=-180.0, le=180.0),
    min_lat: float = Query(..., ge=-90.0, le=90.0),
    max_lon: float = Query(..., ge=-180.0, le=180.0),
    max_lat: float = Query(..., ge=-90.0, le=90.0),
    limit: int = Query(100, ge=1, le=300),
    db: Session = Depends(get_db),
):
    try:
        routes = find_routes_in_bounds(
            db,
            min_lon=min_lon,
            min_lat=min_lat,
            max_lon=max_lon,
            max_lat=max_lat,
            limit=limit,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    return json_response_with_cache(
        {
            "success": True,
            "count": len(routes),
            "data": routes,
        },
        request=request,
        max_age=3600,
        s_maxage=86400,
        stale_while_revalidate=86400,
    )


@router.get("/{route_id}/geometry")
def read_route_geometry(
    request: Request,
    route_id: int,
    db: Session = Depends(get_db),
):
    if route_id <= 0:
        raise HTTPException(status_code=422, detail="route_id must be positive.")

    data = get_route_geometry(db, route_id)
    if data is None:
        raise HTTPException(status_code=404, detail="Route not found.")

    return json_response_with_cache(
        {
            "success": True,
            "data": data,
        },
        request=request,
        max_age=1800,
        s_maxage=86400,
        stale_while_revalidate=86400,
    )
