"""Production security utilities: admin auth, rate limiting, and scrape concurrency guard."""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
import hmac
import logging
import threading
import time
from collections.abc import AsyncIterator, Callable

from fastapi import Header, HTTPException, Request, status

from app.config import settings


logger = logging.getLogger("traintrack.security")


def get_client_ip(request: Request) -> str:
    """Resolve client IP safely across Cloudflare / reverse proxies."""
    cf_ip = request.headers.get("cf-connecting-ip")
    if cf_ip and cf_ip.strip():
        return cf_ip.strip()
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for and forwarded_for.strip():
        return forwarded_for.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def require_admin_key(
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
) -> None:
    """
    Protect internal monitoring, dry-run, and privileged endpoints.

    - When ADMIN_API_KEY is configured, always require a constant-time match.
    - When ADMIN_API_KEY is blank:
        * In production: fail closed with HTTP 503 so endpoints are never left open.
        * In development: allow local access (with a debug note).
    """
    configured_key = settings.ADMIN_API_KEY.strip()
    if not configured_key:
        if settings.is_production:
            logger.error("Protected admin endpoint accessed while ADMIN_API_KEY is unset.")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Administrative authentication is not configured.",
            )
        return

    if not x_admin_key or not hmac.compare_digest(x_admin_key.strip(), configured_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Admin-Key header.",
        )


class SlidingWindowRateLimiter:
    """Bounded, thread-safe in-memory sliding-window rate limiter per client IP."""

    def __init__(self, max_keys: int = 10000) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], deque[float]] = {}
        self._max_keys = max_keys

    def check(self, scope: str, client_ip: str, limit: int, window_seconds: int = 60) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        if limit <= 0:
            return True, 0

        now = time.monotonic()
        cutoff = now - window_seconds
        key = (scope, client_ip)

        with self._lock:
            if len(self._buckets) >= self._max_keys and key not in self._buckets:
                # Evict stale buckets before accepting new keys
                stale_keys = [
                    k for k, q in self._buckets.items() if not q or q[-1] <= cutoff
                ]
                for stale_k in stale_keys:
                    self._buckets.pop(stale_k, None)
                if len(self._buckets) >= self._max_keys:
                    # Drop oldest bucket to keep memory bounded
                    oldest_key = next(iter(self._buckets))
                    self._buckets.pop(oldest_key, None)

            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= limit:
                retry_after = max(1, int(window_seconds - (now - bucket[0])) + 1)
                return False, retry_after

            bucket.append(now)
            return True, 0

    def clear(self) -> None:
        """Reset limiter state (used by automated tests)."""
        with self._lock:
            self._buckets.clear()


rate_limiter = SlidingWindowRateLimiter()


def make_rate_limit_dependency(
    scope: str,
    limit_getter: Callable[[], int],
    window_seconds: int = 60,
):
    """Create a FastAPI dependency enforcing per-IP sliding-window rate limiting."""

    def _dependency(request: Request) -> None:
        if not settings.RATE_LIMIT_ENABLED:
            return
        limit = int(limit_getter())
        client_ip = get_client_ip(request)
        allowed, retry_after = rate_limiter.check(
            scope=scope,
            client_ip=client_ip,
            limit=limit,
            window_seconds=window_seconds,
        )
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please try again shortly.",
                headers={"Retry-After": str(retry_after)},
            )

    return _dependency


# Loop-scoped semaphores so separate event loops (e.g., tests) never conflict.
_loop_semaphores: dict[int, tuple[int, asyncio.Semaphore]] = {}


def get_scrape_semaphore() -> asyncio.Semaphore:
    """Return the concurrency semaphore bound to the active asyncio event loop."""
    loop = asyncio.get_running_loop()
    loop_id = id(loop)
    capacity = max(1, min(int(settings.NTES_SCRAPE_MAX_CONCURRENCY), 4))
    cached = _loop_semaphores.get(loop_id)
    if cached is not None and cached[0] == capacity:
        return cached[1]
    sem = asyncio.Semaphore(capacity)
    if len(_loop_semaphores) > 32:
        _loop_semaphores.clear()
    _loop_semaphores[loop_id] = (capacity, sem)
    return sem


@asynccontextmanager
async def acquire_scrape_slot() -> AsyncIterator[None]:
    """Acquire a bounded Chromium scrape slot or raise HTTP 429 on timeout."""
    sem = get_scrape_semaphore()
    timeout = max(0.1, float(settings.NTES_SCRAPE_QUEUE_TIMEOUT_SECONDS))
    try:
        await asyncio.wait_for(sem.acquire(), timeout=timeout)
    except asyncio.TimeoutError:
        logger.warning("NTES scrape concurrency limit reached; rejecting request with 429.")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Live train lookup is currently busy. Please retry in a few seconds.",
            headers={"Retry-After": "5"},
        )
    try:
        yield
    finally:
        sem.release()
