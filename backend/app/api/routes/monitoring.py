from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_admin_key
from app.services.monitoring_service import (
    get_monitoring_journey_integrity,
    get_monitoring_overview,
    get_monitoring_position_errors,
    get_monitoring_positions,
    get_monitoring_scheduler_health,
    get_monitoring_scraper_health,
    get_monitoring_stations_quality,
)


router = APIRouter(
    prefix="/monitoring",
    tags=["Monitoring"],
    dependencies=[Depends(require_admin_key)],
)


@router.get("/overview")
def monitoring_overview(db: Session = Depends(get_db)):
    return {"success": True, "data": get_monitoring_overview(db)}


@router.get("/positions")
def monitoring_positions(
    status: str = Query("ALL"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return {
        "success": True,
        "data": get_monitoring_positions(
            db,
            status_filter=status,
            page=page,
            page_size=page_size,
        ),
    }


@router.get("/scraper")
def monitoring_scraper(
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return {"success": True, "data": get_monitoring_scraper_health(db, limit=limit)}


@router.get("/scheduler")
def monitoring_scheduler(db: Session = Depends(get_db)):
    return {"success": True, "data": get_monitoring_scheduler_health(db)}


@router.get("/stations")
def monitoring_stations(
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return {
        "success": True,
        "data": get_monitoring_stations_quality(db, page=page, page_size=page_size),
    }


@router.get("/journeys")
def monitoring_journeys(db: Session = Depends(get_db)):
    return {"success": True, "data": get_monitoring_journey_integrity(db)}


@router.get("/position-errors")
def monitoring_position_errors(db: Session = Depends(get_db)):
    return {"success": True, "data": get_monitoring_position_errors(db)}
