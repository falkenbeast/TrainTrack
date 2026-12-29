from datetime import date
import re

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_admin_key
from app.services.catalogue_verification_scheduler import catalogue_verification_scheduler
from app.services.gtfs_rt_service import gtfs_rt_consumer
from app.services.punctuality_collector_service import get_punctuality_overview
from app.services.travel_tools_service import (
    compare_trains,
    find_connecting_trains,
    find_trains_between_stations,
    get_service_alerts_status,
    get_travel_tool_running_status,
    get_travel_tool_train_schedule,
    parse_travel_date,
    plan_journey,
)

router = APIRouter(
    prefix="/travel-tools",
    tags=["Travel Tools"],
)


@router.get("/trains-between-stations")
def read_trains_between_stations(
    from_code: str = Query(..., alias="from", min_length=1, max_length=10),
    to_code: str = Query(..., alias="to", min_length=1, max_length=10),
    travel_date: str | None = Query(None, alias="date"),
    category: str | None = Query(None, max_length=40),
    only_running: bool = Query(True),
    limit: int = Query(80, ge=1, le=150),
    db: Session = Depends(get_db),
):
    try:
        parsed_date = parse_travel_date(travel_date)
        data = find_trains_between_stations(
            db,
            from_code,
            to_code,
            travel_date=parsed_date,
            category=category,
            only_running_on_date=only_running,
            limit=limit,
        )
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err))
    return {"success": True, "data": data}


@router.get("/trains/{train_number}/schedule")
def read_travel_tool_schedule(
    train_number: str,
    include_pass_through: bool = Query(False),
    db: Session = Depends(get_db),
):
    cleaned = train_number.strip()
    if not re.fullmatch(r"\d{4,6}", cleaned):
        raise HTTPException(
            status_code=422,
            detail="Invalid train number. Expected 4 to 6 digits.",
        )
    try:
        data = get_travel_tool_train_schedule(
            db,
            cleaned,
            include_pass_through=include_pass_through,
        )
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err))
    if data is None:
        raise HTTPException(
            status_code=404,
            detail=f"Train {cleaned} was not found in the active catalogue.",
        )
    return {"success": True, "data": data}


@router.get("/trains/{train_number}/running-status")
def read_travel_tool_running_status(
    train_number: str,
    journey_date: date | None = Query(None, alias="date"),
    db: Session = Depends(get_db),
):
    cleaned = train_number.strip()
    if not re.fullmatch(r"\d{4,6}", cleaned):
        raise HTTPException(
            status_code=422,
            detail="Invalid train number. Expected 4 to 6 digits.",
        )
    try:
        data = get_travel_tool_running_status(db, cleaned, journey_date=journey_date)
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err))
    return {"success": True, "data": data}


@router.get("/journey-planner")
def read_journey_planner(
    from_code: str = Query(..., alias="from", min_length=1, max_length=10),
    to_code: str = Query(..., alias="to", min_length=1, max_length=10),
    travel_date: str | None = Query(None, alias="date"),
    include_connecting: bool = Query(True),
    max_changes: int = Query(5, ge=0, le=5),
    limit: int = Query(30, ge=1, le=60),
    db: Session = Depends(get_db),
):
    try:
        parsed_date = parse_travel_date(travel_date)
        data = plan_journey(
            db,
            from_code,
            to_code,
            travel_date=parsed_date,
            include_connecting=include_connecting,
            max_changes=max_changes,
            limit=limit,
        )
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err))
    return {"success": True, "data": data}


@router.get("/connecting-trains")
def read_connecting_trains(
    from_code: str = Query(..., alias="from", min_length=1, max_length=10),
    to_code: str = Query(..., alias="to", min_length=1, max_length=10),
    travel_date: str | None = Query(None, alias="date"),
    min_wait_minutes: int = Query(30, ge=15, le=360),
    max_wait_minutes: int = Query(720, ge=30, le=1440),
    limit: int = Query(20, ge=1, le=40),
    db: Session = Depends(get_db),
):
    try:
        parsed_date = parse_travel_date(travel_date)
        data = find_connecting_trains(
            db,
            from_code,
            to_code,
            travel_date=parsed_date,
            min_wait_minutes=min_wait_minutes,
            max_wait_minutes=max_wait_minutes,
            limit=limit,
        )
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err))
    return {"success": True, "data": data}


@router.get("/compare")
def read_train_comparison(
    train_a: str = Query(..., min_length=4, max_length=6),
    train_b: str = Query(..., min_length=4, max_length=6),
    db: Session = Depends(get_db),
):
    try:
        data = compare_trains(db, train_a, train_b)
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err))
    return {"success": True, "data": data}


@router.get("/gtfs-rt/status")
def read_gtfs_rt_status(
    refresh: bool = Query(False),
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
):
    if refresh:
        require_admin_key(x_admin_key)
    return {"success": True, "data": gtfs_rt_consumer.get_status(allow_fetch=refresh)}


@router.get("/service-alerts")
def read_service_alerts_status():
    return {"success": True, "data": get_service_alerts_status()}


@router.get("/catalogue-verification/status")
def read_catalogue_verification_status():
    return {"success": True, "data": catalogue_verification_scheduler.get_health()}


@router.get("/punctuality-overview")
def read_punctuality_overview(db: Session = Depends(get_db)):
    return {"success": True, "data": get_punctuality_overview(db)}
