from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.geospatial_service import (
    find_stations_in_bounds,
    find_stations_nearby,
)
from app.services.station_intelligence_service import (
    get_station_catalogue_trains,
    get_station_intelligence,
    get_station_nearby_connectivity,
    get_station_pair_connections,
    get_station_timetable_board,
    search_stations_catalog,
)


router = APIRouter(
    prefix="/stations",
    tags=["Stations"],
)


@router.get("/nearby")
def get_nearby_stations(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    radius_km: float = Query(25.0, gt=0.0, le=500.0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    try:
        stations = find_stations_nearby(
            db,
            latitude=lat,
            longitude=lon,
            radius_km=radius_km,
            limit=limit,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    return {
        "success": True,
        "count": len(stations),
        "data": stations,
    }


@router.get("/search")
def search_stations(
    q: str = Query(..., min_length=1, max_length=60),
    limit: int = Query(15, ge=1, le=25),
    db: Session = Depends(get_db),
):
    results = search_stations_catalog(db, query=q, limit=limit)
    return {
        "success": True,
        "count": len(results),
        "data": results,
    }


@router.get("/{station_code}/intelligence")
def station_intelligence(
    station_code: str,
    db: Session = Depends(get_db),
):
    try:
        data = get_station_intelligence(db, station_code)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    if data is None:
        raise HTTPException(status_code=404, detail="Station not found.")

    return {
        "success": True,
        "data": data,
    }


@router.get("/{station_code}/trains")
def station_catalogue_trains(
    station_code: str,
    q: str | None = Query(None, max_length=60),
    page: int = Query(1, ge=1),
    limit: int = Query(15, ge=1, le=50),
    sort_by: str = Query("train_number"),
    db: Session = Depends(get_db),
):
    try:
        data = get_station_catalogue_trains(
            db,
            station_code,
            q=q,
            page=page,
            limit=limit,
            sort_by=sort_by,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    if data is None:
        raise HTTPException(status_code=404, detail="Station not found.")

    return {
        "success": True,
        "data": data,
    }


@router.get("/{station_code}/board")
def station_timetable_board(
    station_code: str,
    board_type: str = Query("departures"),
    board_date: date | None = Query(None),
    q: str | None = Query(None, max_length=60),
    category: str | None = Query(None, max_length=40),
    sort_by: str = Query("time"),
    page: int = Query(1, ge=1),
    limit: int = Query(12, ge=1, le=50),
    db: Session = Depends(get_db),
):
    try:
        data = get_station_timetable_board(
            db,
            station_code,
            board_type=board_type,
            board_date=board_date,
            q=q,
            category=category,
            sort_by=sort_by,
            page=page,
            limit=limit,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    if data is None:
        raise HTTPException(status_code=404, detail="Station not found.")

    return {
        "success": True,
        "data": data,
    }


@router.get("/{station_code}/nearby-connectivity")
def station_nearby_connectivity(
    station_code: str,
    radius_km: float = Query(50.0, gt=0.0, le=100.0),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
):
    try:
        data = get_station_nearby_connectivity(
            db,
            station_code,
            radius_km=radius_km,
            limit=limit,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    if data is None:
        raise HTTPException(status_code=404, detail="Station not found.")

    return {
        "success": True,
        "data": data,
    }


@router.get("/{station_code}/connections/{target_code}")
def station_pair_connections(
    station_code: str,
    target_code: str,
    limit: int = Query(12, ge=1, le=30),
    db: Session = Depends(get_db),
):
    try:
        data = get_station_pair_connections(
            db,
            station_code,
            target_code,
            limit=limit,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    if data is None:
        raise HTTPException(status_code=404, detail="Station not found.")

    return {
        "success": True,
        "data": data,
    }


@router.get("/bounds")
def get_stations_in_bounds(
    min_lon: float = Query(..., ge=-180.0, le=180.0),
    min_lat: float = Query(..., ge=-90.0, le=90.0),
    max_lon: float = Query(..., ge=-180.0, le=180.0),
    max_lat: float = Query(..., ge=-90.0, le=90.0),
    limit: int = Query(200, ge=1, le=10000),
    db: Session = Depends(get_db),
):
    try:
        stations = find_stations_in_bounds(
            db,
            min_lon=min_lon,
            min_lat=min_lat,
            max_lon=max_lon,
            max_lat=max_lat,
            limit=limit,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    return {
        "success": True,
        "count": len(stations),
        "data": stations,
    }


@router.get("/search")
def search_stations(
    q: str = Query(..., min_length=1, max_length=60),
    limit: int = Query(15, ge=1, le=25),
    db: Session = Depends(get_db),
):
    results = search_stations_catalog(db, query=q, limit=limit)
    return {
        "success": True,
        "count": len(results),
        "data": results,
    }


@router.get("/{station_code}/intelligence")
def station_intelligence(
    station_code: str,
    db: Session = Depends(get_db),
):
    try:
        data = get_station_intelligence(db, station_code)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    if data is None:
        raise HTTPException(status_code=404, detail="Station not found.")

    return {
        "success": True,
        "data": data,
    }


@router.get("/{station_code}/trains")
def station_catalogue_trains(
    station_code: str,
    q: str | None = Query(None, max_length=60),
    page: int = Query(1, ge=1),
    limit: int = Query(15, ge=1, le=50),
    sort_by: str = Query("train_number"),
    db: Session = Depends(get_db),
):
    try:
        data = get_station_catalogue_trains(
            db,
            station_code,
            q=q,
            page=page,
            limit=limit,
            sort_by=sort_by,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    if data is None:
        raise HTTPException(status_code=404, detail="Station not found.")

    return {
        "success": True,
        "data": data,
    }


@router.get("/{station_code}/board")
def station_timetable_board(
    station_code: str,
    board_type: str = Query("departures"),
    board_date: date | None = Query(None),
    q: str | None = Query(None, max_length=60),
    category: str | None = Query(None, max_length=40),
    sort_by: str = Query("time"),
    page: int = Query(1, ge=1),
    limit: int = Query(12, ge=1, le=50),
    db: Session = Depends(get_db),
):
    try:
        data = get_station_timetable_board(
            db,
            station_code,
            board_type=board_type,
            board_date=board_date,
            q=q,
            category=category,
            sort_by=sort_by,
            page=page,
            limit=limit,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    if data is None:
        raise HTTPException(status_code=404, detail="Station not found.")

    return {
        "success": True,
        "data": data,
    }


@router.get("/{station_code}/nearby-connectivity")
def station_nearby_connectivity(
    station_code: str,
    radius_km: float = Query(50.0, gt=0.0, le=100.0),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
):
    try:
        data = get_station_nearby_connectivity(
            db,
            station_code,
            radius_km=radius_km,
            limit=limit,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    if data is None:
        raise HTTPException(status_code=404, detail="Station not found.")

    return {
        "success": True,
        "data": data,
    }


@router.get("/{station_code}/connections/{target_code}")
def station_pair_connections(
    station_code: str,
    target_code: str,
    limit: int = Query(12, ge=1, le=30),
    db: Session = Depends(get_db),
):
    try:
        data = get_station_pair_connections(
            db,
            station_code,
            target_code,
            limit=limit,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    if data is None:
        raise HTTPException(status_code=404, detail="Station not found.")

    return {
        "success": True,
        "data": data,
    }
