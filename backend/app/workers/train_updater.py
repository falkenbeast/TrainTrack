from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
import logging
import threading
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.core.database import SessionLocal
from app.models.journey import Journey
from app.models.scrape_log import ScrapeExecutionLog
from app.models.train import Train
from app.scrapers.ntes_scraper import scrape_train
from app.services.ntes_ingestion_service import ingest_ntes_payload
from app.services.position_service import persist_estimated_position
from app.tracking.position_estimator import estimate_journey_position
from app.utils.date_utils import to_ist


logger = logging.getLogger("traintrack.workers.train_updater")

EXCLUDED_JOURNEY_STATUSES = {"COMPLETED", "CANCELLED"}


def select_eligible_journeys(
    db: Session,
    max_journeys: int = settings.NTES_MAX_JOURNEYS_PER_CYCLE,
    now_utc: datetime | None = None,
) -> list[tuple[str, date]]:
    """
    Select active journeys eligible for automated NTES refresh using
    Asia/Kolkata operational dates.

    Priority order:
      1. RUNNING journeys
      2. Journeys approaching scheduled first departure
      3. Other eligible active-window journeys
    Excludes COMPLETED, CANCELLED, inactive trains, and out-of-window dates.
    """
    current_utc = now_utc or datetime.now(timezone.utc)
    today_ist = to_ist(current_utc).date()
    min_date = today_ist - timedelta(days=2)
    max_date = today_ist + timedelta(days=1)

    stmt = (
        select(Journey, Train.train_number)
        .join(Train, Journey.train_id == Train.id)
        .where(
            Train.is_active.is_(True),
            Train.train_number.is_not(None),
            Train.train_number != "",
            Journey.journey_status.not_in(EXCLUDED_JOURNEY_STATUSES),
            Journey.journey_date >= min_date,
            Journey.journey_date <= max_date,
        )
    )
    rows = db.execute(stmt).all()

    departure_window_start = current_utc - timedelta(hours=1)
    departure_window_end = current_utc + timedelta(
        hours=settings.NTES_UPCOMING_DEPARTURE_WINDOW_HOURS
    )

    def _priority_key(row: tuple[Journey, str]) -> tuple[int, datetime]:
        journey, _ = row
        if journey.journey_status == "RUNNING":
            tier = 0
        elif (
            journey.scheduled_first_departure_at is not None
            and departure_window_start
            <= journey.scheduled_first_departure_at
            <= departure_window_end
        ):
            tier = 1
        else:
            tier = 2

        scraped_ts = journey.last_scraped_at or datetime.min.replace(tzinfo=timezone.utc)
        return (tier, scraped_ts)

    ordered = sorted(rows, key=_priority_key)[:max_journeys]
    return [
        (train_number.strip(), journey.journey_date)
        for journey, train_number in ordered
        if train_number and train_number.strip()
    ]


def _classify_refresh_error(error: Exception) -> str:
    msg = str(error).lower()
    if any(
        token in msg
        for token in (
            "did not finish loading",
            "timeout",
            "net::",
            "connection",
            "did not return a journey panel",
            "was not returned by ntes",
            "no station records could be extracted",
        )
    ):
        return "UNAVAILABLE"
    return "FAILED"


def _classify_scrape_error_category(error: Exception) -> str:
    msg = str(error).lower()
    if "timeout" in msg or "did not finish loading" in msg:
        return "TIMEOUT"
    if "did not return a journey panel" in msg or "was not returned by ntes" in msg:
        return "NO_PANEL"
    if "no station records" in msg:
        return "NO_STATIONS"
    if "net::" in msg or "connection" in msg:
        return "NETWORK_ERROR"
    return type(error).__name__.upper()[:60]


def _record_scrape_log(
    session_factory: Callable[[], Session],
    *,
    train_number: str,
    journey_date: date,
    trigger_source: str,
    status: str,
    source_complete: bool,
    error_category: str | None = None,
    duration_ms: int | None = None,
) -> None:
    log_db = session_factory()
    try:
        log_db.add(
            ScrapeExecutionLog(
                train_number=train_number,
                journey_date=journey_date,
                trigger_source=trigger_source,
                status=status,
                source_complete=source_complete,
                error_category=error_category,
                duration_ms=duration_ms,
            )
        )
        log_db.commit()
    except Exception:
        log_db.rollback()
    finally:
        log_db.close()


def refresh_single_journey(
    train_number: str,
    journey_date: date,
    *,
    session_factory: Callable[[], Session] = SessionLocal,
    scraper_fn: Callable[[str, str], dict[str, Any]] = scrape_train,
) -> dict[str, Any]:
    """
    Refresh one journey using an independent SQLAlchemy Session so background
    jobs never share sessions across operations.
    """
    started = time.monotonic()
    try:
        raw_payload = scraper_fn(train_number, journey_date.isoformat())
    except Exception as error:
        outcome = _classify_refresh_error(error)
        duration_ms = int((time.monotonic() - started) * 1000)
        logger.warning(
            "Scheduled refresh %s for %s on %s: %s",
            outcome,
            train_number,
            journey_date.isoformat(),
            type(error).__name__,
        )
        _record_scrape_log(
            session_factory,
            train_number=train_number,
            journey_date=journey_date,
            trigger_source="SCHEDULER",
            status=outcome,
            source_complete=False,
            error_category=_classify_scrape_error_category(error),
            duration_ms=duration_ms,
        )
        return {
            "train_number": train_number,
            "journey_date": journey_date.isoformat(),
            "outcome": outcome,
        }

    if not isinstance(raw_payload, dict) or not raw_payload:
        duration_ms = int((time.monotonic() - started) * 1000)
        _record_scrape_log(
            session_factory,
            train_number=train_number,
            journey_date=journey_date,
            trigger_source="SCHEDULER",
            status="UNAVAILABLE",
            source_complete=False,
            error_category="EMPTY_PAYLOAD",
            duration_ms=duration_ms,
        )
        return {
            "train_number": train_number,
            "journey_date": journey_date.isoformat(),
            "outcome": "UNAVAILABLE",
        }

    db = session_factory()
    try:
        ingested = ingest_ntes_payload(db, raw_payload, commit=True)

        # Estimate and persist geographical position independently after ingestion
        try:
            journey = db.get(Journey, ingested["journey_id"])
            if journey is not None:
                estimate = estimate_journey_position(db, journey)
                persist_estimated_position(db, journey, estimate)
                db.commit()
        except Exception as est_error:
            db.rollback()
            logger.warning(
                "Position estimation skipped for %s on %s: %s",
                train_number,
                journey_date.isoformat(),
                type(est_error).__name__,
            )

        j_status = str(raw_payload.get("journey_status") or "").upper()
        has_cur = bool(raw_payload.get("current_position"))
        source_complete = has_cur or j_status in ("COMPLETED", "YET_TO_START", "CANCELLED")
        duration_ms = int((time.monotonic() - started) * 1000)
        _record_scrape_log(
            session_factory,
            train_number=train_number,
            journey_date=journey_date,
            trigger_source="SCHEDULER",
            status="SUCCESS" if source_complete else "INCOMPLETE",
            source_complete=source_complete,
            error_category=None if source_complete else "MISSING_CURRENT_POSITION",
            duration_ms=duration_ms,
        )

        return {
            "train_number": train_number,
            "journey_date": journey_date.isoformat(),
            "outcome": "SUCCESS",
        }
    except (SQLAlchemyError, ValueError, Exception) as error:
        logger.error(
            "Scheduled persistence failed for %s on %s: %s",
            train_number,
            journey_date.isoformat(),
            type(error).__name__,
        )
        duration_ms = int((time.monotonic() - started) * 1000)
        _record_scrape_log(
            session_factory,
            train_number=train_number,
            journey_date=journey_date,
            trigger_source="SCHEDULER",
            status="FAILED",
            source_complete=False,
            error_category="DB_PERSISTENCE_ERROR",
            duration_ms=duration_ms,
        )
        return {
            "train_number": train_number,
            "journey_date": journey_date.isoformat(),
            "outcome": "FAILED",
        }
    finally:
        db.close()


def run_refresh_cycle(
    *,
    max_journeys: int | None = None,
    request_delay_seconds: float | None = None,
    session_factory: Callable[[], Session] = SessionLocal,
    scraper_fn: Callable[[str, str], dict[str, Any]] = scrape_train,
    sleep_fn: Callable[[float], None] = time.sleep,
    stop_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Execute one sequential NTES refresh cycle across eligible journeys."""
    started_at = datetime.now(timezone.utc)
    limit = (
        max_journeys
        if max_journeys is not None
        else settings.NTES_MAX_JOURNEYS_PER_CYCLE
    )
    delay = (
        request_delay_seconds
        if request_delay_seconds is not None
        else settings.NTES_REQUEST_DELAY_SECONDS
    )

    eligible: list[tuple[str, date]] = []
    db = session_factory()
    try:
        eligible = select_eligible_journeys(db, max_journeys=limit, now_utc=started_at)
    except SQLAlchemyError as error:
        logger.error("Failed to query eligible journeys: %s", type(error).__name__)
        finished_at = datetime.now(timezone.utc)
        return {
            "started_at": started_at.isoformat(),
            "finished_at": finished_at.isoformat(),
            "duration_seconds": round((finished_at - started_at).total_seconds(), 3),
            "journeys_processed": 0,
            "successful_refreshes": 0,
            "failed_refreshes": 1,
            "unavailable_responses": 0,
        }
    finally:
        db.close()

    successful = 0
    failed = 0
    unavailable = 0
    processed = 0

    for idx, (train_number, j_date) in enumerate(eligible):
        if stop_event is not None and stop_event.is_set():
            break

        result = refresh_single_journey(
            train_number,
            j_date,
            session_factory=session_factory,
            scraper_fn=scraper_fn,
        )
        processed += 1

        if result["outcome"] == "SUCCESS":
            successful += 1
        elif result["outcome"] == "UNAVAILABLE":
            unavailable += 1
        else:
            failed += 1

        if idx < len(eligible) - 1 and delay > 0:
            if stop_event is not None:
                if stop_event.wait(delay):
                    break
            else:
                sleep_fn(delay)

    finished_at = datetime.now(timezone.utc)
    duration = round((finished_at - started_at).total_seconds(), 3)

    summary = {
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "duration_seconds": duration,
        "journeys_processed": processed,
        "successful_refreshes": successful,
        "failed_refreshes": failed,
        "unavailable_responses": unavailable,
    }
    logger.info(
        "NTES refresh cycle complete: processed=%d success=%d unavailable=%d failed=%d duration=%.2fs",
        processed,
        successful,
        unavailable,
        failed,
        duration,
    )
    return summary
