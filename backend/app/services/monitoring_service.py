"""
Read-only operational monitoring and data-quality service for TrainTrack.

Reuses authoritative backend services (position_estimator, station_geolocation_service,
journey_stop_service, train_updater, scheduler) and ScrapeExecutionLog without
ever triggering NTES scrapes.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from app.models.infrastructure import RailwayInfrastructureFeature
from app.models.journey import Journey, JourneyStop
from app.models.scrape_log import ScrapeExecutionLog
from app.models.station import Station
from app.models.train_position import TrainPosition
from app.services.journey_stop_service import audit_active_journeys
from app.services.station_geolocation_service import audit_station_coordinates
from app.tracking.position_estimator import estimate_journey_position
from app.utils.ntes_normalizer import normalize_station_code, normalize_station_name
from app.workers.scheduler import ntes_scheduler
from app.workers.train_updater import select_eligible_journeys

ACTIVE_STATUSES = ("RUNNING", "YET_TO_START")

POSITION_ERROR_CATEGORIES = (
    "NO_POSITION_EVIDENCE",
    "SOURCE_DATA_INCOMPLETE",
    "MISSING_SEGMENT_STATIONS",
    "MISSING_STATION_RECORD",
    "MISSING_STATION_COORDINATES",
    "AMBIGUOUS_STATION_MATCH",
    "INSUFFICIENT_TIMING_EVIDENCE",
    "INSUFFICIENT_DISTANCE_EVIDENCE",
    "SCRAPE_FAILED",
    "POSITION_STALE",
)


def _evaluate_active_journeys(
    db: Session,
    *,
    now_utc: datetime | None = None,
) -> list[dict[str, Any]]:
    """Evaluate all active journeys using the authoritative position estimator."""
    current_utc = now_utc or datetime.now(timezone.utc)
    journeys = db.execute(
        select(Journey)
        .options(selectinload(Journey.train))
        .where(Journey.journey_status.in_(ACTIVE_STATUSES))
        .order_by(Journey.journey_date.desc(), Journey.id.desc())
    ).scalars().all()

    rows: list[dict[str, Any]] = []
    for j in journeys:
        est = estimate_journey_position(db, j, now_utc=current_utc)
        train_num = j.train.train_number if j.train else None
        train_name = j.train.train_name if j.train else None
        has_coords = est.get("latitude") is not None and est.get("longitude") is not None
        is_stale = bool(est.get("is_stale"))
        pos_status = est.get("position_status") or "POSITION_UNAVAILABLE"

        rows.append(
            {
                "journey_id": j.id,
                "train_number": train_num,
                "train_name": train_name,
                "journey_date": est.get("journey_date"),
                "journey_status": est.get("journey_status"),
                "position_status": pos_status,
                "last_departed_station": est.get("last_departed_station"),
                "upcoming_station": est.get("upcoming_station"),
                "source_updated_at": (
                    est["source_updated_at"].isoformat()
                    if est.get("source_updated_at")
                    else None
                ),
                "calculated_at": (
                    est["calculated_at"].isoformat()
                    if est.get("calculated_at")
                    else None
                ),
                "age_minutes": (est.get("staleness") or {}).get("age_minutes"),
                "staleness_reason": (est.get("staleness") or {}).get("reason"),
                "is_stale": is_stale,
                "has_coordinates": has_coords,
                "latitude": est.get("latitude"),
                "longitude": est.get("longitude"),
                "confidence_score": est.get("confidence_score"),
                "confidence_level": est.get("confidence_level"),
                "approximation_method": est.get("approximation_method"),
            }
        )
    return rows


def get_monitoring_overview(
    db: Session,
    *,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Return top-level tracking health KPIs from actual database records."""
    current_utc = now_utc or datetime.now(timezone.utc)
    evaluated = _evaluate_active_journeys(db, now_utc=current_utc)

    completed_count = db.execute(
        select(func.count(Journey.id)).where(Journey.journey_status == "COMPLETED")
    ).scalar_one()

    total_active = len(evaluated)
    fresh = sum(
        1
        for r in evaluated
        if r["position_status"] in ("ESTIMATED_IN_TRANSIT", "CONFIRMED_AT_STATION")
        and not r["is_stale"]
    )
    stale = sum(1 for r in evaluated if r["position_status"] == "POSITION_STALE")
    unavailable = sum(
        1 for r in evaluated if r["position_status"] == "POSITION_UNAVAILABLE"
    )
    confirmed = sum(
        1 for r in evaluated if r["position_status"] == "CONFIRMED_AT_STATION"
    )
    estimated = sum(
        1 for r in evaluated if r["position_status"] == "ESTIMATED_IN_TRANSIT"
    )
    with_coords = sum(1 for r in evaluated if r["has_coordinates"])
    coverage_pct = round((with_coords / total_active) * 100.0, 1) if total_active > 0 else 0.0

    return {
        "total_active_journeys": total_active,
        "fresh_positions": fresh,
        "stale_positions": stale,
        "unavailable_positions": unavailable,
        "confirmed_at_station": confirmed,
        "estimated_in_transit": estimated,
        "completed_journeys": int(completed_count or 0),
        "positions_with_coordinates": with_coords,
        "position_coverage_pct": coverage_pct,
        "last_refreshed_at": current_utc.isoformat(),
    }


def get_monitoring_positions(
    db: Session,
    *,
    status_filter: str = "ALL",
    page: int = 1,
    page_size: int = 25,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Return filtered, paginated position health rows for active journeys."""
    evaluated = _evaluate_active_journeys(db, now_utc=now_utc)
    norm_filter = (status_filter or "ALL").strip().upper()

    if norm_filter == "FRESH":
        filtered = [
            r
            for r in evaluated
            if r["position_status"] in ("ESTIMATED_IN_TRANSIT", "CONFIRMED_AT_STATION")
            and not r["is_stale"]
        ]
    elif norm_filter == "STALE":
        filtered = [r for r in evaluated if r["position_status"] == "POSITION_STALE"]
    elif norm_filter == "UNAVAILABLE":
        filtered = [r for r in evaluated if r["position_status"] == "POSITION_UNAVAILABLE"]
    elif norm_filter == "CONFIRMED":
        filtered = [r for r in evaluated if r["position_status"] == "CONFIRMED_AT_STATION"]
    elif norm_filter == "ESTIMATED":
        filtered = [r for r in evaluated if r["position_status"] == "ESTIMATED_IN_TRANSIT"]
    else:
        filtered = evaluated

    total = len(filtered)
    start = (page - 1) * page_size
    end = start + page_size

    return {
        "filter": norm_filter,
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": filtered[start:end],
    }


def get_monitoring_scraper_health(
    db: Session,
    *,
    limit: int = 20,
) -> dict[str, Any]:
    """Return NTES scraper reliability metrics from ScrapeExecutionLog."""
    agg = db.execute(
        select(
            func.count(ScrapeExecutionLog.id).label("total"),
            func.sum(case((ScrapeExecutionLog.status == "SUCCESS", 1), else_=0)).label("success"),
            func.sum(case((ScrapeExecutionLog.status == "FAILED", 1), else_=0)).label("failed"),
            func.sum(case((ScrapeExecutionLog.status == "UNAVAILABLE", 1), else_=0)).label("unavailable"),
            func.sum(case((ScrapeExecutionLog.source_complete.is_(False), 1), else_=0)).label("incomplete"),
            func.max(
                case((ScrapeExecutionLog.status == "SUCCESS", ScrapeExecutionLog.executed_at), else_=None)
            ).label("last_success"),
            func.max(
                case(
                    (ScrapeExecutionLog.status.in_(("FAILED", "UNAVAILABLE")), ScrapeExecutionLog.executed_at),
                    else_=None,
                )
            ).label("last_failure"),
        )
    ).one()

    total = int(agg.total or 0)
    success = int(agg.success or 0)
    failed = int(agg.failed or 0)
    unavailable = int(agg.unavailable or 0)
    incomplete = int(agg.incomplete or 0)
    success_rate = round((success / total) * 100.0, 1) if total > 0 else None

    recent_failures = db.execute(
        select(ScrapeExecutionLog)
        .where(
            (ScrapeExecutionLog.status.in_(("FAILED", "UNAVAILABLE", "INCOMPLETE")))
            | (ScrapeExecutionLog.source_complete.is_(False))
        )
        .order_by(ScrapeExecutionLog.executed_at.desc(), ScrapeExecutionLog.id.desc())
        .limit(limit)
    ).scalars().all()

    return {
        "has_logs": total > 0,
        "total_attempts": total,
        "successful_scrapes": success,
        "failed_scrapes": failed,
        "unavailable_scrapes": unavailable,
        "incomplete_responses": incomplete,
        "success_rate_pct": success_rate,
        "last_successful_scrape_at": agg.last_success.isoformat() if agg.last_success else None,
        "last_failed_scrape_at": agg.last_failure.isoformat() if agg.last_failure else None,
        "recent_failures": [
            {
                "id": row.id,
                "train_number": row.train_number,
                "journey_date": row.journey_date.isoformat() if row.journey_date else None,
                "trigger_source": row.trigger_source,
                "status": row.status,
                "source_complete": row.source_complete,
                "error_category": row.error_category,
                "duration_ms": row.duration_ms,
                "executed_at": row.executed_at.isoformat() if row.executed_at else None,
            }
            for row in recent_failures
        ],
        "limitation_note": (
            "No scrape execution logs have been recorded yet; metrics populate automatically as scheduler cycles and searches execute."
            if total == 0
            else None
        ),
    }


def get_monitoring_scheduler_health(db: Session) -> dict[str, Any]:
    """Return central NTESScheduler status and active eligible journey count."""
    status = ntes_scheduler.get_status()
    eligible = select_eligible_journeys(db)
    return {
        **status,
        "active_scheduled_journeys": len(eligible),
    }


def get_monitoring_stations_quality(
    db: Session,
    *,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    """Return station coordinate coverage and unresolved station diagnostics."""
    audit = audit_station_coordinates(db)
    total = audit["total_stations"]
    valid = audit["valid_coordinates_count"]
    coverage_pct = round((valid / total) * 100.0, 2) if total > 0 else 0.0

    missing_list = audit["missing_stations"]
    missing_ids = [m["id"] for m in missing_list]

    # Determine stopping vs passing role from JourneyStop in one query
    stop_roles_by_station: dict[int, bool] = {}
    if missing_ids:
        role_rows = db.execute(
            select(
                JourneyStop.station_id,
                func.bool_or(JourneyStop.is_stopping).label("ever_stopping"),
            )
            .where(JourneyStop.station_id.in_(missing_ids))
            .group_by(JourneyStop.station_id)
        ).all()
        for sid, ever_stopping in role_rows:
            stop_roles_by_station[sid] = bool(ever_stopping)

    # Check candidate count in RailwayInfrastructureFeature in bulk
    missing_codes = [
        c for m in missing_list if (c := normalize_station_code(m["station_code"]))
    ]
    missing_names = [
        n
        for m in missing_list
        if (n := normalize_station_name(m["station_name"])) and n != "UNKNOWN"
    ]

    infra_by_code: dict[str, int] = {}
    if missing_codes:
        code_rows = db.execute(
            select(
                func.upper(func.trim(RailwayInfrastructureFeature.station_code)),
                func.count(RailwayInfrastructureFeature.id),
            )
            .where(
                func.upper(func.trim(RailwayInfrastructureFeature.station_code)).in_(
                    missing_codes
                )
            )
            .group_by(func.upper(func.trim(RailwayInfrastructureFeature.station_code)))
        ).all()
        infra_by_code = {k: int(v) for k, v in code_rows if k}

    infra_by_name: dict[str, int] = {}
    if missing_names:
        name_rows = db.execute(
            select(
                func.upper(func.trim(RailwayInfrastructureFeature.name)),
                func.count(RailwayInfrastructureFeature.id),
            )
            .where(
                func.upper(func.trim(RailwayInfrastructureFeature.name)).in_(
                    missing_names
                )
            )
            .group_by(func.upper(func.trim(RailwayInfrastructureFeature.name)))
        ).all()
        infra_by_name = {k: int(v) for k, v in name_rows if k}

    enriched_unresolved = []
    for m in missing_list:
        sid = m["id"]
        code = normalize_station_code(m["station_code"])
        name = normalize_station_name(m["station_name"])
        if sid not in stop_roles_by_station:
            role = "UNREFERENCED"
        elif stop_roles_by_station[sid]:
            role = "STOPPING"
        else:
            role = "PASSING_HALT"

        candidates = (infra_by_code.get(code or "", 0)) + (
            infra_by_name.get(name or "", 0)
        )
        enriched_unresolved.append(
            {
                "id": sid,
                "station_code": m["station_code"],
                "station_name": m["station_name"],
                "stop_role": role,
                "reason_unresolved": (
                    "AMBIGUOUS_INFRA_CANDIDATES"
                    if candidates > 1
                    else "NO_VERIFIED_COORDINATE_MATCH"
                ),
                "candidate_count": candidates,
            }
        )

    start = (page - 1) * page_size
    end = start + page_size

    return {
        "total_stations": total,
        "valid_coordinates_count": valid,
        "missing_coordinates_count": audit["missing_coordinates_count"],
        "invalid_coordinates_count": audit["invalid_coordinates_count"],
        "duplicate_station_codes_count": len(audit["duplicate_station_codes"]),
        "duplicate_station_codes": audit["duplicate_station_codes"],
        "coverage_pct": coverage_pct,
        "unresolved_total": len(enriched_unresolved),
        "page": page,
        "page_size": page_size,
        "unresolved_stations": enriched_unresolved[start:end],
    }


def get_monitoring_journey_integrity(db: Session) -> dict[str, Any]:
    """Return active journey integrity metrics reusing audit_active_journeys()."""
    audit = audit_active_journeys(db)

    # Identify active RUNNING journeys with incomplete operational observations
    running_journeys = db.execute(
        select(Journey)
        .options(selectinload(Journey.train))
        .where(Journey.journey_status == "RUNNING")
        .order_by(Journey.id)
    ).scalars().all()

    incomplete_observations: list[dict[str, Any]] = []
    for j in running_journeys:
        pos = db.execute(
            select(TrainPosition)
            .where(
                TrainPosition.journey_id == j.id,
                TrainPosition.is_current.is_(True),
            )
        ).scalar_one_or_none()
        if pos is None or (
            pos.last_departed_station_id is None and pos.last_known_station_id is None
        ):
            incomplete_observations.append(
                {
                    "journey_id": j.id,
                    "train_number": j.train.train_number if j.train else None,
                    "journey_date": str(j.journey_date),
                    "reason": (
                        "NO_CURRENT_POSITION_ROW"
                        if pos is None
                        else "MISSING_STATION_REFERENCES_IN_POSITION"
                    ),
                }
            )

    return {
        **audit,
        "incomplete_observations_count": len(incomplete_observations),
        "incomplete_observations": incomplete_observations,
    }


def get_monitoring_position_errors(
    db: Session,
    *,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """
    Break down position-unavailable / stale diagnostics across active journeys,
    counting each active journey at most once.
    """
    evaluated = _evaluate_active_journeys(db, now_utc=now_utc)
    counts: dict[str, int] = {cat: 0 for cat in POSITION_ERROR_CATEGORIES}
    affected_by_category: dict[str, list[dict[str, Any]]] = {
        cat: [] for cat in POSITION_ERROR_CATEGORIES
    }

    for r in evaluated:
        status = r["position_status"]
        method = r["approximation_method"]
        bucket: str | None = None
        if status == "POSITION_STALE":
            bucket = "POSITION_STALE"
        elif status == "POSITION_UNAVAILABLE":
            if method in counts:
                bucket = method
            elif method == "NOT_STARTED":
                # YET_TO_START is expected, not a position failure
                bucket = None
            else:
                bucket = "NO_POSITION_EVIDENCE"

        if bucket is not None:
            counts[bucket] += 1
            affected_by_category[bucket].append(
                {
                    "journey_id": r["journey_id"],
                    "train_number": r["train_number"],
                    "train_name": r["train_name"],
                    "journey_date": r["journey_date"],
                    "approximation_method": method,
                }
            )

    # Include recent failed scrapes count from ScrapeExecutionLog (separate operational metric)
    scrape_failed_count = db.execute(
        select(func.count(ScrapeExecutionLog.id)).where(
            ScrapeExecutionLog.status == "FAILED"
        )
    ).scalar_one()
    counts["SCRAPE_FAILED"] = int(scrape_failed_count or 0)

    return {
        "total_active_journeys": len(evaluated),
        "breakdown": [
            {
                "category": cat,
                "count": counts[cat],
                "affected_journeys": affected_by_category[cat],
            }
            for cat in POSITION_ERROR_CATEGORIES
        ],
    }
