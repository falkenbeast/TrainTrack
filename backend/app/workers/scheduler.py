import asyncio
from datetime import datetime, timedelta, timezone
import logging
import threading
from typing import Any

from fastapi.concurrency import run_in_threadpool

from app.config import settings
from app.workers.train_updater import run_refresh_cycle


logger = logging.getLogger("traintrack.workers.scheduler")


class NTESScheduler:
    """
    Centralized single-process asyncio scheduler for periodic NTES refreshes.

    Runs refresh cycles in a threadpool so the FastAPI event loop stays
    non-blocking, prevents duplicate instances within a process, and shuts
    down cleanly without interrupting active database transactions.
    """

    def __init__(self, interval_seconds: int | None = None) -> None:
        self.interval_seconds = (
            interval_seconds
            if interval_seconds is not None
            else settings.NTES_REFRESH_INTERVAL_SECONDS
        )
        self._task: asyncio.Task[None] | None = None
        self._async_stop_event: asyncio.Event | None = None
        self._thread_stop_event = threading.Event()
        self._running = False
        self._currently_running = False
        self._total_cycles = 0
        self._last_run_at: datetime | None = None
        self._last_successful_run_at: datetime | None = None
        self._last_failed_run_at: datetime | None = None
        self._next_run_at: datetime | None = None
        self._last_duration_seconds: float | None = None
        self._last_cycle_stats: dict[str, int] = {
            "journeys_processed": 0,
            "successful_refreshes": 0,
            "failed_refreshes": 0,
            "unavailable_responses": 0,
        }

    async def start(self) -> bool:
        """Start the scheduler if not already running. Returns True if started."""
        if self._task is not None and not self._task.done():
            logger.debug("NTES scheduler already running; skipping duplicate start.")
            return False

        self._async_stop_event = asyncio.Event()
        self._thread_stop_event.clear()
        self._running = True
        self._next_run_at = datetime.now(timezone.utc) + timedelta(
            seconds=self.interval_seconds
        )
        self._task = asyncio.create_task(self._run_loop(), name="ntes-scheduler")
        logger.info(
            "NTES scheduler started (interval=%ds).",
            self.interval_seconds,
        )
        return True

    async def stop(self, timeout: float = 10.0) -> None:
        """Signal the scheduler to stop and wait for clean completion."""
        if self._task is None:
            self._running = False
            self._next_run_at = None
            return

        self._thread_stop_event.set()
        if self._async_stop_event is not None:
            self._async_stop_event.set()

        if not self._task.done():
            try:
                await asyncio.wait_for(self._task, timeout=timeout)
            except asyncio.TimeoutError:
                self._task.cancel()
                try:
                    await self._task
                except asyncio.CancelledError:
                    pass

        self._task = None
        self._running = False
        self._next_run_at = None
        logger.info("NTES scheduler stopped.")

    async def run_once(self) -> dict[str, Any]:
        """Execute a single refresh cycle in the threadpool and update metrics."""
        self._currently_running = True
        try:
            summary = await run_in_threadpool(
                run_refresh_cycle,
                stop_event=self._thread_stop_event,
            )
            now_utc = datetime.now(timezone.utc)
            self._total_cycles += 1
            self._last_run_at = now_utc
            if summary.get("failed_refreshes", 0) > 0 and summary.get("successful_refreshes", 0) == 0:
                self._last_failed_run_at = now_utc
            else:
                self._last_successful_run_at = now_utc
                if summary.get("failed_refreshes", 0) > 0:
                    self._last_failed_run_at = now_utc
            self._last_duration_seconds = summary["duration_seconds"]
            self._last_cycle_stats = {
                "journeys_processed": summary["journeys_processed"],
                "successful_refreshes": summary["successful_refreshes"],
                "failed_refreshes": summary["failed_refreshes"],
                "unavailable_responses": summary["unavailable_responses"],
            }
            return summary
        except Exception:
            self._last_failed_run_at = datetime.now(timezone.utc)
            raise
        finally:
            self._currently_running = False

    async def _run_loop(self) -> None:
        assert self._async_stop_event is not None
        try:
            while not self._async_stop_event.is_set():
                try:
                    await asyncio.wait_for(
                        self._async_stop_event.wait(),
                        timeout=self.interval_seconds,
                    )
                    break
                except asyncio.TimeoutError:
                    pass

                if self._async_stop_event.is_set():
                    break

                await self.run_once()
                self._next_run_at = datetime.now(timezone.utc) + timedelta(
                    seconds=self.interval_seconds
                )
        except asyncio.CancelledError:
            raise
        finally:
            self._running = False

    def get_status(self) -> dict[str, Any]:
        """Return current scheduler status and latest execution metrics."""
        return {
            "enabled": settings.NTES_SCHEDULER_ENABLED,
            "running": self._running,
            "currently_running": self._currently_running,
            "interval_seconds": self.interval_seconds,
            "total_cycles": self._total_cycles,
            "last_run_at": self._last_run_at.isoformat() if self._last_run_at else None,
            "last_successful_run_at": (
                self._last_successful_run_at.isoformat()
                if self._last_successful_run_at
                else None
            ),
            "last_failed_run_at": (
                self._last_failed_run_at.isoformat()
                if self._last_failed_run_at
                else None
            ),
            "next_run_at": self._next_run_at.isoformat() if self._next_run_at else None,
            "last_duration_seconds": self._last_duration_seconds,
            **self._last_cycle_stats,
        }


ntes_scheduler = NTESScheduler()
