from datetime import date
import re

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.config import settings
from app.core.database import get_db
from app.core.security import make_rate_limit_dependency
from app.services.analytics_service import (
    export_historical_journeys_csv,
    get_delay_analytics,
    get_historical_journey_stops,
    get_historical_journeys,
    get_journey_trends,
    get_overview_stats,
    get_route_analytics,
    get_single_train_performance,
    get_train_performance_list,
)


router = APIRouter(
    prefix="/analytics",
    tags=["Analytics"],
)


@router.get("/overview")
def read_analytics_overview(
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    db: Session = Depends(get_db),
):
    try:
        data = get_overview_stats(db, start_date=start_date, end_date=end_date)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    return {"success": True, "data": data}


@router.get("/journey-trends")
def read_journey_trends(
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    db: Session = Depends(get_db),
):
    try:
        data = get_journey_trends(db, start_date=start_date, end_date=end_date)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    return {"success": True, "data": data}


@router.get("/delays")
def read_delay_analytics(
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    min_samples: int = Query(1, ge=1, le=100),
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    try:
        data = get_delay_analytics(
            db,
            start_date=start_date,
            end_date=end_date,
            min_samples=min_samples,
            limit=limit,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    return {"success": True, "data": data}


@router.get("/trains")
def read_trains_analytics(
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    min_samples: int = Query(1, ge=1, le=100),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    try:
        data = get_train_performance_list(
            db,
            start_date=start_date,
            end_date=end_date,
            min_samples=min_samples,
            page=page,
            page_size=page_size,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    return {"success": True, "data": data}


@router.get("/routes")
def read_routes_analytics(
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    limit: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    try:
        data = get_route_analytics(
            db,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    return {"success": True, "data": data}


@router.get("/journeys")
def read_historical_journeys(
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    status: str | None = Query(None),
    search: str | None = Query(None),
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    try:
        data = get_historical_journeys(
            db,
            start_date=start_date,
            end_date=end_date,
            status=status,
            search=search,
            sort_dir=sort_dir,
            page=page,
            page_size=page_size,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    return {"success": True, "data": data}


@router.get(
    "/journeys/export",
    dependencies=[
        Depends(
            make_rate_limit_dependency(
                "analytics_export",
                lambda: settings.RATE_LIMIT_EXPORT_PER_MINUTE,
            )
        )
    ],
)
def export_journeys_csv(
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    status: str | None = Query(None),
    search: str | None = Query(None),
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    db: Session = Depends(get_db),
):
    try:
        csv_content = export_historical_journeys_csv(
            db,
            start_date=start_date,
            end_date=end_date,
            status=status,
            search=search,
            sort_dir=sort_dir,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="traintrack_historical_journeys.csv"'
        },
    )


@router.get("/trains/{train_number}")
def read_single_train_analytics(
    train_number: str,
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    db: Session = Depends(get_db),
):
    cleaned = train_number.strip()
    if not re.fullmatch(r"\d{4,6}", cleaned):
        raise HTTPException(status_code=422, detail="Invalid train number.")

    try:
        data = get_single_train_performance(
            db,
            cleaned,
            start_date=start_date,
            end_date=end_date,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    if data is None:
        raise HTTPException(status_code=404, detail="Train not found.")
    return {"success": True, "data": data}


@router.get("/trains/{train_number}/journeys/{journey_date}")
def read_historical_journey_detail(
    train_number: str,
    journey_date: date,
    db: Session = Depends(get_db),
):
    cleaned = train_number.strip()
    if not re.fullmatch(r"\d{4,6}", cleaned):
        raise HTTPException(status_code=422, detail="Invalid train number.")

    data = get_historical_journey_stops(db, cleaned, journey_date)
    if data is None:
        raise HTTPException(status_code=404, detail="Historical journey not found.")
    return {"success": True, "data": data}
