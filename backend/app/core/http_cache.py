"""
Lightweight HTTP caching & ETag helpers for static/semi-static read-only API endpoints.

Never use these helpers for live train positions, running status, POST searches,
health probes, authenticated/admin routes, or user-specific responses.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import Request, Response


def build_cache_control(
    *,
    max_age: int,
    s_maxage: int | None = None,
    stale_while_revalidate: int | None = None,
) -> str:
    """Build a public Cache-Control header value for safe static/reference GET responses."""
    parts = ["public", f"max-age={max(0, int(max_age))}"]
    if s_maxage is not None:
        parts.append(f"s-maxage={max(0, int(s_maxage))}")
    if stale_while_revalidate is not None:
        parts.append(f"stale-while-revalidate={max(0, int(stale_while_revalidate))}")
    return ", ".join(parts)


def compute_etag(body: bytes) -> str:
    """Compute a compact weak ETag from serialized JSON response bytes."""
    digest = hashlib.sha256(body).hexdigest()[:16]
    return f'W/"{digest}"'


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    if not if_none_match:
        return False
    target_norm = etag.removeprefix("W/").strip()
    for candidate in if_none_match.split(","):
        raw = candidate.strip()
        if raw == "*":
            return True
        if raw.removeprefix("W/").strip() == target_norm:
            return True
    return False


def json_response_with_cache(
    payload: Any,
    *,
    request: Request | None = None,
    max_age: int,
    s_maxage: int | None = None,
    stale_while_revalidate: int | None = None,
) -> Response:
    """
    Serialize payload to compact JSON bytes once, emit Cache-Control + ETag + Vary,
    and return 304 Not Modified when the client's If-None-Match header matches.
    """
    body = json.dumps(
        payload,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")
    etag = compute_etag(body)
    cache_control = build_cache_control(
        max_age=max_age,
        s_maxage=s_maxage,
        stale_while_revalidate=stale_while_revalidate,
    )
    headers = {
        "Cache-Control": cache_control,
        "ETag": etag,
        "Vary": "Accept-Encoding",
    }

    if request is not None and _etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)

    return Response(
        content=body,
        media_type="application/json",
        headers=headers,
    )
