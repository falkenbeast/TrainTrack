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
    classify_train_numbers_batch,
    get_verified_category_map_resilient,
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


class BatchClassifyRequest(BaseModel):
    train_numbers: list[str] = Field(default_factory=list, max_length=10000)
    as_of_date: date | None = None
    observations: list[dict] | None = Field(default=None, max_length=10000)


class TimingReconcileRequest(BaseModel):
    train_number: str = Field(min_length=4, max_length=6)
    journey_date: date
    base_stations: list[dict] = Field(default_factory=list, max_length=500)
    previous_stations: list[dict] | None = Field(default=None, max_length=500)
    loko_snapshot: dict | None = None
    ntes_snapshot: dict | None = None
    is_future: bool = False


@router.post("/timings/reconcile")
def reconcile_train_station_timings(payload: TimingReconcileRequest):
    """
    Reusable endpoint for independent station-level Loco -> NTES actual timing
    reconciliation for a single (train_number, journey_date) journey instance.
    """
    from app.services.timing_reconciliation_service import reconcile_station_timings

    cleaned = payload.train_number.strip()
    if not re.fullmatch(r"\d{4,6}", cleaned):
        raise HTTPException(status_code=422, detail="Enter a valid 4–6 digit train number.")
    result = reconcile_station_timings(
        train_number=cleaned,
        journey_date=payload.journey_date.isoformat(),
        base_stations=payload.base_stations,
        previous_stations=payload.previous_stations,
        loko_snapshot=payload.loko_snapshot,
        ntes_snapshot=payload.ntes_snapshot,
        is_future=payload.is_future,
    )
    return {"success": True, "data": result}


@router.get("/categories/map")
def get_catalogue_categories_map(
    request: Request,
    compact: bool = Query(False),
):
    try:
        data, source_mode, readiness = get_verified_category_map_resilient(compact=compact)
    except RuntimeError as error:
        logger.error("Classification registry unavailable: %s", error)
        raise HTTPException(
            status_code=503,
            detail="Verified classification registry is unavailable or failed validation.",
        )
    if not readiness.get("registry_ready"):
        raise HTTPException(
            status_code=503,
            detail="Verified classification registry failed completeness validation.",
        )
    return json_response_with_cache(
        {
            "success": True,
            "count": len(data),
            "source": source_mode,
            "registry_version": readiness["classification_version"],
            "registry_ready": readiness["registry_ready"],
            "color_palette": readiness["color_palette"],
            "readiness": {
                "total_records": readiness["total_records"],
                "verified_count": readiness["verified_count"],
                "unverified_count": readiness["unverified_count"],
                "invalid_count": readiness["invalid_count"],
                "conflict_resolved_count": readiness["conflict_resolved_count"],
                "active_map_count": readiness["active_map_count"],
            },
            "data": data,
        },
        request=request,
        max_age=3600,
        s_maxage=86400,
        stale_while_revalidate=86400,
    )


@router.post("/classify/batch")
def classify_trains_batch(payload: BatchClassifyRequest):
    try:
        result = classify_train_numbers_batch(
            payload.train_numbers,
            as_of_date=payload.as_of_date.isoformat() if payload.as_of_date else None,
            observations=payload.observations,
        )
    except RuntimeError as error:
        logger.error("Batch classification registry unavailable: %s", error)
        raise HTTPException(
            status_code=503,
            detail="Verified classification registry is unavailable or failed validation.",
        )
    return {
        "success": True,
        **result,
    }


@router.get("/classification/updates")
def get_classification_updates(since_seq: int = Query(0, ge=0)):
    """
    Lightweight incremental feed of verified background classification updates
    (`verification_seq > since_seq`) so multiple clients automatically replace
    provisional Others markers without manual refresh or full 16k+ refetch.
    Never returns provisional/unverified trains as verified updates.
    """
    from app.workers.classification_verifier import classification_verifier

    updates, current_seq = classification_verifier.get_verified_overrides_since(since_seq=since_seq)
    return {
        "success": True,
        "since_seq": since_seq,
        "current_seq": current_seq,
        "count": len(updates),
        "updates": updates,
    }


@router.get("/classification/diagnostics")
def get_classification_diagnostics():
    """
    Read-only, non-sensitive diagnostic snapshot of the verified classification
    registry, alias ledger, unresolved-record queue, background verifier, and
    detected change events.
    """
    from app.services.train_classification_service import load_classification_registry_with_meta
    from app.services.train_identity_service import (
        CHANGE_EVENT_TYPES,
        RECORD_STATUSES,
        get_resilience_tracker,
        load_alias_ledger,
    )
    from app.workers.classification_verifier import classification_verifier

    try:
        _, reg_meta = load_classification_registry_with_meta()
    except RuntimeError as error:
        logger.error("Classification diagnostics registry unavailable: %s", error)
        raise HTTPException(
            status_code=503,
            detail="Verified classification registry is unavailable or failed validation.",
        )
    ledger = load_alias_ledger()
    snap = get_resilience_tracker().snapshot()
    return {
        "success": True,
        "registry": {
            "version": reg_meta["classification_version"],
            "generated_at": reg_meta["generated_at"],
            "total_records": reg_meta["total_records"],
            "verified_count": reg_meta["verified_count"],
            "unverified_count": reg_meta["unverified_count"],
            "invalid_count": reg_meta["invalid_count"],
            "conflict_resolved_count": reg_meta["conflict_resolved_count"],
            "registry_ready": reg_meta["registry_ready"],
        },
        "identity_ledger": {
            "schema_version": ledger.get("schema_version"),
            "ledger_version": ledger.get("ledger_version"),
            "service_count": len(ledger.get("services") or []),
            "record_statuses": list(RECORD_STATUSES),
            "change_event_types": list(CHANGE_EVENT_TYPES),
        },
        "background_verifier": classification_verifier.status(),
        "resilience": snap,
    }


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


@router.get("/{train_number}/identity")
def get_train_service_identity(
    train_number: str,
    as_of_date: date | None = Query(None),
):
    from app.services.train_identity_service import resolve_service_identity

    cleaned = train_number.strip()
    if not re.fullmatch(r"\d{4,6}", cleaned):
        raise HTTPException(status_code=422, detail="Enter a valid 4–6 digit train number.")
    identity = resolve_service_identity(cleaned, as_of_date=as_of_date)
    if identity is None:
        return {
            "success": True,
            "has_alias_history": False,
            "train_number": cleaned,
            "data": None,
        }
    return {
        "success": True,
        "has_alias_history": True,
        "train_number": cleaned,
        "data": identity,
    }


@router.get("/{train_number}/lifecycle")
def get_train_lifecycle(
    train_number: str,
    journey_date: date | None = Query(None),
    provider_status: str | None = Query(None),
    loco_status: str | None = Query(None),
    ntes_status: str | None = Query(None),
    has_live_position: bool = Query(False),
    actual_final_arrival_at: str | None = Query(None),
    actual_departure_at: str | None = Query(None),
    provider_completed_at: str | None = Query(None),
    provider_reported_completed: bool = Query(False),
    cancelled: bool = Query(False),
    loco_cancelled: bool = Query(False),
    ntes_cancelled: bool = Query(False),
    not_operated: bool = Query(False),
    provider_error: bool = Query(False),
    provider_empty: bool = Query(False),
    observation_timestamp: str | None = Query(None),
    delay_minutes: int | None = Query(None),
    provider_service_date: date | None = Query(None),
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
        loco_status=loco_status,
        ntes_status=ntes_status,
        has_live_position=has_live_position,
        actual_final_arrival_at=actual_final_arrival_at,
        actual_departure_at=actual_departure_at,
        provider_completed_at=provider_completed_at,
        provider_reported_completed=provider_reported_completed,
        cancelled=cancelled,
        loco_cancelled=loco_cancelled,
        ntes_cancelled=ntes_cancelled,
        not_operated=not_operated,
        provider_error=provider_error,
        provider_empty=provider_empty,
        observation_timestamp=observation_timestamp,
        delay_minutes=delay_minutes,
        provider_service_date=provider_service_date,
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
