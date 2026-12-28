"""
Central weekly train-catalogue verification scheduler (TrainTrack).

Design:
- Single central asyncio background scheduler (default: every 7 days).
- Uses a PostgreSQL session advisory lock (pg_try_advisory_lock) so multiple
  application workers never run duplicate verification jobs concurrently.
- Configurable via env:
    CATALOGUE_VERIFY_SCHEDULER_ENABLED (default: true)
    CATALOGUE_VERIFY_INTERVAL_SECONDS (default: 604800 = 7 days)
- Records run health, timestamps, outcomes, and errors without failing startup
  or overwriting good catalogue data when an external source is unavailable.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import logging
import os
from typing import Any

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import text

from app.core.database import SessionLocal
from app.services.catalogue_audit_service import run_full_catalogue_audit

logger = logging.getLogger("traintrack.workers.catalogue_verification")

# Stable arbitrary 64-bit advisory lock ID reserved for TrainTrack catalogue verification.
ADVISORY_LOCK_ID = 738492014412
DEFAULT_INTERVAL_SECONDS = 7 * 24 * 60 * 60  # Weekly (604,800s)


def _run_locked_verification() -> dict[str, Any]:
    db = SessionLocal()
    locked = False
    try:
        locked = bool(
            db.execute(
                text("SELECT pg_try_advisory_lock(:lid)"),
                {"lid": ADVISORY_LOCK_ID},
            ).scalar()
        )
        if not locked:
            return {"status": "SKIPPED_LOCK_HELD"}
        report = run_full_catalogue_audit(
            db,
            apply_corrections=True,
            allow_live_fetch=True,
        )
        return {"status": "COMPLETED", "report": report}
    finally:
        if locked:
            try:
                db.execute(
                    text("SELECT pg_advisory_unlock(:lid)"),
                    {"lid": ADVISORY_LOCK_ID},
                )
            except Exception:
                pass
        db.close()


class CatalogueVerificationScheduler:
    """Single-instance weekly scheduler for catalogue accuracy verification."""

    def __init__(self, interval_seconds: int | None = None) -> None:
        env_interval = os.getenv("CATALOGUE_VERIFY_INTERVAL_SECONDS")
        self.interval_seconds = (
            interval_seconds
            if interval_seconds is not None
            else (int(env_interval) if env_interval and env_interval.isdigit() else DEFAULT_INTERVAL_SECONDS)
        )
        self.enabled = os.getenv("CATALOGUE_VERIFY_SCHEDULER_ENABLED", "true").lower() != "false"
        self._task: asyncio.Task[None] | None = None
        self._stop_event: asyncio.Event | None = None
        self._last_run_at: str | None = None
        self._last_status: str = "IDLE"
        self._last_error: str | None = None
        self._next_run_at: str | None = None
        self._last_summary: dict[str, Any] | None = None

    async def start(self) -> bool:
        if not self.enabled:
            logger.info("Catalogue verification scheduler disabled by config.")
            return False
        if self._task is not None and not self._task.done():
            return False
        self._stop_event = asyncio.Event()
        self._next_run_at = (
            datetime.now(timezone.utc) + timedelta(seconds=self.interval_seconds)
        ).isoformat()
        self._task = asyncio.create_task(self._loop(), name="catalogue-verification-scheduler")
        logger.info("Catalogue verification scheduler started (interval=%ds).", self.interval_seconds)
        return True

    async def stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None and not self._task.done():
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except asyncio.TimeoutError:
                self._task.cancel()
        self._task = None
        self._next_run_at = None

    async def run_once(self) -> dict[str, Any]:
        self._last_status = "RUNNING"
        try:
            result = await run_in_threadpool(_run_locked_verification)
            self._last_run_at = datetime.now(timezone.utc).isoformat()
            self._last_status = result["status"]
            self._last_error = None
            rep = result.get("report")
            if rep:
                self._last_summary = {
                    "total_examined": rep["total_examined"],
                    "verified_matches": rep["verified_matches"],
                    "corrected_count": rep["corrected_count"],
                    "conflicting_count": rep["conflicting_count"],
                    "insufficient_evidence_count": rep["insufficient_evidence_count"],
                    "source_status": rep["source_status"],
                }
            return result
        except Exception as err:
            self._last_run_at = datetime.now(timezone.utc).isoformat()
            self._last_status = "FAILED"
            self._last_error = f"{type(err).__name__}: {err}"
            logger.warning("Catalogue verification run failed: %s", type(err).__name__)
            return {"status": "FAILED", "error": self._last_error}

    async def _loop(self) -> None:
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=self.interval_seconds,
                )
                break
            except asyncio.TimeoutError:
                pass
            if self._stop_event.is_set():
                break
            await self.run_once()
            self._next_run_at = (
                datetime.now(timezone.utc) + timedelta(seconds=self.interval_seconds)
            ).isoformat()

    def get_health(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "interval_seconds": self.interval_seconds,
            "interval_days": round(self.interval_seconds / 86400, 1),
            "last_run_at": self._last_run_at,
            "next_run_at": self._next_run_at,
            "last_status": self._last_status,
            "last_error": self._last_error,
            "last_summary": self._last_summary,
        }


catalogue_verification_scheduler = CatalogueVerificationScheduler()
