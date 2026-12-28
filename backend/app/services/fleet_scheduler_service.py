"""
Stage 22.2 Progressive Fleet Ingestion Scheduler Service.

Operates independently from the 8-minute individual-train NTES scheduler.
Disabled and dry-run by default. Never triggers unauthorized external requests.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.live_map import FleetIngestionState, TrainCohortRegistry
from app.services.fleet_source_adapters import (
    ADAPTER_REGISTRY,
    check_request_governance,
    get_source_adapter,
)
from app.services.live_map_service import VALID_COHORT_GROUPS

COHORT_PRIORITY_MAP = {
    "RAJDHANI_EXPRESS": 10,
    "VANDE_BHARAT": 20,
    "VANDE_BHARAT_EXPRESS": 20,
    "TOP_100": 30,
    "TOP_500": 50,
    "TOP_1000": 100,
    "BROADER_NETWORK": 1000,
}

STALE_LOCK_MINUTES = 10


def get_or_create_fleet_state(
    db: Session,
    source_identifier: str,
) -> FleetIngestionState:
    src = (source_identifier or settings.FLEET_ACTIVE_SOURCE).strip().upper()
    row = db.execute(
        select(FleetIngestionState).where(FleetIngestionState.source_identifier == src)
    ).scalar_one_or_none()
    if row is None:
        row = FleetIngestionState(source_identifier=src)
        db.add(row)
        db.flush()
    return row


def acquire_fleet_lock(
    db: Session,
    state: FleetIngestionState,
    *,
    now_utc: datetime | None = None,
) -> bool:
    """
    Prevent overlapping fleet scheduler cycles while allowing automatic recovery
    if a previous process crashed and left is_running=True past STALE_LOCK_MINUTES.
    """
    ref_now = now_utc or datetime.now(timezone.utc)
    if state.is_running and state.last_run_started_at is not None:
        started = (
            state.last_run_started_at.replace(tzinfo=timezone.utc)
            if state.last_run_started_at.tzinfo is None
            else state.last_run_started_at.astimezone(timezone.utc)
        )
        if (ref_now - started).total_seconds() < STALE_LOCK_MINUTES * 60:
            return False

    state.is_running = True
    state.last_run_started_at = ref_now
    db.flush()
    return True


def release_fleet_lock(
    db: Session,
    state: FleetIngestionState,
    *,
    now_utc: datetime | None = None,
) -> None:
    ref_now = now_utc or datetime.now(timezone.utc)
    state.is_running = False
    state.last_run_completed_at = ref_now
    state.next_scheduled_run_at = ref_now + timedelta(
        minutes=settings.FLEET_REFRESH_INTERVAL_MINUTES
    )
    db.flush()


def record_quota_usage(
    state: FleetIngestionState,
    *,
    now_utc: datetime | None = None,
) -> None:
    ref_now = now_utc or datetime.now(timezone.utc)
    if (
        state.minute_window_start is None
        or (ref_now - state.minute_window_start).total_seconds() >= 60
    ):
        state.minute_window_start = ref_now
        state.minute_requests = 0
    if (
        state.hour_window_start is None
        or (ref_now - state.hour_window_start).total_seconds() >= 3600
    ):
        state.hour_window_start = ref_now
        state.hour_requests = 0
    state.minute_requests += 1
    state.hour_requests += 1


def compute_backoff_seconds(retry_count: int) -> int:
    exponent = max(0, retry_count - 1)
    return int(settings.FLEET_RETRY_BACKOFF_SECONDS * (2**exponent))


def select_due_cohort_trains(
    db: Session,
    *,
    cohort_groups: list[str] | None = None,
    only_active: bool = True,
    limit: int = 50,
    now_utc: datetime | None = None,
) -> list[TrainCohortRegistry]:
    """
    Select due trains ordered strictly by cohort priority_rank ASC,
    next_due_at ASC NULLS FIRST, train_number ASC, deduplicated by train_number.
    """
    ref_now = now_utc or datetime.now(timezone.utc)
    stmt = select(TrainCohortRegistry).where(
        TrainCohortRegistry.retry_count <= settings.FLEET_RETRY_LIMIT,
        or_(
            TrainCohortRegistry.next_due_at.is_(None),
            TrainCohortRegistry.next_due_at <= ref_now,
        ),
    )
    if only_active:
        stmt = stmt.where(TrainCohortRegistry.is_active.is_(True))
    if cohort_groups:
        stmt = stmt.where(TrainCohortRegistry.cohort_group.in_(cohort_groups))

    stmt = stmt.order_by(
        TrainCohortRegistry.priority_rank.asc(),
        TrainCohortRegistry.next_due_at.asc().nulls_first(),
        TrainCohortRegistry.train_number.asc(),
    ).limit(limit * 2)

    rows = db.execute(stmt).scalars().all()
    seen: set[str] = set()
    unique_rows: list[TrainCohortRegistry] = []
    for r in rows:
        if r.train_number not in seen:
            seen.add(r.train_number)
            unique_rows.append(r)
            if len(unique_rows) >= limit:
                break
    return unique_rows


def run_fleet_cycle(
    db: Session,
    *,
    source_identifier: str | None = None,
    access_method: str = "DRY_RUN",
    dry_run: bool | None = None,
    fleet_enabled: bool | None = None,
    simulate_failure_trains: set[str] | None = None,
    cohort_groups: list[str] | None = None,
    only_active: bool = True,
    limit: int = 20,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """
    Execute one guarded fleet ingestion cycle (or dry-run cycle).
    Never makes external calls when disabled or dry-run.
    """
    ref_now = now_utc or datetime.now(timezone.utc)
    src = (source_identifier or settings.FLEET_ACTIVE_SOURCE).strip().upper()
    is_dry = settings.FLEET_DRY_RUN if dry_run is None else dry_run
    is_enabled = settings.FLEET_INGESTION_ENABLED if fleet_enabled is None else fleet_enabled

    if not is_enabled and not is_dry:
        return {
            "executed": False,
            "reason": "FLEET_INGESTION_DISABLED",
            "dry_run": is_dry,
            "processed": 0,
            "succeeded": 0,
            "failed": 0,
            "blocked": 0,
        }

    state = get_or_create_fleet_state(db, src)
    if not acquire_fleet_lock(db, state, now_utc=ref_now):
        return {
            "executed": False,
            "reason": "OVERLAPPING_EXECUTION_LOCKED",
            "dry_run": is_dry,
            "processed": 0,
            "succeeded": 0,
            "failed": 0,
            "blocked": 0,
        }

    succeeded = 0
    failed = 0
    blocked = 0
    processed_trains: list[dict[str, Any]] = []

    try:
        due_rows = select_due_cohort_trains(
            db,
            cohort_groups=cohort_groups,
            only_active=only_active,
            limit=limit,
            now_utc=ref_now,
        )
        adapter = get_source_adapter(src)
        stagger_step_sec = (
            max(1, int((settings.FLEET_REFRESH_INTERVAL_MINUTES * 60) / max(len(due_rows), 1)))
            if due_rows
            else 0
        )

        for idx, row in enumerate(due_rows):
            decision = check_request_governance(
                source_identifier=src,
                access_method=access_method,
                state=state,
                cohort_row=row,
                dry_run=is_dry,
                fleet_enabled=is_enabled,
                now_utc=ref_now,
            )
            if not decision.allowed:
                blocked += 1
                state.total_blocked += 1
                row.last_status = "BLOCKED"
                row.last_error = decision.reason
                processed_trains.append(
                    {
                        "train_number": row.train_number,
                        "cohort_group": row.cohort_group,
                        "status": "BLOCKED",
                        "reason": decision.reason,
                    }
                )
                continue

            record_quota_usage(state, now_utc=ref_now)
            row.last_attempted_at = ref_now

            try:
                if simulate_failure_trains and row.train_number in simulate_failure_trains:
                    raise RuntimeError("SIMULATED_TRANSIENT_FAILURE")

                if adapter is None:
                    raise RuntimeError("UNKNOWN_SOURCE_ADAPTER")

                _obs = adapter.fetch_train_observation(
                    row.train_number, now_utc=ref_now
                )
                row.retry_count = 0
                row.last_error = None
                row.last_succeeded_at = ref_now
                row.last_status = "DRY_RUN_OK" if is_dry else "SUCCEEDED"
                # Spread next_due_at across the 15-minute window
                offset_sec = min(idx * min(stagger_step_sec, 15), 300)
                row.next_due_at = (
                    ref_now
                    + timedelta(minutes=settings.FLEET_REFRESH_INTERVAL_MINUTES)
                    + timedelta(seconds=offset_sec)
                )
                succeeded += 1
                state.total_succeeded += 1
                state.consecutive_failures = 0
                state.last_successful_ingestion_at = ref_now
                processed_trains.append(
                    {
                        "train_number": row.train_number,
                        "cohort_group": row.cohort_group,
                        "priority_rank": row.priority_rank,
                        "status": row.last_status,
                        "next_due_at": row.next_due_at.isoformat(),
                    }
                )
            except Exception as exc:
                row.retry_count += 1
                backoff = compute_backoff_seconds(row.retry_count)
                row.last_error = exc.__class__.__name__
                row.last_status = (
                    "RETRY_EXHAUSTED"
                    if row.retry_count > settings.FLEET_RETRY_LIMIT
                    else "FAILED"
                )
                row.next_due_at = ref_now + timedelta(seconds=backoff)
                failed += 1
                state.total_failed += 1
                state.consecutive_failures += 1
                state.last_error = str(exc)[:250]
                processed_trains.append(
                    {
                        "train_number": row.train_number,
                        "cohort_group": row.cohort_group,
                        "status": row.last_status,
                        "retry_count": row.retry_count,
                        "backoff_seconds": backoff,
                    }
                )
    finally:
        release_fleet_lock(db, state, now_utc=ref_now)
        db.commit()

    return {
        "executed": True,
        "source_identifier": src,
        "dry_run": is_dry,
        "processed": len(processed_trains),
        "succeeded": succeeded,
        "failed": failed,
        "blocked": blocked,
        "trains": processed_trains,
    }


def run_fleet_dry_run_simulation(
    db: Session,
    *,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """
    Non-mutating dry-run simulation over actual TrainCohortRegistry entries
    (48 Rajdhani trains) plus projected Top 100 and Top 500 capacity analysis
    without inserting fabricated catalogue records or calling external APIs.
    """
    ref_now = now_utc or datetime.now(timezone.utc)
    raj_rows = (
        db.execute(
            select(TrainCohortRegistry)
            .where(TrainCohortRegistry.cohort_group == "RAJDHANI_EXPRESS")
            .order_by(TrainCohortRegistry.priority_rank.asc(), TrainCohortRegistry.train_number.asc())
        )
        .scalars()
        .all()
    )

    per_min = settings.FLEET_MAX_REQUESTS_PER_MINUTE
    per_hr = settings.FLEET_MAX_REQUESTS_PER_HOUR
    max_in_15_min = min(per_min * settings.FLEET_REFRESH_INTERVAL_MINUTES, max(1, per_hr // 4))

    raj_schedule = []
    for idx, r in enumerate(raj_rows):
        # Distribute across the 15-minute window respecting per-minute quota
        minute_slot = idx // max(1, per_min)
        within_min_sec = (idx % max(1, per_min)) * (60 // max(1, per_min))
        scheduled_at = ref_now + timedelta(minutes=minute_slot, seconds=within_min_sec)
        raj_schedule.append(
            {
                "train_number": r.train_number,
                "cohort_group": r.cohort_group,
                "priority_rank": r.priority_rank,
                "scheduled_offset_seconds": minute_slot * 60 + within_min_sec,
                "simulated_next_due_at": (
                    scheduled_at + timedelta(minutes=settings.FLEET_REFRESH_INTERVAL_MINUTES)
                ).isoformat(),
            }
        )

    def _simulate_cohort(name: str, count: int) -> dict[str, Any]:
        fits_in_window = count <= max_in_15_min
        minutes_needed = round(count / max(1, per_min), 1)
        return {
            "cohort_name": name,
            "simulated_train_count": count,
            "max_requests_per_15m_window": max_in_15_min,
            "fits_within_15m_budget": fits_in_window,
            "estimated_minutes_at_per_min_limit": minutes_needed,
            "note": "Simulated capacity projection only; no fabricated catalogue records created.",
        }

    return {
        "dry_run": True,
        "external_requests_made": 0,
        "refresh_interval_minutes": settings.FLEET_REFRESH_INTERVAL_MINUTES,
        "rate_limits": {
            "max_concurrent_requests": settings.FLEET_MAX_CONCURRENT_REQUESTS,
            "max_requests_per_minute": per_min,
            "max_requests_per_hour": per_hr,
            "effective_15m_capacity": max_in_15_min,
        },
        "rajdhani_real_cohort": {
            "count": len(raj_rows),
            "fits_within_15m_budget": len(raj_rows) <= max_in_15_min,
            "sample_schedule": raj_schedule[:10],
        },
        "simulated_future_cohorts": [
            _simulate_cohort("TOP_100", 100),
            _simulate_cohort("TOP_500", 500),
        ],
    }


def get_fleet_scheduler_summary(
    db: Session,
    *,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    ref_now = now_utc or datetime.now(timezone.utc)
    total_registered = int(
        db.scalar(select(func.count(TrainCohortRegistry.id))) or 0
    )
    active_count = int(
        db.scalar(
            select(func.count(TrainCohortRegistry.id)).where(
                TrainCohortRegistry.is_active.is_(True)
            )
        )
        or 0
    )
    inactive_count = max(total_registered - active_count, 0)

    cohort_rows = db.execute(
        select(
            TrainCohortRegistry.cohort_group,
            func.count(TrainCohortRegistry.id).label("cnt"),
        ).group_by(TrainCohortRegistry.cohort_group)
    ).all()
    cohorts = {g: 0 for g in VALID_COHORT_GROUPS}
    for r in cohort_rows:
        cohorts[str(r.cohort_group)] = int(r.cnt or 0)

    due_trains = int(
        db.scalar(
            select(func.count(TrainCohortRegistry.id)).where(
                TrainCohortRegistry.is_active.is_(True),
                or_(
                    TrainCohortRegistry.next_due_at.is_(None),
                    TrainCohortRegistry.next_due_at <= ref_now,
                ),
            )
        )
        or 0
    )
    scheduled_trains = int(
        db.scalar(
            select(func.count(TrainCohortRegistry.id)).where(
                TrainCohortRegistry.is_active.is_(True),
                TrainCohortRegistry.next_due_at > ref_now,
            )
        )
        or 0
    )

    states = db.execute(select(FleetIngestionState)).scalars().all()
    total_succeeded = sum(s.total_succeeded for s in states)
    total_failed = sum(s.total_failed for s in states)
    total_blocked = sum(s.total_blocked for s in states)
    last_success = max(
        (s.last_successful_ingestion_at for s in states if s.last_successful_ingestion_at),
        default=None,
    )
    next_exec = min(
        (s.next_scheduled_run_at for s in states if s.next_scheduled_run_at),
        default=None,
    )

    return {
        "fleet_ingestion_enabled": bool(settings.FLEET_INGESTION_ENABLED),
        "dry_run": bool(settings.FLEET_DRY_RUN),
        "refresh_interval_minutes": settings.FLEET_REFRESH_INTERVAL_MINUTES,
        "active_source": settings.FLEET_ACTIVE_SOURCE,
        "total_registered_trains": total_registered,
        "active_cohort_trains": active_count,
        "inactive_cohort_trains": inactive_count,
        "cohorts": cohorts,
        "due_trains": due_trains,
        "scheduled_trains": scheduled_trains,
        "successful_updates": total_succeeded,
        "failed_updates": total_failed,
        "blocked_requests": total_blocked,
        "last_successful_ingestion": last_success.isoformat() if last_success else None,
        "next_scheduled_execution": next_exec.isoformat() if next_exec else None,
        "source_authorizations": {
            name: adapter.authorization_status()
            for name, adapter in ADAPTER_REGISTRY.items()
        },
        "rate_limits": {
            "max_concurrent_requests": settings.FLEET_MAX_CONCURRENT_REQUESTS,
            "max_requests_per_minute": settings.FLEET_MAX_REQUESTS_PER_MINUTE,
            "max_requests_per_hour": settings.FLEET_MAX_REQUESTS_PER_HOUR,
            "retry_limit": settings.FLEET_RETRY_LIMIT,
            "retry_backoff_seconds": settings.FLEET_RETRY_BACKOFF_SECONDS,
        },
    }
