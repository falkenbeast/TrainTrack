from datetime import date
from functools import partial
import logging
import re
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.core.database import SessionLocal, get_db
from app.core.http_cache import json_response_with_cache
from app.core.security import acquire_scrape_slot, make_rate_limit_dependency
from app.models.journey import Journey
from app.models.train import Train
from app.scrapers.ntes_scraper import scrape_train
from app.services.geospatial_service import get_train_matched_route_geometry
from app.services.ntes_ingestion_service import ingest_ntes_payload
from app.services.route_intelligence_service import get_route_intelligence
from app.services.journey_lifecycle_service import resolve_train_lifecycle_from_db
from app.services.journey_service import get_fresh_running_journey_date
from app.services.train_service import (
    get_verified_category_map,
    search_catalogue_trains,
    search_trains_autocomplete,
)
from app.tracking.position_estimator import estimate_journey_position
from app.workers.train_updater import _classify_scrape_error_category, _record_scrape_log


logger = logging.getLogger("traintrack.api.trains")

router = APIRouter(
    prefix="/trains",
    tags=["Trains"]
)


class TrainSearchRequest(BaseModel):

    train_number: str = Field(
        min_length=4,
        max_length=6
    )

    journey_date: date


@router.get("/categories/map")
def get_catalogue_categories_map(
    request: Request,
    compact: bool = Query(False),
    db: Session = Depends(get_db),
):
    data = get_verified_category_map(db, compact=compact)
    return json_response_with_cache(
        {
            "success": True,
            "count": len(data),
            "data": data,
        },
        request=request,
        max_age=3600,
        s_maxage=86400,
        stale_while_revalidate=86400,
    )


@router.get("/catalogue/search")
def search_train_catalogue(
    request: Request,
    q: str = Query(..., min_length=1, max_length=60),
    limit: int = Query(200, ge=1, le=200),
    db: Session = Depends(get_db),
):
    results = search_catalogue_trains(db, query=q, limit=limit)
    return json_response_with_cache(
        {
            "success": True,
            "count": len(results),
            "data": results,
        },
        request=request,
        max_age=120,
        s_maxage=300,
    )


@router.get("/catalogue/{train_number}/route")
def get_catalogue_train_route(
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
            detail=f"No catalogue route found for train {cleaned}.",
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


@router.get("/autocomplete")
def autocomplete_trains(
    request: Request,
    q: str = Query(..., min_length=1, max_length=60),
    limit: int = Query(200, ge=1, le=200),
    db: Session = Depends(get_db),
):
    results = search_catalogue_trains(db, query=q, limit=limit)
    if not results:
        results = search_trains_autocomplete(db, query=q, limit=limit)
    return json_response_with_cache(
        {
            "success": True,
            "count": len(results),
            "data": results,
        },
        request=request,
        max_age=120,
        s_maxage=300,
    )


@router.post(
    "/search",
    dependencies=[
        Depends(
            make_rate_limit_dependency(
                "ntes_search",
                lambda: settings.RATE_LIMIT_SEARCH_PER_MINUTE,
            )
        )
    ],
)
async def search_train(
    request: TrainSearchRequest,
    db: Session = Depends(get_db),
):

    train_number = request.train_number.strip()

    if not re.fullmatch(r"\d{4,6}", train_number):
        raise HTTPException(
            status_code=422,
            detail="Enter a valid 4–6 digit train number."
        )

    started = time.monotonic()
    try:
        async with acquire_scrape_slot():
            result = await run_in_threadpool(
                partial(
                    scrape_train,
                    train_number,
                    request.journey_date.isoformat()
                )
            )
    except HTTPException:
        raise
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        )
    except Exception as error:
        logger.warning("NTES scraper failed: %s", type(error).__name__)
        from app.main import app as fastapi_app

        if get_db not in fastapi_app.dependency_overrides:
            await run_in_threadpool(
                partial(
                    _record_scrape_log,
                    SessionLocal,
                    train_number=train_number,
                    journey_date=request.journey_date,
                    trigger_source="API_SEARCH",
                    status="FAILED",
                    source_complete=False,
                    error_category=_classify_scrape_error_category(error),
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
            )
        raise HTTPException(
            status_code=502,
            detail=str(error) or "Unable to retrieve train information from NTES."
        )

    if not isinstance(result, dict) or not result:
        from app.main import app as fastapi_app

        if get_db not in fastapi_app.dependency_overrides:
            await run_in_threadpool(
                partial(
                    _record_scrape_log,
                    SessionLocal,
                    train_number=train_number,
                    journey_date=request.journey_date,
                    trigger_source="API_SEARCH",
                    status="UNAVAILABLE",
                    source_complete=False,
                    error_category="EMPTY_PAYLOAD",
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
            )
        raise HTTPException(
            status_code=502,
            detail="NTES returned an empty train information payload."
        )

    try:
        await run_in_threadpool(
            partial(ingest_ntes_payload, db, result)
        )
    except SQLAlchemyError as error:
        logger.error("Database persistence failed: %s", type(error).__name__)
        raise HTTPException(
            status_code=503,
            detail="Train information was retrieved, but database persistence failed."
        )
    except ValueError as error:
        logger.warning("NTES payload normalization failed: %s", type(error).__name__)
        raise HTTPException(
            status_code=502,
            detail="Received invalid train data format from NTES."
        )
    except Exception as error:
        logger.error("Unexpected persistence error: %s", type(error).__name__)
        raise HTTPException(
            status_code=500,
            detail="An unexpected internal error occurred."
        )

    j_status = str(result.get("journey_status") or "").upper()
    has_cur = bool(result.get("current_position"))
    source_complete = has_cur or j_status in ("COMPLETED", "YET_TO_START", "CANCELLED")
    from app.main import app as fastapi_app

    if get_db not in fastapi_app.dependency_overrides:
        await run_in_threadpool(
            partial(
                _record_scrape_log,
                SessionLocal,
                train_number=train_number,
                journey_date=request.journey_date,
                trigger_source="API_SEARCH",
                status="SUCCESS" if source_complete else "INCOMPLETE",
                source_complete=source_complete,
                error_category=None if source_complete else "MISSING_CURRENT_POSITION",
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        )

    return {
        "success": True,
        "message": "Train information retrieved.",
        "data": result
    }


@router.get("/{train_number}/lifecycle")
def get_train_lifecycle(
    train_number: str,
    journey_date: date | None = Query(None),
    provider_status: str | None = Query(None),
    has_live_position: bool = Query(False),
    actual_final_arrival_at: str | None = Query(None),
    actual_departure_at: str | None = Query(None),
    provider_completed_at: str | None = Query(None),
    provider_reported_completed: bool = Query(False),
    cancelled: bool = Query(False),
    db: Session = Depends(get_db),
):
    cleaned = train_number.strip()
    if not re.fullmatch(r"\d{4,6}", cleaned):
        raise HTTPException(
            status_code=422,
            detail="Enter a valid 4–6 digit train number.",
        )
    data = resolve_train_lifecycle_from_db(
        db,
        train_number=cleaned,
        service_date=journey_date,
        provider_status=provider_status,
        has_live_position=has_live_position,
        actual_final_arrival_at=actual_final_arrival_at,
        actual_departure_at=actual_departure_at,
        provider_completed_at=provider_completed_at,
        provider_reported_completed=provider_reported_completed,
        cancelled=cancelled,
    )
    return {"success": True, "data": data}


@router.get("/{train_number}/active-journey-date")
def get_active_journey_date(
    train_number: str,
    db: Session = Depends(get_db),
):
    cleaned = train_number.strip()
    if not re.fullmatch(r"\d{4,6}", cleaned):
        raise HTTPException(status_code=422, detail="Enter a valid 4–6 digit train number.")

    return {
        "success": True,
        "data": get_fresh_running_journey_date(db, cleaned),
    }


@router.get("/{train_number}/position")
def get_train_position(
    train_number: str,
    journey_date: date | None = Query(None),
    db: Session = Depends(get_db),
):
    cleaned = train_number.strip()
    if not re.fullmatch(r"\d{4,6}", cleaned):
        raise HTTPException(
            status_code=422,
            detail="Enter a valid 4–6 digit train number.",
        )

    train = db.execute(
        select(Train).where(Train.train_number == cleaned)
    ).scalar_one_or_none()
    if train is None:
        raise HTTPException(status_code=404, detail="Train not found.")

    stmt = select(Journey).where(Journey.train_id == train.id)
    if journey_date is not None:
        stmt = stmt.where(Journey.journey_date == journey_date)
    else:
        stmt = stmt.order_by(Journey.journey_date.desc())

    journey = db.execute(stmt).scalars().first()
    if journey is None:
        raise HTTPException(status_code=404, detail="Journey not found.")

    estimate = estimate_journey_position(db, journey)
    lifecycle = resolve_train_lifecycle_from_db(
        db,
        train_number=train.train_number,
        service_date=journey.journey_date,
        provider_status=estimate.get("journey_status"),
        has_live_position=(
            estimate.get("latitude") is not None
            and estimate.get("longitude") is not None
            and estimate.get("position_status") != "POSITION_UNAVAILABLE"
        ),
    )
    return {
        "success": True,
        "data": {
            "train_number": train.train_number,
            "train_name": train.train_name,
            "journey_date": estimate["journey_date"],
            "journey_status": estimate["journey_status"],
            "position_status": estimate["position_status"],
            "latitude": estimate["latitude"],
            "longitude": estimate["longitude"],
            "last_departed_station": estimate["last_departed_station"],
            "upcoming_station": estimate["upcoming_station"],
            "segment_progress": estimate["segment_progress"],
            "source_updated_at": (
                estimate["source_updated_at"].isoformat()
                if estimate["source_updated_at"]
                else None
            ),
            "calculated_at": estimate["calculated_at"].isoformat(),
            "confidence_score": estimate["confidence_score"],
            "confidence_level": estimate["confidence_level"],
            "approximation_method": estimate["approximation_method"],
            "is_stale": estimate["is_stale"],
            "staleness": estimate["staleness"],
            "lifecycle": lifecycle,
        },
    }


@router.get("/{train_number}/route-geometry")
def get_train_route_geometry(
    request: Request,
    train_number: str,
    journey_date: date | None = Query(None),
    db: Session = Depends(get_db),
):
    cleaned = train_number.strip()
    if not re.fullmatch(r"\d{4,6}", cleaned):
        raise HTTPException(
            status_code=422,
            detail="Invalid train number. Expected 4 to 6 digits.",
        )

    data = get_train_matched_route_geometry(
        db,
        train_number=cleaned,
        journey_date=journey_date.isoformat() if journey_date else None,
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
