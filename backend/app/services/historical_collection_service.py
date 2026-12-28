from collections.abc import Callable
from datetime import date, timedelta
import logging
import time
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.journey import Journey
from app.scrapers.ntes_scraper import scrape_train
from app.services.journey_service import get_journey_by_train_and_date
from app.services.ntes_ingestion_service import ingest_ntes_payload
from app.services.train_service import get_train_by_number
from app.utils.date_utils import parse_journey_date
from app.utils.ntes_normalizer import normalize_train_number


logger = logging.getLogger("traintrack.services.historical")

COLLECTED = "COLLECTED"
ALREADY_COLLECTED = "ALREADY_COLLECTED"
NO_DATA_AVAILABLE = "NO_DATA_AVAILABLE"
SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
COLLECTION_FAILED = "COLLECTION_FAILED"
DRY_RUN_PENDING = "DRY_RUN_PENDING"

FINALIZED_JOURNEY_STATUSES = {"COMPLETED", "CANCELLED"}


def _get_existing_journey(
    db: Session,
    train_number: str,
    journey_date: date,
) -> Journey | None:
    train = get_train_by_number(db, train_number)
    if train is None:
        return None
    return get_journey_by_train_and_date(db, train.id, journey_date)


def _classify_scraper_error(error: Exception) -> str:
    message = str(error).lower()
    if any(
        token in message
        for token in (
            "did not finish loading",
            "timeout",
            "net::",
            "connection",
            "browser",
        )
    ):
        return SOURCE_UNAVAILABLE
    if any(
        token in message
        for token in (
            "did not return a journey panel",
            "was not returned by ntes",
            "no station records could be extracted",
        )
    ):
        return NO_DATA_AVAILABLE
    return COLLECTION_FAILED


def collect_historical_journey(
    db: Session,
    train_number: str,
    journey_date: date | str,
    *,
    dry_run: bool = False,
    refresh_incomplete: bool = False,
    scraper_fn: Callable[[str, str], dict[str, Any]] = scrape_train,
) -> dict[str, Any]:
    """
    Collect and persist a single historical journey for (train_number, journey_date).

    Reuses existing scraper, normalization, and ingest_ntes_payload() services.
    """
    norm_train = normalize_train_number(train_number)
    j_date = parse_journey_date(journey_date)
    if not norm_train or j_date is None:
        raise ValueError("Valid train_number and YYYY-MM-DD journey_date are required.")

    existing = _get_existing_journey(db, norm_train, j_date)
    if existing is not None:
        is_finalized = existing.journey_status in FINALIZED_JOURNEY_STATUSES
        if is_finalized or not refresh_incomplete:
            return {
                "train_number": norm_train,
                "journey_date": j_date.isoformat(),
                "status": ALREADY_COLLECTED,
                "journey_id": existing.id,
                "journey_status": existing.journey_status,
                "stop_count": None,
                "scraped": False,
                "message": "Journey already persisted in database.",
            }

    if dry_run:
        return {
            "train_number": norm_train,
            "journey_date": j_date.isoformat(),
            "status": DRY_RUN_PENDING,
            "journey_id": existing.id if existing else None,
            "journey_status": existing.journey_status if existing else None,
            "stop_count": None,
            "scraped": False,
            "message": "Dry-run mode: NTES scrape and persistence skipped.",
        }

    try:
        raw_payload = scraper_fn(norm_train, j_date.isoformat())
    except Exception as error:
        status = _classify_scraper_error(error)
        logger.warning(
            "NTES historical scrape for %s on %s ended with %s (%s)",
            norm_train,
            j_date.isoformat(),
            status,
            type(error).__name__,
        )
        return {
            "train_number": norm_train,
            "journey_date": j_date.isoformat(),
            "status": status,
            "journey_id": None,
            "journey_status": None,
            "stop_count": 0,
            "scraped": True,
            "message": str(error),
        }

    if not isinstance(raw_payload, dict) or not raw_payload:
        return {
            "train_number": norm_train,
            "journey_date": j_date.isoformat(),
            "status": NO_DATA_AVAILABLE,
            "journey_id": None,
            "journey_status": None,
            "stop_count": 0,
            "scraped": True,
            "message": "NTES returned an empty payload.",
        }

    try:
        ingested = ingest_ntes_payload(db, raw_payload, commit=True)
    except (SQLAlchemyError, ValueError, Exception) as error:
        logger.error(
            "Historical persistence failed for %s on %s: %s",
            norm_train,
            j_date.isoformat(),
            type(error).__name__,
        )
        return {
            "train_number": norm_train,
            "journey_date": j_date.isoformat(),
            "status": COLLECTION_FAILED,
            "journey_id": None,
            "journey_status": None,
            "stop_count": 0,
            "scraped": True,
            "message": f"Persistence failed ({type(error).__name__}).",
        }

    return {
        "train_number": norm_train,
        "journey_date": j_date.isoformat(),
        "status": COLLECTED,
        "journey_id": ingested["journey_id"],
        "journey_status": ingested["journey_status"],
        "stop_count": ingested["stop_count"],
        "scraped": True,
        "message": "Journey collected and persisted.",
    }


def collect_historical_date_range(
    db: Session,
    train_number: str,
    start_date: date | str,
    end_date: date | str,
    *,
    delay_seconds: float = 5.0,
    dry_run: bool = False,
    refresh_incomplete: bool = False,
    max_days: int = 31,
    scraper_fn: Callable[[str, str], dict[str, Any]] = scrape_train,
    sleep_fn: Callable[[float], None] = time.sleep,
    progress_callback: Callable[[dict[str, Any], dict[str, int]], None] | None = None,
) -> dict[str, Any]:
    """
    Sequentially collect historical journeys across [start_date, end_date]
    with configurable throttling, bounded range, and graceful interruption.
    """
    norm_train = normalize_train_number(train_number)
    s_date = parse_journey_date(start_date)
    e_date = parse_journey_date(end_date)

    if not norm_train or s_date is None or e_date is None:
        raise ValueError("Valid train_number, start_date, and end_date are required.")
    if s_date > e_date:
        raise ValueError("start_date must be on or before end_date.")
    if delay_seconds < 0:
        raise ValueError("delay_seconds must be non-negative.")

    total_days = (e_date - s_date).days + 1
    if total_days > max_days:
        raise ValueError(
            f"Date range ({total_days} days) exceeds max_days limit ({max_days})."
        )

    counts: dict[str, int] = {
        "collected": 0,
        "already_collected": 0,
        "no_data_available": 0,
        "source_unavailable": 0,
        "failed": 0,
        "dry_run_pending": 0,
    }
    results: list[dict[str, Any]] = []
    interrupted = False

    for offset in range(total_days):
        current_date = s_date + timedelta(days=offset)
        try:
            item = collect_historical_journey(
                db,
                norm_train,
                current_date,
                dry_run=dry_run,
                refresh_incomplete=refresh_incomplete,
                scraper_fn=scraper_fn,
            )
        except KeyboardInterrupt:
            interrupted = True
            break

        results.append(item)
        status = item["status"]
        if status == COLLECTED:
            counts["collected"] += 1
        elif status == ALREADY_COLLECTED:
            counts["already_collected"] += 1
        elif status == NO_DATA_AVAILABLE:
            counts["no_data_available"] += 1
        elif status == SOURCE_UNAVAILABLE:
            counts["source_unavailable"] += 1
        elif status == DRY_RUN_PENDING:
            counts["dry_run_pending"] += 1
        else:
            counts["failed"] += 1

        if progress_callback is not None:
            progress_callback(item, dict(counts))

        has_more = offset < total_days - 1
        if has_more and item["scraped"] and delay_seconds > 0:
            try:
                sleep_fn(delay_seconds)
            except KeyboardInterrupt:
                interrupted = True
                break

    return {
        "train_number": norm_train,
        "start_date": s_date.isoformat(),
        "end_date": e_date.isoformat(),
        "dry_run": dry_run,
        "interrupted": interrupted,
        "counts": counts,
        "results": results,
    }
