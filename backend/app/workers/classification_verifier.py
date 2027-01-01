"""
Persistent background classification verifier for TrainTrack.

Design guarantees:
- Runs independently of open browser tabs inside FastAPI's lifespan loop
  (same start/stop lifecycle pattern as `catalogue_verification_scheduler`).
- Never inserts provisional/unverified trains into `train_classification_registry.json`.
- Maintains a strictly separate in-memory verified-override map keyed by
  train_number with monotonic `verification_seq` numbers so stale responses
  can NEVER overwrite newer verified classifications.
- Deduplicates concurrent jobs via `_in_flight` so the same train never runs
  duplicate verification tasks simultaneously.
- Detects updated canonical registry / alias ledger files on disk by mtime
  and reloads them automatically (picking up renumberings and category changes
  without restarting the server).
- Uses stepped retry backoff on temporary failures and never invents guesses.
- Exposes incremental updates (`since_seq`) so multiple clients stay in sync
  without manual refreshes or refetching the full 16k+ category map.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from fastapi.concurrency import run_in_threadpool

from app.config import settings
from app.services.train_classification_service import (
    APPROVED_COLOR_PALETTE,
    _CONFIG_BY_NAME,
    load_classification_registry_with_meta,
)
from app.services.train_identity_service import (
    RECHECK_BACKOFF_SECONDS,
    get_resilience_tracker,
    load_alias_ledger,
    resolve_classification_via_verified_alias,
)

logger = logging.getLogger("traintrack.workers.classification_verifier")

REGISTRY_PATH = Path(__file__).resolve().parents[2] / "data" / "train_classification_registry.json"
ALIAS_PATH = Path(__file__).resolve().parents[2] / "data" / "train_number_aliases.json"
TRUSTED_STATUSES = frozenset({"VERIFIED", "CORROBORATED", "CONFLICT_RESOLVED"})


class ClassificationVerifierWorker:
    """Single-flight background verifier for provisional/unresolved live trains."""

    def __init__(self, interval_seconds: int | None = None) -> None:
        self.interval_seconds = (
            int(interval_seconds)
            if interval_seconds is not None
            else int(getattr(settings, "CLASSIFICATION_VERIFY_INTERVAL_SECONDS", 30) or 30)
        )
        self.enabled = bool(getattr(settings, "CLASSIFICATION_VERIFY_SCHEDULER_ENABLED", True))
        self._lock = threading.Lock()
        self._in_flight: set[str] = set()
        self._verified_overrides: dict[str, dict[str, Any]] = {}
        self._seq: int = 0
        self._task: asyncio.Task[None] | None = None
        self._stop_event: asyncio.Event | None = None
        self._cycle_count: int = 0
        self._last_cycle_at: str | None = None
        self._last_error: str | None = None
        self._last_registry_mtime: float = self._safe_mtime(REGISTRY_PATH)
        self._last_alias_mtime: float = self._safe_mtime(ALIAS_PATH)
        self._last_summary: dict[str, Any] = {}

    @staticmethod
    def _safe_mtime(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    def _reload_if_files_changed(self) -> bool:
        """Invalidate LRU caches when canonical registry or alias JSON changes on disk."""
        reg_mtime = self._safe_mtime(REGISTRY_PATH)
        alias_mtime = self._safe_mtime(ALIAS_PATH)
        reloaded = False
        if reg_mtime and reg_mtime != self._last_registry_mtime:
            load_classification_registry_with_meta.cache_clear()
            self._last_registry_mtime = reg_mtime
            reloaded = True
            logger.info("Reloaded updated classification registry from disk.")
        if alias_mtime and alias_mtime != self._last_alias_mtime:
            load_alias_ledger.cache_clear()
            self._last_alias_mtime = alias_mtime
            reloaded = True
            logger.info("Reloaded updated train-number alias ledger from disk.")
        return reloaded

    def current_seq(self) -> int:
        with self._lock:
            return self._seq

    def acquire_in_flight(self, train_number: str) -> bool:
        """Prevent duplicate concurrent verification jobs for the same train number."""
        tn = str(train_number or "").strip()
        if not tn:
            return False
        with self._lock:
            if tn in self._in_flight:
                return False
            self._in_flight.add(tn)
            return True

    def release_in_flight(self, train_number: str) -> None:
        tn = str(train_number or "").strip()
        with self._lock:
            self._in_flight.discard(tn)

    def apply_verified_override(
        self,
        train_number: str,
        entry: dict[str, Any],
        *,
        source_seq: int | None = None,
    ) -> tuple[bool, int]:
        """
        Persist a verified (never provisional) classification override outside
        the canonical registry JSON, rejecting stale writes with lower sequence.
        Returns (applied, assigned_seq).
        """
        tn = str(train_number or "").strip()
        if not tn or not isinstance(entry, dict):
            return False, self.current_seq()
        cat = entry.get("category")
        v_status = str(entry.get("verification_status") or "").upper()
        if cat not in APPROVED_COLOR_PALETTE or v_status not in TRUSTED_STATUSES:
            return False, self.current_seq()

        with self._lock:
            existing = self._verified_overrides.get(tn)
            existing_seq = int(existing.get("verification_seq", 0)) if existing else 0
            if source_seq is not None and source_seq < existing_seq:
                return False, existing_seq
            self._seq += 1
            next_seq = source_seq if (source_seq is not None and source_seq > self._seq - 1) else self._seq
            if next_seq > self._seq:
                self._seq = next_seq
            normalized = {
                **entry,
                "category": cat,
                "category_color": APPROVED_COLOR_PALETTE[cat],
                "display_category": cat,
                "service_type": entry.get("service_type") or cat,
                "category_id": entry.get("category_id") or _CONFIG_BY_NAME[cat]["category_id"],
                "verification_status": v_status,
                "is_provisional": False,
                "record_status": "VERIFIED",
                "verification_seq": next_seq,
                "verified_at": datetime.now(timezone.utc).isoformat(),
            }
            self._verified_overrides[tn] = normalized
            return True, next_seq

    def get_verified_overrides(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {k: dict(v) for k, v in self._verified_overrides.items()}

    def get_verified_overrides_since(self, since_seq: int = 0) -> tuple[dict[str, dict[str, Any]], int]:
        with self._lock:
            updates = {
                k: dict(v)
                for k, v in self._verified_overrides.items()
                if int(v.get("verification_seq", 0)) > int(since_seq)
            }
            return updates, self._seq

    def _get_due_provisional_records(self, *, force: bool = False) -> list[dict[str, Any]]:
        tracker = get_resilience_tracker()
        now_mono = time.monotonic()
        due: list[dict[str, Any]] = []
        with tracker._lock:  # noqa: SLF001 - intentional single-process coordination
            for rec in tracker._queue.values():  # noqa: SLF001
                st = str(rec.get("verification_status") or "").upper()
                if st not in ("PROVISIONAL_UNVERIFIED", "UNRESOLVED", "PENDING_VERIFICATION"):
                    continue
                tn = str(rec.get("train_number") or "").strip()
                if not tn or not tn.isdigit():
                    continue
                if force or now_mono >= float(rec.get("next_recheck_after_epoch", 0)):
                    due.append(dict(rec))
        return due

    def run_verification_cycle(
        self,
        *,
        as_of_date: date | str | None = None,
        resolver_fn: Callable[[str, dict[str, Any]], dict[str, Any] | None] | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """
        Execute one bounded, single-flight verification cycle over due
        provisional/unresolved live trains.

        Safe to run inside FastAPI's threadpool or directly from tests.
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        target_date = (
            as_of_date
            if as_of_date is not None
            else (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date().isoformat()
        )
        reloaded = self._reload_if_files_changed()
        due = self._get_due_provisional_records(force=force or reloaded)
        tracker = get_resilience_tracker()

        try:
            reg_records, reg_meta = load_classification_registry_with_meta()
            reg_version = reg_meta["classification_version"]
        except RuntimeError as exc:
            with self._lock:
                self._cycle_count += 1
                self._last_cycle_at = now_iso
                self._last_error = str(exc)
            return {"status": "REGISTRY_UNAVAILABLE", "error": str(exc), "resolved_count": 0}

        resolved_nums: list[str] = []
        still_provisional: list[str] = []
        skipped_in_flight: list[str] = []
        failed_nums: list[str] = []

        for rec in due:
            tn = str(rec.get("train_number") or "").strip()
            if not self.acquire_in_flight(tn):
                skipped_in_flight.append(tn)
                continue
            try:
                candidate: dict[str, Any] | None = None
                # 1. Check updated canonical registry
                reg_hit = reg_records.get(tn)
                if reg_hit and reg_hit.get("category") in APPROVED_COLOR_PALETTE:
                    candidate = {
                        "category": reg_hit["category"],
                        "service_type": reg_hit.get("service_type") or reg_hit["category"],
                        "service_identity": reg_hit.get("service_identity") or tn,
                        "train_name": reg_hit.get("train_name") or "",
                        "source_station_name": reg_hit.get("source_station_name") or "",
                        "destination_station_name": reg_hit.get("destination_station_name") or "",
                        "classification_source": reg_hit.get("evidence_source") or "VERIFIED_REGISTRY",
                        "verification_status": str(reg_hit.get("verification_status") or "VERIFIED").upper(),
                        "confidence": str(reg_hit.get("confidence") or "MEDIUM").upper(),
                        "registry_version": reg_version,
                    }
                # 2. Check verified date-bounded alias ledger (renumberings / category changes)
                if candidate is None:
                    alias_hit = resolve_classification_via_verified_alias(tn, as_of_date=target_date)
                    if alias_hit and alias_hit.get("category") in APPROVED_COLOR_PALETTE:
                        candidate = {
                            "category": alias_hit["category"],
                            "service_type": alias_hit.get("service_type") or alias_hit["category"],
                            "service_identity": alias_hit["service_identity"],
                            "current_train_number": alias_hit["current_train_number"],
                            "is_historical_alias": alias_hit["is_historical_alias"],
                            "train_name": alias_hit.get("canonical_name") or "",
                            "classification_source": f"VERIFIED_ALIAS:{alias_hit.get('evidence_source') or 'ALIAS_LEDGER'}",
                            "verification_status": str(alias_hit.get("verification_status") or "VERIFIED").upper(),
                            "confidence": str(alias_hit.get("confidence") or "HIGH").upper(),
                            "registry_version": reg_version,
                        }
                        for ev in alias_hit.get("detected_changes") or []:
                            tracker.record_change_event({"train_number": tn, **ev})
                # 3. Optional pluggable authoritative resolver hook
                if candidate is None and resolver_fn is not None:
                    ext = resolver_fn(tn, rec)
                    if isinstance(ext, dict) and ext.get("category") in APPROVED_COLOR_PALETTE:
                        v_st = str(ext.get("verification_status") or "").upper()
                        if v_st in TRUSTED_STATUSES:
                            candidate = {**ext, "registry_version": ext.get("registry_version") or reg_version}

                if candidate is not None:
                    applied, _seq = self.apply_verified_override(tn, candidate)
                    if applied:
                        tracker.clear_resolved(tn)
                        tracker.record_change_event(
                            {
                                "event_type": "CATEGORY_CHANGE",
                                "train_number": tn,
                                "service_identity": candidate.get("service_identity") or tn,
                                "from_category": "Others",
                                "to_category": candidate["category"],
                                "from_status": "PROVISIONAL_UNVERIFIED",
                                "to_status": candidate["verification_status"],
                                "auto_reclassified": True,
                            }
                        )
                        resolved_nums.append(tn)
                        continue

                # Temporary unresolved / awaiting evidence: keep provisional with stepped backoff
                tracker.record_unresolved(
                    train_number=tn,
                    verification_status="PROVISIONAL_UNVERIFIED",
                    reason="AWAITING_VERIFIED_CLASSIFICATION_RETRY_SCHEDULED",
                    observation=rec,
                )
                still_provisional.append(tn)
            except Exception as exc:
                logger.warning("Background verification failed for %s: %s", tn, exc)
                tracker.record_unresolved(
                    train_number=tn,
                    verification_status="PROVISIONAL_UNVERIFIED",
                    reason=f"VERIFICATION_ERROR_{type(exc).__name__}",
                    observation=rec,
                )
                failed_nums.append(tn)
            finally:
                self.release_in_flight(tn)

        summary = {
            "status": "COMPLETED",
            "cycle_at": now_iso,
            "reloaded_files": reloaded,
            "checked_count": len(due),
            "resolved_count": len(resolved_nums),
            "resolved_train_numbers": resolved_nums,
            "still_provisional_count": len(still_provisional),
            "skipped_in_flight_count": len(skipped_in_flight),
            "failed_count": len(failed_nums),
            "current_seq": self.current_seq(),
        }
        with self._lock:
            self._cycle_count += 1
            self._last_cycle_at = now_iso
            self._last_error = None
            self._last_summary = summary
        return summary

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": self.enabled,
                "running": self._task is not None and not self._task.done(),
                "interval_seconds": self.interval_seconds,
                "cycle_count": self._cycle_count,
                "in_flight_count": len(self._in_flight),
                "verified_override_count": len(self._verified_overrides),
                "current_seq": self._seq,
                "last_cycle_at": self._last_cycle_at,
                "last_error": self._last_error,
                "last_summary": dict(self._last_summary),
                "backoff_schedule_seconds": list(RECHECK_BACKOFF_SECONDS),
            }

    def reset_state(self) -> None:
        """Reset transient runtime state (used by unit tests)."""
        with self._lock:
            self._in_flight.clear()
            self._verified_overrides.clear()
            self._seq = 0
            self._cycle_count = 0
            self._last_cycle_at = None
            self._last_error = None
            self._last_summary = {}

    async def start(self) -> bool:
        if not self.enabled:
            logger.info("Classification verifier worker disabled by config.")
            return False
        if self._task is not None and not self._task.done():
            return False
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self._loop(), name="classification-verifier-worker")
        logger.info("Classification verifier worker started (interval=%ds).", self.interval_seconds)
        return True

    async def stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("Classification verifier worker stopped.")

    async def _loop(self) -> None:
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            try:
                await run_in_threadpool(self.run_verification_cycle)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.exception("Unhandled error in classification verifier loop: %s", exc)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.interval_seconds)
            except asyncio.TimeoutError:
                continue


classification_verifier = ClassificationVerifierWorker()
