"""
Shared Train Schedule Distance Service for TrainTrack (Falkenbeast Labs).

Strict distance source hierarchy:
1. TIMETABLE_VERIFIED  — positive cumulative distance_km stored directly on
                         train_catalogue_stops (origin = 0 km).
2. JOURNEY_STOP_VERIFIED — verified recorded distance_km from NTES-ingested
                         journey_stops matched by (train_number, station_code).
3. ROUTE_ESTIMATE      — monotonic cumulative route progression scaled strictly
                         to train_catalogue.total_distance_km using ordered
                         verified stop coordinates along the train's actual
                         route sequence. Clearly flagged as estimated ('~') so
                         it is never silently mixed with verified rail distance.
4. UNAVAILABLE (None)  — returned whenever reliable distance cannot be derived.
"""

from __future__ import annotations

import math
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def fetch_verified_journey_stop_distances(
    db: Session,
    train_number: str,
) -> dict[str, float]:
    """Return latest verified NTES journey_stop distance_km keyed by uppercase station code."""
    rows = db.execute(
        text(
            """
            SELECT DISTINCT ON (UPPER(TRIM(s.station_code)))
                UPPER(TRIM(s.station_code)) AS code,
                js.distance_km
            FROM journey_stops js
            JOIN journeys j ON j.id = js.journey_id
            JOIN trains t ON t.id = j.train_id
            JOIN stations s ON s.id = js.station_id
            WHERE t.train_number = :tn
              AND js.distance_km IS NOT NULL
              AND js.distance_km >= 0
            ORDER BY UPPER(TRIM(s.station_code)), j.journey_date DESC, js.id DESC
            """
        ),
        {"tn": train_number},
    ).all()
    return {str(r[0]): float(r[1]) for r in rows if r[0]}


def enrich_stop_distances(
    db: Session,
    train_number: str,
    stops: list[dict[str, Any]],
    total_distance_km: float | None,
) -> dict[str, Any]:
    """
    Mutate each stop dict in-place with honest `distance_km` and `distance_source`.
    Returns summary metadata about coverage and source used.
    """
    if not stops:
        return {"source": "UNAVAILABLE", "covered_stops": 0, "total_stops": 0}

    # Priority 1: Check existing positive timetable stop distances
    pos_timetable = sum(
        1 for s in stops[1:] if s.get("distance_km") is not None and float(s["distance_km"]) > 0
    )
    if pos_timetable >= max(1, len(stops) // 2):
        prev = 0.0
        for idx, s in enumerate(stops):
            if idx == 0:
                s["distance_km"] = 0.0
                s["distance_source"] = "TIMETABLE_VERIFIED"
                prev = 0.0
            elif s.get("distance_km") is not None and float(s["distance_km"]) >= prev:
                val = round(float(s["distance_km"]), 1)
                s["distance_km"] = val
                s["distance_source"] = "TIMETABLE_VERIFIED"
                prev = val
            else:
                s["distance_km"] = None
                s["distance_source"] = "UNAVAILABLE"
        return {
            "source": "TIMETABLE_VERIFIED",
            "covered_stops": sum(1 for s in stops if s["distance_km"] is not None),
            "total_stops": len(stops),
        }

    # Priority 2: Verified recorded journey_stops distances (NTES history, with renamed code alias lookup)
    verified_map = fetch_verified_journey_stop_distances(db, train_number)
    if verified_map:
        _alias_lookup = {
            "MGS": "DDU", "DDU": "MGS",
            "ALD": "PRYJ", "PRYJ": "ALD",
            "BCT": "MMCT", "MMCT": "BCT",
            "CSTM": "CSMT", "CSMT": "CSTM",
            "MUV": "BSBS", "BSBS": "MUV",
            "JHS": "VGLJ", "VGLJ": "JHS",
            "HBJ": "RKMP", "RKMP": "HBJ",
            "FD": "AYC", "AYC": "FD",
            "PBH": "MBDP", "MBDP": "PBH",
        }

        def _lookup_verified(code: str) -> float | None:
            if code in verified_map:
                return verified_map[code]
            alt = _alias_lookup.get(code)
            if alt and alt in verified_map:
                return verified_map[alt]
            return None

        matched_stops = sum(
            1
            for s in stops[1:]
            if (_lookup_verified((s.get("station_code") or "").upper()) or 0) > 0
        )
        if matched_stops >= 1:
            prev = 0.0
            for idx, s in enumerate(stops):
                code = (s.get("station_code") or "").upper()
                found_km = _lookup_verified(code)
                if idx == 0:
                    s["distance_km"] = 0.0
                    s["distance_source"] = "JOURNEY_STOP_VERIFIED"
                    prev = 0.0
                elif found_km is not None and found_km >= prev:
                    val = round(found_km, 1)
                    s["distance_km"] = val
                    s["distance_source"] = "JOURNEY_STOP_VERIFIED"
                    prev = val
                else:
                    s["distance_km"] = None
                    s["distance_source"] = "UNAVAILABLE"
            return {
                "source": "JOURNEY_STOP_VERIFIED",
                "covered_stops": sum(1 for s in stops if s["distance_km"] is not None),
                "total_stops": len(stops),
            }

    # Priority 3: Ordered route-waypoint progression scaled to authoritative total_distance_km
    if total_distance_km and total_distance_km > 0:
        valid_indices = [
            i
            for i, s in enumerate(stops)
            if s.get("latitude") is not None and s.get("longitude") is not None
        ]
        if len(valid_indices) >= 2:
            cum_raw: dict[int, float] = {valid_indices[0]: 0.0}
            acc = 0.0
            for k in range(1, len(valid_indices)):
                i_prev = valid_indices[k - 1]
                i_curr = valid_indices[k]
                acc += _haversine_km(
                    float(stops[i_prev]["latitude"]),
                    float(stops[i_prev]["longitude"]),
                    float(stops[i_curr]["latitude"]),
                    float(stops[i_curr]["longitude"]),
                )
                cum_raw[i_curr] = acc

            # Only scale when waypoints actually span a sensible fraction of total_distance_km
            if acc >= total_distance_km * 0.45 and acc <= total_distance_km * 1.45:
                scale = float(total_distance_km) / acc
                prev = 0.0
                for idx, s in enumerate(stops):
                    if idx == 0:
                        s["distance_km"] = 0.0
                        s["distance_source"] = "ROUTE_ESTIMATE"
                        prev = 0.0
                    elif idx == len(stops) - 1:
                        s["distance_km"] = round(float(total_distance_km), 1)
                        s["distance_source"] = "TIMETABLE_TOTAL"
                        prev = s["distance_km"]
                    elif idx in cum_raw:
                        val = round(min(float(total_distance_km), max(prev, cum_raw[idx] * scale)), 1)
                        s["distance_km"] = val
                        s["distance_source"] = "ROUTE_ESTIMATE"
                        prev = val
                    else:
                        s["distance_km"] = None
                        s["distance_source"] = "UNAVAILABLE"
                return {
                    "source": "ROUTE_ESTIMATE",
                    "covered_stops": sum(1 for s in stops if s["distance_km"] is not None),
                    "total_stops": len(stops),
                }

        # Fallback: set ONLY exact origin (0 km) and destination (total_distance_km)
        for idx, s in enumerate(stops):
            if idx == 0:
                s["distance_km"] = 0.0
                s["distance_source"] = "TIMETABLE_TOTAL"
            elif idx == len(stops) - 1:
                s["distance_km"] = round(float(total_distance_km), 1)
                s["distance_source"] = "TIMETABLE_TOTAL"
            else:
                s["distance_km"] = None
                s["distance_source"] = "UNAVAILABLE"
        return {
            "source": "TIMETABLE_TOTAL_ONLY",
            "covered_stops": 2,
            "total_stops": len(stops),
        }

    # Priority 4: Unknown — never fabricate
    for idx, s in enumerate(stops):
        s["distance_km"] = 0.0 if idx == 0 else None
        s["distance_source"] = "ORIGIN_ZERO" if idx == 0 else "UNAVAILABLE"
    return {
        "source": "UNAVAILABLE",
        "covered_stops": 1 if stops else 0,
        "total_stops": len(stops),
    }
