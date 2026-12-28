"""
Modular Travel Tools service for TrainTrack (Falkenbeast Labs).

Reuses existing TrainCatalogue, TrainCatalogueStop, Station, StationClassification,
CatalogueRouteGeometry, analytics_service, journey_lifecycle_service, and the
central rate-limited Transit Radar GTFS-RT consumer.

Strict data-integrity rules:
- Only scheduled halt stops are used for boarding, alighting, and transfers
  (never pass-through rows where arrival == departure).
- Operating-day validation adjusts for the boarding stop's journey_day offset
  so overnight journeys validate against the train's origin departure weekday.
- Never fabricates distances, durations, minimum transfer times, historical
  punctuality, alerts, or coach compositions.
"""

from __future__ import annotations

from datetime import date, timedelta
import re
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, selectinload

from app.models.station import Station
from app.models.train_catalogue import CatalogueRouteGeometry, TrainCatalogue, TrainCatalogueStop
from app.services.analytics_service import get_single_train_performance
from app.services.distance_service import enrich_stop_distances
from app.services.gtfs_rt_service import gtfs_rt_consumer
from app.services.journey_lifecycle_service import resolve_train_lifecycle_from_db
from app.services.journey_router_service import search_unified_journeys
from app.services.route_intelligence_service import (
    _format_hhmm,
    _parse_halt_minutes,
    _parse_hhmm_minutes,
)
from app.services.train_classification_service import classify_train

TRAIN_NUMBER_RE = re.compile(r"^\d{4,6}$")
STATION_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,10}$")

# Verified historical / renamed Indian Railways station code equivalences present
# in the timetable catalogue. NEVER merge physically distinct stations (e.g. LKO vs LJN).
STATION_CODE_ALIASES: dict[str, tuple[str, ...]] = {
    "CSMT": ("CSMT", "CSTM"),
    "CSTM": ("CSTM", "CSMT"),
    "MMCT": ("MMCT", "BCT"),
    "BCT": ("BCT", "MMCT"),
    "DDU": ("DDU", "MGS"),
    "MGS": ("MGS", "DDU"),
    "PRYJ": ("PRYJ", "ALD"),
    "ALD": ("ALD", "PRYJ"),
    "BSBS": ("BSBS", "MUV"),
    "MUV": ("MUV", "BSBS"),
    "VGLJ": ("VGLJ", "JHS"),
    "JHS": ("JHS", "VGLJ"),
    "RKMP": ("RKMP", "HBJ"),
    "HBJ": ("HBJ", "RKMP"),
    "AYC": ("AYC", "FD"),
    "FD": ("FD", "AYC"),
    "MBDP": ("MBDP", "PBH"),
    "PBH": ("PBH", "MBDP"),
}

# Distinct same-city terminals used ONLY for helpful non-merging suggestions.
SAME_CITY_TERMINALS: dict[str, tuple[str, ...]] = {
    "LKO": ("LJN",),
    "LJN": ("LKO",),
    "NDLS": ("DLI", "NZM", "ANVT"),
    "DLI": ("NDLS", "NZM", "ANVT"),
    "NZM": ("NDLS", "DLI", "ANVT"),
    "ANVT": ("NDLS", "DLI", "NZM"),
    "HWH": ("SDAH", "KOAA"),
    "SDAH": ("HWH", "KOAA"),
    "KOAA": ("HWH", "SDAH"),
    "CSMT": ("DR", "LTT", "MMCT"),
    "CSTM": ("DR", "LTT", "BCT"),
    "MMCT": ("CSMT", "DR", "LTT"),
    "BCT": ("CSTM", "DR", "LTT"),
    "SBC": ("YPR",),
    "YPR": ("SBC",),
}


def parse_travel_date(raw: str | date | None) -> date | None:
    """
    Parse ISO (YYYY-MM-DD) or Indian day-first (DD-MM-YYYY / DD/MM/YYYY) dates.
    Guarantees '02-01-2027' ALWAYS resolves to 2 January 2027 (never 1 February 2027).
    """
    if raw is None:
        return None
    if isinstance(raw, date):
        return raw
    s = str(raw).strip()
    if not s:
        return None
    m_iso = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m_iso:
        return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
    m_in = re.fullmatch(r"(\d{2})[-/](\d{2})[-/](\d{4})", s)
    if m_in:
        return date(int(m_in.group(3)), int(m_in.group(2)), int(m_in.group(1)))
    raise ValueError(
        f"Invalid date format '{raw}'. Use DD-MM-YYYY or YYYY-MM-DD."
    )

WEEKDAY_ABBR = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_WEEKDAY_MAP = {
    "mon": 0,
    "monday": 0,
    "tue": 1,
    "tues": 1,
    "tuesday": 1,
    "wed": 2,
    "wednesday": 2,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "thursday": 3,
    "fri": 4,
    "friday": 4,
    "sat": 5,
    "saturday": 5,
    "sun": 6,
    "sunday": 6,
}

# SQL condition identifying scheduled halt stops (excludes pass-through rows).
_HALT_SQL_FILTER = (
    "({alias}.scheduled_arrival IS NULL OR {alias}.scheduled_departure IS NULL "
    "OR {alias}.scheduled_arrival != {alias}.scheduled_departure "
    "OR ({alias}.halt_information IS NOT NULL AND TRIM({alias}.halt_information) != ''))"
)


def _expand_station_codes(code: str) -> list[str]:
    cleaned = (code or "").strip().upper()
    if not STATION_CODE_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid station code: '{code}'.")
    return list(STATION_CODE_ALIASES.get(cleaned, (cleaned,)))


def _format_duration(minutes: int | None) -> str | None:
    if minutes is None or minutes <= 0:
        return None
    hours, mins = divmod(int(minutes), 60)
    return f"{hours}h {mins:02d}m"


def _compute_segment_duration_minutes(
    from_arr: str | None,
    from_dep: str | None,
    from_day: int | None,
    to_arr: str | None,
    to_dep: str | None,
    to_day: int | None,
) -> int | None:
    dep_m = _parse_hhmm_minutes(from_dep or from_arr)
    arr_m = _parse_hhmm_minutes(to_arr or to_dep)
    if dep_m is None or arr_m is None:
        return None

    if isinstance(from_day, int) and isinstance(to_day, int) and to_day >= from_day:
        total = (to_day - from_day) * 1440 + (arr_m - dep_m)
    else:
        total = arr_m - dep_m
        if total < 0:
            total += 1440

    if total <= 0 or total > 14400:
        return None
    return total


def _parse_running_weekdays(running_days: str | None) -> set[int] | None:
    if not running_days:
        return None
    cleaned = running_days.strip()
    if not cleaned:
        return None
    low = cleaned.lower()
    if low in ("daily", "all", "all days", "every day"):
        return {0, 1, 2, 3, 4, 5, 6}
    tokens = re.split(r"[,;/\s]+", low)
    days: set[int] = set()
    for tok in tokens:
        if tok in _WEEKDAY_MAP:
            days.add(_WEEKDAY_MAP[tok])
    return days if days else None


def evaluate_operating_day(
    running_days: str | None,
    boarding_date: date | None,
    boarding_journey_day: int | None,
) -> tuple[bool | None, str]:
    """
    Determine whether a train operates for a passenger boarding on `boarding_date`.
    Returns (runs_on_date, status_label) where status_label is one of:
    'OPERATES', 'DOES_NOT_RUN', 'UNKNOWN', 'NOT_FILTERED'.
    """
    if boarding_date is None:
        return None, "NOT_FILTERED"
    weekday_set = _parse_running_weekdays(running_days)
    if weekday_set is None:
        return None, "UNKNOWN"
    day_offset = max(0, (boarding_journey_day or 1) - 1)
    origin_date = boarding_date - timedelta(days=day_offset)
    runs = origin_date.weekday() in weekday_set
    return runs, ("OPERATES" if runs else "DOES_NOT_RUN")


def _resolve_station_names(db: Session, codes: set[str]) -> dict[str, dict[str, Any]]:
    if not codes:
        return {}
    rows = db.execute(
        select(
            Station.station_code,
            Station.station_name,
            Station.zone,
            Station.state,
            Station.latitude,
            Station.longitude,
        ).where(func.upper(func.trim(Station.station_code)).in_(list(codes)))
    ).all()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        key = str(r.station_code or "").strip().upper()
        out[key] = {
            "station_code": key,
            "station_name": r.station_name,
            "zone": None if r.zone == "?" else r.zone,
            "state": r.state,
            "latitude": r.latitude,
            "longitude": r.longitude,
        }
    return out


def _is_halt_stop(stop: TrainCatalogueStop) -> bool:
    if stop.scheduled_arrival is None or stop.scheduled_departure is None:
        return True
    if stop.scheduled_arrival != stop.scheduled_departure:
        return True
    if stop.halt_information and stop.halt_information.strip():
        return True
    return False


def _classify_payload(train_number: str, train_name: str | None) -> tuple[str, str]:
    result = classify_train(train_number=train_number, train_name=train_name)
    return result.category_name, result.category_color


# ---------------------------------------------------------------------------
# 3.2 Trains Between Stations
# ---------------------------------------------------------------------------

def find_trains_between_stations(
    db: Session,
    from_code: str,
    to_code: str,
    *,
    travel_date: date | None = None,
    category: str | None = None,
    only_running_on_date: bool = True,
    limit: int = 80,
) -> dict[str, Any]:
    """Find direct trains with scheduled halts at both origin and destination."""
    from_codes = _expand_station_codes(from_code)
    to_codes = _expand_station_codes(to_code)

    norm_from = from_code.strip().upper()
    norm_to = to_code.strip().upper()
    if set(from_codes) & set(to_codes):
        raise ValueError("Origin and destination stations must be different.")

    safe_limit = max(1, min(int(limit or 80), 150))
    halt_from = _HALT_SQL_FILTER.format(alias="s1")
    halt_to = _HALT_SQL_FILTER.format(alias="s2")
    halt_mid = _HALT_SQL_FILTER.format(alias="sm")

    sql = text(
        f"""
        SELECT
            tc.train_number,
            tc.train_name,
            tc.source_station_code,
            tc.source_station_name,
            tc.destination_station_code,
            tc.destination_station_name,
            tc.running_days,
            tc.total_distance_km,
            s1.sequence AS from_seq,
            s1.station_code AS from_code,
            s1.station_name AS from_name,
            s1.scheduled_arrival AS from_arr,
            s1.scheduled_departure AS from_dep,
            s1.journey_day AS from_day,
            s1.distance_km AS from_dist,
            s2.sequence AS to_seq,
            s2.station_code AS to_code,
            s2.station_name AS to_name,
            s2.scheduled_arrival AS to_arr,
            s2.scheduled_departure AS to_dep,
            s2.journey_day AS to_day,
            s2.distance_km AS to_dist,
            (
                SELECT COUNT(*)
                FROM train_catalogue_stops sm
                WHERE sm.train_number = tc.train_number
                  AND sm.sequence > s1.sequence
                  AND sm.sequence < s2.sequence
                  AND {halt_mid}
            ) AS intermediate_halts
        FROM train_catalogue tc
        JOIN train_catalogue_stops s1
          ON s1.train_number = tc.train_number
         AND UPPER(TRIM(s1.station_code)) = ANY(:from_codes)
         AND {halt_from}
        JOIN train_catalogue_stops s2
          ON s2.train_number = tc.train_number
         AND UPPER(TRIM(s2.station_code)) = ANY(:to_codes)
         AND s2.sequence > s1.sequence
         AND {halt_to}
        WHERE tc.is_active IS TRUE
        ORDER BY s1.scheduled_departure ASC NULLS LAST, tc.train_number ASC
        LIMIT 250
        """
    )

    rows = db.execute(
        sql,
        {"from_codes": from_codes, "to_codes": to_codes},
    ).mappings().all()

    seen_trains: set[str] = set()
    category_filter = (category or "").strip().lower()
    results: list[dict[str, Any]] = []
    excluded_by_date = 0

    for r in rows:
        tn = r["train_number"]
        if tn in seen_trains:
            continue
        seen_trains.add(tn)

        cat_name, cat_color = _classify_payload(tn, r["train_name"])
        if category_filter and category_filter != "all" and cat_name.lower() != category_filter:
            continue

        runs_on_date, op_status = evaluate_operating_day(
            r["running_days"],
            travel_date,
            r["from_day"],
        )
        if travel_date is not None and only_running_on_date and op_status == "DOES_NOT_RUN":
            excluded_by_date += 1
            continue

        duration_min = _compute_segment_duration_minutes(
            r["from_arr"],
            r["from_dep"],
            r["from_day"],
            r["to_arr"],
            r["to_dep"],
            r["to_day"],
        )

        seg_dist: float | None = None
        if (
            r["from_dist"] is not None
            and r["to_dist"] is not None
            and float(r["to_dist"]) > float(r["from_dist"])
        ):
            seg_dist = round(float(r["to_dist"]) - float(r["from_dist"]), 1)
        elif (
            r["total_distance_km"]
            and r["from_code"] == r["source_station_code"]
            and r["to_code"] == r["destination_station_code"]
        ):
            seg_dist = round(float(r["total_distance_km"]), 1)

        from_day = int(r["from_day"]) if isinstance(r["from_day"], int) else 1
        to_day = int(r["to_day"]) if isinstance(r["to_day"], int) else from_day
        day_diff = max(0, to_day - from_day)

        results.append(
            {
                "train_number": tn,
                "train_name": r["train_name"],
                "category": cat_name,
                "category_color": cat_color,
                "origin_code": r["source_station_code"],
                "origin_name": r["source_station_name"],
                "destination_code": r["destination_station_code"],
                "destination_name": r["destination_station_name"],
                "from_station": {
                    "code": r["from_code"],
                    "name": r["from_name"],
                    "scheduled_arrival": _format_hhmm(r["from_arr"]),
                    "scheduled_departure": _format_hhmm(r["from_dep"]),
                    "journey_day": from_day,
                },
                "to_station": {
                    "code": r["to_code"],
                    "name": r["to_name"],
                    "scheduled_arrival": _format_hhmm(r["to_arr"]),
                    "scheduled_departure": _format_hhmm(r["to_dep"]),
                    "journey_day": to_day,
                },
                "day_offset": day_diff,
                "overnight": day_diff > 0,
                "duration_minutes": duration_min,
                "duration_label": _format_duration(duration_min),
                "intermediate_halts": int(r["intermediate_halts"] or 0),
                "distance_km": seg_dist,
                "running_days": r["running_days"],
                "runs_on_selected_date": runs_on_date,
                "operating_days_status": op_status,
                "origin_departure_date": (
                    (travel_date - timedelta(days=max(0, from_day - 1))).isoformat()
                    if travel_date
                    else None
                ),
            }
        )

    results.sort(
        key=lambda item: (
            _parse_hhmm_minutes(item["from_station"]["scheduled_departure"])
            if _parse_hhmm_minutes(item["from_station"]["scheduled_departure"]) is not None
            else 99999,
            item["train_number"],
        )
    )

    station_meta = _resolve_station_names(db, {norm_from, norm_to, *from_codes, *to_codes})
    from_meta = station_meta.get(norm_from) or next(
        (station_meta[c] for c in from_codes if c in station_meta),
        {"station_code": norm_from, "station_name": norm_from},
    )
    to_meta = station_meta.get(norm_to) or next(
        (station_meta[c] for c in to_codes if c in station_meta),
        {"station_code": norm_to, "station_name": norm_to},
    )

    return {
        "from_station": from_meta,
        "to_station": to_meta,
        "searched_codes": {"from": from_codes, "to": to_codes},
        "nearby_terminals": {
            "from": list(SAME_CITY_TERMINALS.get(norm_from, ())),
            "to": list(SAME_CITY_TERMINALS.get(norm_to, ())),
        },
        "travel_date": travel_date.isoformat() if travel_date else None,
        "travel_date_indian": travel_date.strftime("%d-%m-%Y") if travel_date else None,
        "travel_weekday": WEEKDAY_ABBR[travel_date.weekday()] if travel_date else None,
        "excluded_by_operating_day": excluded_by_date,
        "total_matches": len(results),
        "trains": results[:safe_limit],
        "source": "TRAINTRACK_CATALOGUE",
        "disclaimer": "Scheduled halts only from TrainTrack timetable catalogue. Verify current day running changes before travel.",
    }


# ---------------------------------------------------------------------------
# 3.3 Train Schedule
# ---------------------------------------------------------------------------

def get_travel_tool_train_schedule(
    db: Session,
    train_number: str,
    *,
    include_pass_through: bool = False,
) -> dict[str, Any] | None:
    """Return full chronological schedule for a catalogue train."""
    cleaned = (train_number or "").strip()
    if not TRAIN_NUMBER_RE.fullmatch(cleaned):
        raise ValueError("Invalid train number. Expected 4 to 6 digits.")

    catalogue = db.execute(
        select(TrainCatalogue)
        .options(selectinload(TrainCatalogue.stops))
        .where(
            TrainCatalogue.train_number == cleaned,
            TrainCatalogue.is_active.is_(True),
        )
    ).scalar_one_or_none()
    if catalogue is None:
        return None

    ordered_stops = sorted(catalogue.stops, key=lambda s: s.sequence)
    stop_codes = {
        str(s.station_code or "").strip().upper()
        for s in ordered_stops
        if s.station_code
    }
    station_lookup = _resolve_station_names(db, stop_codes)

    halts: list[dict[str, Any]] = []
    pass_through_count = 0
    all_stops_payload: list[dict[str, Any]] = []

    for idx, s in enumerate(ordered_stops):
        code = str(s.station_code or "").strip().upper() or None
        is_origin = idx == 0
        is_dest = idx == len(ordered_stops) - 1
        is_halt = is_origin or is_dest or _is_halt_stop(s)
        if not is_halt:
            pass_through_count += 1

        meta = station_lookup.get(code or "", {})
        arr_fmt = _format_hhmm(s.scheduled_arrival)
        dep_fmt = _format_hhmm(s.scheduled_departure)
        halt_min = (
            _parse_halt_minutes(s.halt_information, s.scheduled_arrival, s.scheduled_departure)
            if is_halt and not is_origin and not is_dest
            else None
        )
        dist_val = round(float(s.distance_km), 1) if s.distance_km and s.distance_km > 0 else (0.0 if is_origin else None)

        row = {
            "sequence": s.sequence,
            "station_code": code,
            "station_name": s.station_name,
            "state": meta.get("state"),
            "zone": meta.get("zone"),
            "latitude": meta.get("latitude"),
            "longitude": meta.get("longitude"),
            "scheduled_arrival": None if is_origin else arr_fmt,
            "scheduled_departure": None if is_dest else dep_fmt,
            "halt_minutes": halt_min,
            "halt_label": f"{halt_min}m" if halt_min is not None else ("Source" if is_origin else ("Dest" if is_dest else None)),
            "journey_day": s.journey_day or 1,
            "distance_km": dist_val,
            "distance_source": "TIMETABLE_VERIFIED" if dist_val and dist_val > 0 else None,
            "is_halt": is_halt,
            "is_origin": is_origin,
            "is_destination": is_dest,
        }
        all_stops_payload.append(row)
        if is_halt:
            halts.append(row)

    total_dist = (
        round(float(catalogue.total_distance_km), 1)
        if catalogue.total_distance_km and catalogue.total_distance_km > 0
        else None
    )
    # Enrich ALL stops monotonically using verified timetable/journey distances
    # or route-scaled estimates (never straight-line fabricated distances).
    distance_meta = enrich_stop_distances(
        db,
        cleaned,
        all_stops_payload,
        total_dist,
    )

    duration_min: int | None = None
    if len(halts) >= 2:
        duration_min = _compute_segment_duration_minutes(
            halts[0]["scheduled_arrival"],
            halts[0]["scheduled_departure"],
            halts[0]["journey_day"],
            halts[-1]["scheduled_arrival"],
            halts[-1]["scheduled_departure"],
            halts[-1]["journey_day"],
        )

    geom_row = db.execute(
        select(
            CatalogueRouteGeometry.geometry_quality,
            CatalogueRouteGeometry.covered_hops,
            CatalogueRouteGeometry.total_hops,
        ).where(CatalogueRouteGeometry.train_number == cleaned)
    ).first()

    cat_name, cat_color = _classify_payload(cleaned, catalogue.train_name)

    return {
        "train_number": cleaned,
        "train_name": catalogue.train_name,
        "category": cat_name,
        "category_color": cat_color,
        "origin_code": catalogue.source_station_code,
        "origin_name": catalogue.source_station_name,
        "destination_code": catalogue.destination_station_code,
        "destination_name": catalogue.destination_station_name,
        "running_days": catalogue.running_days,
        "total_distance_km": total_dist,
        "distance_meta": distance_meta,
        "duration_minutes": duration_min,
        "duration_label": _format_duration(duration_min),
        "total_halts": len(halts),
        "pass_through_count": pass_through_count,
        "route_geometry_quality": geom_row.geometry_quality if geom_row else "UNAVAILABLE",
        "covered_hops": geom_row.covered_hops if geom_row else 0,
        "total_hops": geom_row.total_hops if geom_row else 0,
        "stops": all_stops_payload if include_pass_through else halts,
        "source": "TRAINTRACK_CATALOGUE",
    }


# ---------------------------------------------------------------------------
# 3.4 Train Running Status (lifecycle + central GTFS-RT consumer)
# ---------------------------------------------------------------------------

def get_travel_tool_running_status(
    db: Session,
    train_number: str,
    *,
    journey_date: date | None = None,
) -> dict[str, Any]:
    """Combine verified TrainTrack 3-state lifecycle with central GTFS-RT feed."""
    cleaned = (train_number or "").strip()
    if not TRAIN_NUMBER_RE.fullmatch(cleaned):
        raise ValueError("Invalid train number. Expected 4 to 6 digits.")

    catalogue = db.execute(
        select(TrainCatalogue).where(
            TrainCatalogue.train_number == cleaned,
            TrainCatalogue.is_active.is_(True),
        )
    ).scalar_one_or_none()

    gtfs_rt = gtfs_rt_consumer.get_train_realtime(cleaned, allow_fetch=True)
    has_rt_pos = bool(
        gtfs_rt
        and gtfs_rt.get("latitude") is not None
        and gtfs_rt.get("longitude") is not None
    )

    lifecycle = resolve_train_lifecycle_from_db(
        db,
        train_number=cleaned,
        service_date=journey_date,
        provider_status="RUNNING" if has_rt_pos else None,
        has_live_position=has_rt_pos,
    )

    cat_name, cat_color = _classify_payload(
        cleaned,
        catalogue.train_name if catalogue else (gtfs_rt or {}).get("label"),
    )

    return {
        "train_number": cleaned,
        "train_name": catalogue.train_name if catalogue else (gtfs_rt or {}).get("label"),
        "category": cat_name,
        "category_color": cat_color,
        "origin_code": catalogue.source_station_code if catalogue else None,
        "origin_name": catalogue.source_station_name if catalogue else None,
        "destination_code": catalogue.destination_station_code if catalogue else None,
        "destination_name": catalogue.destination_station_name if catalogue else None,
        "running_days": catalogue.running_days if catalogue else None,
        "lifecycle": lifecycle,
        "realtime": gtfs_rt,
        "gtfs_rt_feed_status": gtfs_rt_consumer.get_status(allow_fetch=False),
        "source_note": (
            "Live position and delay provided by Transit Radar GTFS-RT (central 60s backend consumer)."
            if gtfs_rt
            else "No active Transit Radar GTFS-RT entry matched this train number right now."
        ),
    }


# ---------------------------------------------------------------------------
# 3.6 Journey Planner & 3.7 Connecting Trains
# ---------------------------------------------------------------------------

def _classify_transfer_risk(wait_minutes: int) -> str:
    if wait_minutes < 45:
        return "TIGHT"
    if wait_minutes < 90:
        return "MODERATE"
    return "COMFORTABLE"


def find_connecting_trains(
    db: Session,
    from_code: str,
    to_code: str,
    *,
    travel_date: date | None = None,
    min_wait_minutes: int = 30,
    max_wait_minutes: int = 720,
    limit: int = 20,
) -> dict[str, Any]:
    """
    Discover 1-stop connecting itineraries via major station hubs
    (capital_hub, tier_1_hub, tier_2_hub) with chronological and operating-day
    validation. Does NOT certify guaranteed connections or official min transfer times.
    """
    from_codes = _expand_station_codes(from_code)
    to_codes = _expand_station_codes(to_code)
    if set(from_codes) & set(to_codes):
        raise ValueError("Origin and destination stations must be different.")

    safe_min_wait = max(15, min(int(min_wait_minutes), 360))
    safe_max_wait = max(safe_min_wait, min(int(max_wait_minutes), 1440))
    safe_limit = max(1, min(int(limit or 20), 40))

    halt_a1 = _HALT_SQL_FILTER.format(alias="a1")
    halt_a2 = _HALT_SQL_FILTER.format(alias="a2")
    halt_b1 = _HALT_SQL_FILTER.format(alias="b1")
    halt_b2 = _HALT_SQL_FILTER.format(alias="b2")

    # Find candidate hub interchange stations served by both a train from origin
    # and a train to destination. Keep bounded and fast.
    sql = text(
        f"""
        WITH leg1 AS (
            SELECT
                tc1.train_number AS t1_no,
                tc1.train_name AS t1_name,
                tc1.running_days AS t1_days,
                a1.station_code AS from_code,
                a1.station_name AS from_name,
                a1.scheduled_departure AS t1_dep,
                a1.journey_day AS t1_dep_day,
                a2.station_code AS hub_code,
                a2.station_name AS hub_name,
                a2.scheduled_arrival AS t1_arr,
                a2.journey_day AS t1_arr_day,
                CASE sc.station_category
                    WHEN 'capital_hub' THEN 1
                    WHEN 'tier_1_hub' THEN 2
                    ELSE 3
                END AS hub_rank
            FROM train_catalogue tc1
            JOIN train_catalogue_stops a1
              ON a1.train_number = tc1.train_number
             AND UPPER(TRIM(a1.station_code)) = ANY(:from_codes)
             AND {halt_a1}
            JOIN train_catalogue_stops a2
              ON a2.train_number = tc1.train_number
             AND a2.sequence > a1.sequence
             AND {halt_a2}
            JOIN station_classifications sc
              ON UPPER(TRIM(sc.station_code)) = UPPER(TRIM(a2.station_code))
             AND sc.station_category IN ('capital_hub', 'tier_1_hub', 'tier_2_hub')
            WHERE tc1.is_active IS TRUE
              AND UPPER(TRIM(a2.station_code)) != ALL(:to_codes)
              AND UPPER(TRIM(a2.station_code)) != ALL(:from_codes)
            ORDER BY hub_rank ASC, a2.station_code ASC
            LIMIT 2000
        ),
        leg2 AS (
            SELECT
                tc2.train_number AS t2_no,
                tc2.train_name AS t2_name,
                tc2.running_days AS t2_days,
                b1.station_code AS hub_code,
                b1.station_name AS hub_name,
                b1.scheduled_departure AS t2_dep,
                b1.journey_day AS t2_dep_day,
                b2.station_code AS to_code,
                b2.station_name AS to_name,
                b2.scheduled_arrival AS t2_arr,
                b2.journey_day AS t2_arr_day,
                CASE sc2.station_category
                    WHEN 'capital_hub' THEN 1
                    WHEN 'tier_1_hub' THEN 2
                    ELSE 3
                END AS hub_rank
            FROM train_catalogue tc2
            JOIN train_catalogue_stops b1
              ON b1.train_number = tc2.train_number
             AND {halt_b1}
            JOIN station_classifications sc2
              ON UPPER(TRIM(sc2.station_code)) = UPPER(TRIM(b1.station_code))
             AND sc2.station_category IN ('capital_hub', 'tier_1_hub', 'tier_2_hub')
            JOIN train_catalogue_stops b2
              ON b2.train_number = tc2.train_number
             AND b2.sequence > b1.sequence
             AND UPPER(TRIM(b2.station_code)) = ANY(:to_codes)
             AND {halt_b2}
            WHERE tc2.is_active IS TRUE
              AND UPPER(TRIM(b1.station_code)) != ALL(:from_codes)
              AND UPPER(TRIM(b1.station_code)) != ALL(:to_codes)
            ORDER BY hub_rank ASC, b1.station_code ASC
            LIMIT 2000
        )
        SELECT
            l1.t1_no, l1.t1_name, l1.t1_days, l1.from_code, l1.from_name,
            l1.t1_dep, l1.t1_dep_day, l1.hub_code, l1.hub_name, l1.t1_arr, l1.t1_arr_day,
            l2.t2_no, l2.t2_name, l2.t2_days, l2.t2_dep, l2.t2_dep_day,
            l2.to_code, l2.to_name, l2.t2_arr, l2.t2_arr_day
        FROM leg1 l1
        JOIN leg2 l2
          ON UPPER(TRIM(l1.hub_code)) = UPPER(TRIM(l2.hub_code))
         AND l1.t1_no != l2.t2_no
        LIMIT 2500
        """
    )

    rows = db.execute(
        sql,
        {"from_codes": from_codes, "to_codes": to_codes},
    ).mappings().all()

    connections: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str, str]] = set()

    for r in rows:
        key = (r["t1_no"], r["hub_code"], r["t2_no"])
        if key in seen_pairs:
            continue
        seen_pairs.add(key)

        arr1_m = _parse_hhmm_minutes(r["t1_arr"])
        dep2_m = _parse_hhmm_minutes(r["t2_dep"])
        if arr1_m is None or dep2_m is None:
            continue

        wait_min = dep2_m - arr1_m
        next_day_transfer = False
        if wait_min < 0:
            wait_min += 1440
            next_day_transfer = True

        if wait_min < safe_min_wait or wait_min > safe_max_wait:
            continue

        leg1_dur = _compute_segment_duration_minutes(
            None, r["t1_dep"], r["t1_dep_day"], r["t1_arr"], None, r["t1_arr_day"]
        )
        leg2_dur = _compute_segment_duration_minutes(
            None, r["t2_dep"], r["t2_dep_day"], r["t2_arr"], None, r["t2_arr_day"]
        )
        if leg1_dur is None or leg2_dur is None:
            continue

        # Operating-day validation for both legs (accounting for overnight arrival at hub).
        leg1_runs, leg1_op = evaluate_operating_day(r["t1_days"], travel_date, r["t1_dep_day"])
        if travel_date is not None and leg1_op == "DOES_NOT_RUN":
            continue

        leg2_board_date: date | None = None
        if travel_date is not None:
            d1 = int(r["t1_dep_day"]) if isinstance(r["t1_dep_day"], int) else 1
            d2 = int(r["t1_arr_day"]) if isinstance(r["t1_arr_day"], int) else d1
            hub_day_shift = max(0, d2 - d1) + (1 if next_day_transfer else 0)
            leg2_board_date = travel_date + timedelta(days=hub_day_shift)

        leg2_runs, leg2_op = evaluate_operating_day(r["t2_days"], leg2_board_date, r["t2_dep_day"])
        if travel_date is not None and leg2_op == "DOES_NOT_RUN":
            continue

        total_dur = leg1_dur + wait_min + leg2_dur
        c1_name, c1_color = _classify_payload(r["t1_no"], r["t1_name"])
        c2_name, c2_color = _classify_payload(r["t2_no"], r["t2_name"])

        connections.append(
            {
                "interchange_station": {
                    "code": r["hub_code"],
                    "name": r["hub_name"],
                },
                "leg_1": {
                    "train_number": r["t1_no"],
                    "train_name": r["t1_name"],
                    "category": c1_name,
                    "category_color": c1_color,
                    "from_code": r["from_code"],
                    "from_name": r["from_name"],
                    "scheduled_departure": _format_hhmm(r["t1_dep"]),
                    "to_code": r["hub_code"],
                    "to_name": r["hub_name"],
                    "scheduled_arrival": _format_hhmm(r["t1_arr"]),
                    "duration_minutes": leg1_dur,
                    "duration_label": _format_duration(leg1_dur),
                    "running_days": r["t1_days"],
                    "operating_days_status": leg1_op,
                    "runs_on_date": leg1_runs,
                },
                "leg_2": {
                    "train_number": r["t2_no"],
                    "train_name": r["t2_name"],
                    "category": c2_name,
                    "category_color": c2_color,
                    "from_code": r["hub_code"],
                    "from_name": r["hub_name"],
                    "scheduled_departure": _format_hhmm(r["t2_dep"]),
                    "to_code": r["to_code"],
                    "to_name": r["to_name"],
                    "scheduled_arrival": _format_hhmm(r["t2_arr"]),
                    "duration_minutes": leg2_dur,
                    "duration_label": _format_duration(leg2_dur),
                    "running_days": r["t2_days"],
                    "operating_days_status": leg2_op,
                    "runs_on_date": leg2_runs,
                    "boarding_date": leg2_board_date.isoformat() if leg2_board_date else None,
                },
                "transfer_wait_minutes": wait_min,
                "transfer_wait_label": _format_duration(wait_min),
                "transfer_next_day": next_day_transfer,
                "transfer_risk": _classify_transfer_risk(wait_min),
                "total_duration_minutes": total_dur,
                "total_duration_label": _format_duration(total_dur),
            }
        )

    connections.sort(key=lambda c: (c["total_duration_minutes"], c["transfer_wait_minutes"]))

    return {
        "from_code": from_code.strip().upper(),
        "to_code": to_code.strip().upper(),
        "travel_date": travel_date.isoformat() if travel_date else None,
        "min_wait_minutes": safe_min_wait,
        "max_wait_minutes": safe_max_wait,
        "total_matches": len(connections),
        "connections": connections[:safe_limit],
        "disclaimer": (
            "Advisory 1-stop connecting options via major hub stations. "
            "Wait-time labels (Tight / Moderate / Comfortable) are guidance only — "
            "TrainTrack does not publish official minimum transfer times or certify guaranteed connections."
        ),
    }


def plan_journey(
    db: Session,
    from_code: str,
    to_code: str,
    *,
    travel_date: date | None = None,
    include_connecting: bool = True,
    max_changes: int = 4,
    limit: int = 30,
) -> dict[str, Any]:
    from_codes = _expand_station_codes(from_code)
    to_codes = _expand_station_codes(to_code)
    norm_from = from_code.strip().upper()
    norm_to = to_code.strip().upper()
    if set(from_codes) & set(to_codes):
        raise ValueError("Origin and destination stations must be different.")

    routed = search_unified_journeys(
        db,
        from_codes,
        to_codes,
        travel_date=travel_date,
        max_changes=max_changes if include_connecting else 0,
        max_results=limit,
    )
    station_meta = _resolve_station_names(db, {norm_from, norm_to, *from_codes, *to_codes})
    from_meta = station_meta.get(norm_from) or next(
        (station_meta[c] for c in from_codes if c in station_meta),
        {"station_code": norm_from, "station_name": norm_from},
    )
    to_meta = station_meta.get(norm_to) or next(
        (station_meta[c] for c in to_codes if c in station_meta),
        {"station_code": norm_to, "station_name": norm_to},
    )

    journeys = routed["journeys"]
    direct_only = [j for j in journeys if j["num_changes"] == 0]
    connecting_only = [j for j in journeys if j["num_changes"] > 0]

    return {
        "from_station": from_meta,
        "to_station": to_meta,
        "searched_codes": {"from": from_codes, "to": to_codes},
        "nearby_terminals": {
            "from": list(SAME_CITY_TERMINALS.get(norm_from, ())),
            "to": list(SAME_CITY_TERMINALS.get(norm_to, ())),
        },
        "travel_date": travel_date.isoformat() if travel_date else None,
        "travel_date_indian": travel_date.strftime("%d-%m-%Y") if travel_date else None,
        "travel_weekday": WEEKDAY_ABBR[travel_date.weekday()] if travel_date else None,
        "total_journeys": routed["total_found"],
        "journeys": journeys,
        "direct_count": len(direct_only),
        "connecting_count": len(connecting_only),
        # Backward-compatible keys for legacy tests/callers
        "direct_options": [j["legs"][0] for j in direct_only],
        "connecting_options": connecting_only,
        "diagnostics": routed.get("diagnostics", {}),
        "disclaimer": (
            "Transfer wait-time labels are for general guidance only. "
            "TrainTrack does not guarantee that a connecting train will wait for a delayed incoming train."
        ),
    }


# ---------------------------------------------------------------------------
# 3.11 Train Comparison
# ---------------------------------------------------------------------------

def compare_trains(
    db: Session,
    train_a: str,
    train_b: str,
) -> dict[str, Any]:
    num_a = (train_a or "").strip()
    num_b = (train_b or "").strip()
    if num_a == num_b:
        raise ValueError("Please select two different trains to compare.")

    sched_a = get_travel_tool_train_schedule(db, num_a, include_pass_through=False)
    sched_b = get_travel_tool_train_schedule(db, num_b, include_pass_through=False)

    if sched_a is None:
        raise ValueError(f"Train {num_a} was not found in the active catalogue.")
    if sched_b is None:
        raise ValueError(f"Train {num_b} was not found in the active catalogue.")

    perf_a = get_single_train_performance(db, num_a)
    perf_b = get_single_train_performance(db, num_b)

    def _summarize(sched: dict[str, Any], perf: dict[str, Any] | None) -> dict[str, Any]:
        stops = sched.get("stops") or []
        first_stop = stops[0] if stops else {}
        last_stop = stops[-1] if stops else {}
        avg_speed_kmh: float | None = None
        if sched.get("total_distance_km") and sched.get("duration_minutes"):
            avg_speed_kmh = round(
                sched["total_distance_km"] / (sched["duration_minutes"] / 60.0), 1
            )
        summary = (perf or {}).get("summary") or perf or {}
        j_list = (perf or {}).get("journeys") or []
        dates = sorted(str(j["journey_date"]) for j in j_list if j.get("journey_date"))
        return {
            "train_number": sched["train_number"],
            "train_name": sched["train_name"],
            "category": sched["category"],
            "category_color": sched["category_color"],
            "origin_code": sched["origin_code"],
            "origin_name": sched["origin_name"],
            "destination_code": sched["destination_code"],
            "destination_name": sched["destination_name"],
            "departure_time": first_stop.get("scheduled_departure"),
            "arrival_time": last_stop.get("scheduled_arrival"),
            "duration_minutes": sched["duration_minutes"],
            "duration_label": sched["duration_label"],
            "total_distance_km": sched["total_distance_km"],
            "average_speed_kmh": avg_speed_kmh,
            "total_halts": sched["total_halts"],
            "running_days": sched["running_days"],
            "route_geometry_quality": sched["route_geometry_quality"],
            "historical_punctuality": {
                "sample_count": int(summary.get("delay_sample_count") or 0),
                "average_delay_minutes": summary.get("average_delay_minutes"),
                "on_time_percentage": summary.get("on_time_percentage"),
                "total_journeys": int(summary.get("total_journeys") or 0),
                "earliest_date": summary.get("earliest_date") or (dates[0] if dates else None),
                "latest_date": summary.get("latest_date") or (dates[-1] if dates else None),
            },
        }

    return {
        "train_a": _summarize(sched_a, perf_a),
        "train_b": _summarize(sched_b, perf_b),
    }


# ---------------------------------------------------------------------------
# 3.16 Service Alerts & Disruptions capability status
# ---------------------------------------------------------------------------

def get_service_alerts_status() -> dict[str, Any]:
    gtfs_status = gtfs_rt_consumer.get_status(allow_fetch=False)
    return {
        "gtfs_rt_alert_count": gtfs_status.get("alert_count", 0),
        "gtfs_rt_available": gtfs_status.get("available", False),
        "gtfs_rt_last_fetched_at": gtfs_status.get("last_fetched_at"),
        "gtfs_rt_attribution": gtfs_status.get("attribution"),
        "provider_note": (
            "Transit Radar GTFS-RT currently publishes vehicle positions and trip updates "
            "with 0 service alert entities. TrainTrack never infers cancellations from missing feed records."
        ),
        "loko_exceptions_endpoint": "https://lokox.devh.in/api/v1/live/exceptions",
        "loko_attribution": {
            "name": "Loko",
            "url": "https://loko.devh.in",
            "label": "Train data by Loko",
        },
    }
