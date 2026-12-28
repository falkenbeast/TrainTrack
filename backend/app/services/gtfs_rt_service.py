"""
Central backend GTFS-RT consumer for Transit Radar (Bengawalk).

Feed: https://gtfs-ir.transit.bengawalk.com/rt/feed/rt.pb
Attribution: "Source: Transit Radar, Bengawalk" -> https://transit.bengawalk.com (ODbL-1.0)

Design constraints:
- Single shared backend consumer with a minimum 60-second poll interval.
- Pure-Python protobuf wire decoder (no extra native/third-party dependency).
- Never fabricates missing positions, delays, or alerts.
- Retains the last valid snapshot (marked stale) when a refresh fails.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import struct
import threading
import time
from typing import Any
import urllib.error
import urllib.request

logger = logging.getLogger("traintrack.services.gtfs_rt")

GTFS_RT_FEED_URL = "https://gtfs-ir.transit.bengawalk.com/rt/feed/rt.pb"
MIN_POLL_INTERVAL_SECONDS = 60.0
REQUEST_TIMEOUT_SECONDS = 12.0

TRANSIT_RADAR_ATTRIBUTION: dict[str, str] = {
    "name": "Transit Radar, Bengawalk",
    "url": "https://transit.bengawalk.com",
    "license": "ODbL-1.0",
    "label": "Source: Transit Radar, Bengawalk",
}


# ---------------------------------------------------------------------------
# Minimal protobuf wire-format decoder for GTFS-RT FeedMessage
# ---------------------------------------------------------------------------

def _read_varint(buf: bytes, idx: int, end: int) -> tuple[int, int]:
    val = 0
    shift = 0
    while idx < end:
        b = buf[idx]
        idx += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, idx
        shift += 7
        if shift > 70:
            raise ValueError("Malformed protobuf varint.")
    raise ValueError("Truncated protobuf varint.")


def _parse_fields(buf: bytes, start: int = 0, end: int | None = None) -> list[tuple[int, int, Any]]:
    limit = len(buf) if end is None else end
    i = start
    fields: list[tuple[int, int, Any]] = []
    while i < limit:
        tag, i = _read_varint(buf, i, limit)
        field_num = tag >> 3
        wire_type = tag & 0x07
        if field_num == 0:
            raise ValueError("Invalid protobuf field number 0.")
        if wire_type == 0:  # varint
            val, i = _read_varint(buf, i, limit)
            fields.append((field_num, wire_type, val))
        elif wire_type == 1:  # 64-bit
            if i + 8 > limit:
                raise ValueError("Truncated 64-bit protobuf field.")
            fields.append((field_num, wire_type, buf[i : i + 8]))
            i += 8
        elif wire_type == 2:  # length-delimited
            length, i = _read_varint(buf, i, limit)
            if i + length > limit:
                raise ValueError("Truncated length-delimited protobuf field.")
            fields.append((field_num, wire_type, buf[i : i + length]))
            i += length
        elif wire_type == 5:  # 32-bit
            if i + 4 > limit:
                raise ValueError("Truncated 32-bit protobuf field.")
            fields.append((field_num, wire_type, buf[i : i + 4]))
            i += 4
        else:
            raise ValueError(f"Unsupported protobuf wire type: {wire_type}")
    return fields


def _to_signed_int(val: int) -> int:
    # Protobuf int32/int64 negative values are encoded as 10-byte two's complement varints.
    if val >= (1 << 63):
        return val - (1 << 64)
    return val


def _decode_str(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace").strip()


def _parse_trip_descriptor(raw: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for fn, wt, val in _parse_fields(raw):
        if fn == 1 and wt == 2:
            out["trip_id"] = _decode_str(val)
        elif fn == 2 and wt == 2:
            out["start_time"] = _decode_str(val)
        elif fn == 3 and wt == 2:
            out["start_date"] = _decode_str(val)
        elif fn == 5 and wt == 2:
            out["route_id"] = _decode_str(val)
    return out


def _parse_stop_time_event(raw: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for fn, wt, val in _parse_fields(raw):
        if fn == 1 and wt == 0:
            out["delay_seconds"] = _to_signed_int(val)
        elif fn == 2 and wt == 0:
            out["time"] = _to_signed_int(val)
        elif fn == 3 and wt == 0:
            out["uncertainty"] = _to_signed_int(val)
    return out


def _parse_vehicle_position(raw: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for fn, wt, val in _parse_fields(raw):
        if fn == 1 and wt == 2:
            out["trip"] = _parse_trip_descriptor(val)
        elif fn == 2 and wt == 2:
            pos: dict[str, float] = {}
            for pfn, pwt, pval in _parse_fields(val):
                if pfn == 1 and pwt == 5:
                    pos["latitude"] = round(struct.unpack("<f", pval)[0], 5)
                elif pfn == 2 and pwt == 5:
                    pos["longitude"] = round(struct.unpack("<f", pval)[0], 5)
                elif pfn == 3 and pwt == 5:
                    pos["bearing"] = round(struct.unpack("<f", pval)[0], 1)
                elif pfn == 5 and pwt == 5:
                    pos["speed_mps"] = round(struct.unpack("<f", pval)[0], 2)
            out["position"] = pos
        elif fn == 3 and wt == 0:
            out["current_stop_sequence"] = int(val)
        elif fn == 4 and wt == 0:
            out["current_status"] = int(val)
        elif fn == 5 and wt == 0:
            out["timestamp"] = int(val)
        elif fn == 7 and wt == 2:
            out["stop_id"] = _decode_str(val)
        elif fn == 8 and wt == 2:
            desc: dict[str, str] = {}
            for dfn, dwt, dval in _parse_fields(val):
                if dfn == 1 and dwt == 2:
                    desc["id"] = _decode_str(dval)
                elif dfn == 2 and dwt == 2:
                    desc["label"] = _decode_str(dval)
            out["vehicle"] = desc
    return out


def _parse_trip_update(raw: bytes) -> dict[str, Any]:
    trip: dict[str, Any] = {}
    stop_updates: list[dict[str, Any]] = []
    timestamp: int | None = None
    delay_seconds: int | None = None
    for fn, wt, val in _parse_fields(raw):
        if fn == 1 and wt == 2:
            trip = _parse_trip_descriptor(val)
        elif fn == 2 and wt == 2:
            stu: dict[str, Any] = {}
            for sfn, swt, sval in _parse_fields(val):
                if sfn == 1 and swt == 0:
                    stu["stop_sequence"] = int(sval)
                elif sfn == 2 and swt == 2:
                    stu["arrival"] = _parse_stop_time_event(sval)
                elif sfn == 3 and swt == 2:
                    stu["departure"] = _parse_stop_time_event(sval)
                elif sfn == 4 and swt == 2:
                    stu["stop_id"] = _decode_str(sval)
            if stu:
                stop_updates.append(stu)
        elif fn == 4 and wt == 0:
            timestamp = int(val)
        elif fn == 5 and wt == 0:
            delay_seconds = _to_signed_int(val)
    return {
        "trip": trip,
        "timestamp": timestamp,
        "delay_seconds": delay_seconds,
        "stop_time_updates": stop_updates,
    }


def decode_gtfs_rt_feed(payload: bytes) -> dict[str, Any]:
    """Decode a GTFS-RT FeedMessage protobuf payload into indexed train records."""
    top_fields = _parse_fields(payload)
    header_ts: int | None = None
    feed_version: str | None = None

    vehicles_by_train: dict[str, list[dict[str, Any]]] = {}
    updates_by_train: dict[str, list[dict[str, Any]]] = {}
    vehicle_count = 0
    trip_update_count = 0
    alert_count = 0

    for fn, wt, val in top_fields:
        if fn == 1 and wt == 2:
            for hfn, hwt, hval in _parse_fields(val):
                if hfn == 1 and hwt == 2:
                    feed_version = _decode_str(hval)
                elif hfn == 3 and hwt == 0:
                    header_ts = int(hval)
        elif fn == 2 and wt == 2:
            for efn, ewt, eval_ in _parse_fields(val):
                if efn == 4 and ewt == 2:
                    vehicle_count += 1
                    vp = _parse_vehicle_position(eval_)
                    tn = str(vp.get("trip", {}).get("route_id") or "").strip()
                    if tn:
                        vehicles_by_train.setdefault(tn, []).append(vp)
                elif efn == 3 and ewt == 2:
                    trip_update_count += 1
                    tu = _parse_trip_update(eval_)
                    tn = str(tu.get("trip", {}).get("route_id") or "").strip()
                    if tn:
                        updates_by_train.setdefault(tn, []).append(tu)
                elif efn == 5 and ewt == 2:
                    alert_count += 1

    return {
        "feed_version": feed_version,
        "header_timestamp": header_ts,
        "header_timestamp_iso": (
            datetime.fromtimestamp(header_ts, tz=timezone.utc).isoformat()
            if header_ts
            else None
        ),
        "vehicle_count": vehicle_count,
        "trip_update_count": trip_update_count,
        "alert_count": alert_count,
        "vehicles_by_train": vehicles_by_train,
        "updates_by_train": updates_by_train,
    }


# ---------------------------------------------------------------------------
# Single rate-limited central backend cache
# ---------------------------------------------------------------------------

class GtfsRtFeedConsumer:
    """Thread-safe central consumer enforcing MIN_POLL_INTERVAL_SECONDS."""

    def __init__(
        self,
        feed_url: str = GTFS_RT_FEED_URL,
        min_poll_interval: float = MIN_POLL_INTERVAL_SECONDS,
    ) -> None:
        self.feed_url = feed_url
        self.min_poll_interval = min_poll_interval
        self._lock = threading.Lock()
        self._last_attempt_monotonic: float = 0.0
        self._last_success_iso: str | None = None
        self._last_error: str | None = None
        self._snapshot: dict[str, Any] | None = None

    def _fetch_bytes(self) -> bytes:
        req = urllib.request.Request(
            self.feed_url,
            headers={"User-Agent": "TrainTrack-FalkenbeastLabs/1.0 (+transit-data-consumer)"},
        )
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status}")
            return resp.read()

    def get_snapshot(self, *, allow_fetch: bool = True) -> dict[str, Any]:
        now_mono = time.monotonic()
        with self._lock:
            needs_refresh = (
                self._snapshot is None
                or (now_mono - self._last_attempt_monotonic) >= self.min_poll_interval
            )
            if not allow_fetch or not needs_refresh:
                return self._build_envelope(stale=self._last_error is not None)

            # Reserve poll slot before network I/O to enforce >= 60s spacing.
            self._last_attempt_monotonic = now_mono

        try:
            raw = self._fetch_bytes()
            decoded = decode_gtfs_rt_feed(raw)
            fetched_iso = datetime.now(timezone.utc).isoformat()
            with self._lock:
                self._snapshot = decoded
                self._last_success_iso = fetched_iso
                self._last_error = None
                return self._build_envelope(stale=False)
        except Exception as err:
            logger.warning("Transit Radar GTFS-RT refresh failed: %s", type(err).__name__)
            with self._lock:
                self._last_error = f"{type(err).__name__}: {err}"
                return self._build_envelope(stale=True)

    def _build_envelope(self, *, stale: bool) -> dict[str, Any]:
        snap = self._snapshot
        return {
            "available": snap is not None,
            "stale": stale,
            "last_fetched_at": self._last_success_iso,
            "last_error": self._last_error,
            "min_poll_interval_seconds": int(self.min_poll_interval),
            "feed_version": snap["feed_version"] if snap else None,
            "header_timestamp_iso": snap["header_timestamp_iso"] if snap else None,
            "vehicle_count": snap["vehicle_count"] if snap else 0,
            "trip_update_count": snap["trip_update_count"] if snap else 0,
            "alert_count": snap["alert_count"] if snap else 0,
            "attribution": TRANSIT_RADAR_ATTRIBUTION,
            "snapshot": snap,
        }

    def get_status(self, *, allow_fetch: bool = False) -> dict[str, Any]:
        env = self.get_snapshot(allow_fetch=allow_fetch)
        return {k: v for k, v in env.items() if k != "snapshot"}

    def get_train_realtime(self, train_number: str, *, allow_fetch: bool = True) -> dict[str, Any] | None:
        cleaned = (train_number or "").strip()
        if not cleaned:
            return None
        env = self.get_snapshot(allow_fetch=allow_fetch)
        snap = env.get("snapshot")
        if not snap:
            return None

        vehicles = snap["vehicles_by_train"].get(cleaned) or []
        updates = snap["updates_by_train"].get(cleaned) or []
        if not vehicles and not updates:
            return None

        # Choose the most recent vehicle entry if multiple running dates exist.
        primary_vehicle = max(
            vehicles,
            key=lambda v: (
                v.get("trip", {}).get("start_date") or "",
                v.get("timestamp") or 0,
            ),
            default=None,
        )
        primary_update = max(
            updates,
            key=lambda u: (
                u.get("trip", {}).get("start_date") or "",
                u.get("timestamp") or 0,
            ),
            default=None,
        )

        pos = (primary_vehicle or {}).get("position") or {}
        trip = (primary_vehicle or {}).get("trip") or (primary_update or {}).get("trip") or {}
        ts = (primary_vehicle or {}).get("timestamp") or (primary_update or {}).get("timestamp")

        delay_min: int | None = None
        if primary_update and primary_update.get("delay_seconds") is not None:
            delay_min = round(primary_update["delay_seconds"] / 60)
        elif primary_update and primary_update.get("stop_time_updates"):
            last_stu = next(
                (
                    s
                    for s in reversed(primary_update["stop_time_updates"])
                    if (s.get("departure") or {}).get("delay_seconds") is not None
                    or (s.get("arrival") or {}).get("delay_seconds") is not None
                ),
                None,
            )
            if last_stu:
                ds = (last_stu.get("departure") or {}).get("delay_seconds")
                if ds is None:
                    ds = (last_stu.get("arrival") or {}).get("delay_seconds")
                if ds is not None:
                    delay_min = round(ds / 60)

        speed_kmh: float | None = None
        if pos.get("speed_mps") is not None:
            speed_kmh = round(pos["speed_mps"] * 3.6, 1)

        return {
            "source": "TRANSIT_RADAR_GTFS_RT",
            "train_number": cleaned,
            "start_date": trip.get("start_date"),
            "start_time": trip.get("start_time"),
            "label": ((primary_vehicle or {}).get("vehicle") or {}).get("label"),
            "latitude": pos.get("latitude"),
            "longitude": pos.get("longitude"),
            "bearing": pos.get("bearing"),
            "speed_kmh": speed_kmh,
            "current_stop_id": (primary_vehicle or {}).get("stop_id"),
            "current_stop_sequence": (primary_vehicle or {}).get("current_stop_sequence"),
            "delay_minutes": delay_min,
            "stop_time_update_count": len((primary_update or {}).get("stop_time_updates") or []),
            "observed_at": (
                datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
                if ts
                else env["header_timestamp_iso"]
            ),
            "stale": env["stale"],
            "active_instances": max(len(vehicles), len(updates)),
            "attribution": TRANSIT_RADAR_ATTRIBUTION,
        }


gtfs_rt_consumer = GtfsRtFeedConsumer()
