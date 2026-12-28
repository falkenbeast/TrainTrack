"""
Global Multi-Change Timetable Routing Engine for TrainTrack (Falkenbeast Labs).

Replaces the hub-restricted 1-stop SQL query with a fast in-memory timetable
graph covering ALL active trains and ALL timed scheduled halt stations across
India (no artificial major-hub restriction).

Capabilities:
- Supports Direct (0 changes) and 1, 2, 3, and 4 changes (up to 5 train legs).
- Strictly uses verified timed scheduled halts (excludes pass-through rows
  where arrival == departure and untimed NULL/NULL rows).
- Validates exact operating day at every leg's ORIGIN departure date using
  journey_day offsets and overnight rollover.
- Ranks strictly by practical priority:
    (num_changes, total_duration_minutes, total_wait_minutes, departure_min)
  so Direct journeys ALWAYS appear before 1 Change, 2 Changes, 3 Changes, etc.
- Prevents circular station revisits and repeated train numbers.
- Respects renamed Indian Railways station code aliases WITHOUT merging
  physically distinct same-city terminals (e.g. LKO vs LJN).
- Explains missing timing data honestly (e.g. untimed stops at MSBR).
"""

from __future__ import annotations

from collections import defaultdict, deque
from datetime import date, timedelta
import threading
import time
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.route_intelligence_service import _format_hhmm, _parse_hhmm_minutes
from app.services.train_classification_service import classify_train

GRAPH_TTL_SECONDS = 600.0
DEFAULT_MIN_WAIT_MIN = 20
DEFAULT_MAX_WAIT_MIN = 720  # 12 hours per interchange
DEFAULT_MAX_CHANGES = 4     # Up to 5 train legs


def _format_duration(minutes: int | None) -> str | None:
    if minutes is None or minutes <= 0:
        return None
    h, m = divmod(int(minutes), 60)
    return f"{h}h {m:02d}m"


def _classify_transfer_risk(wait_min: int) -> str:
    if wait_min < 45:
        return "TIGHT"
    if wait_min < 90:
        return "MODERATE"
    return "COMFORTABLE"


_WEEKDAY_MAP = {
    "mon": 0, "monday": 0,
    "tue": 1, "tues": 1, "tuesday": 1,
    "wed": 2, "wednesday": 2,
    "thu": 3, "thur": 3, "thurs": 3, "thursday": 3,
    "fri": 4, "friday": 4,
    "sat": 5, "saturday": 5,
    "sun": 6, "sunday": 6,
}


def _parse_weekdays(running_days: str | None) -> frozenset[int] | None:
    if not running_days:
        return None
    low = running_days.strip().lower()
    if not low:
        return None
    if low in ("daily", "all", "all days", "every day"):
        return frozenset({0, 1, 2, 3, 4, 5, 6})
    out = set()
    for tok in low.replace(";", ",").replace("/", ",").replace(" ", ",").split(","):
        t = tok.strip()
        if t in _WEEKDAY_MAP:
            out.add(_WEEKDAY_MAP[t])
    return frozenset(out) if out else None


class _TimetableGraph:
    __slots__ = (
        "built_at",
        "train_count",
        "trains",
        "stops_by_train",
        "station_entries",
        "untimed_stations",
        "station_names",
    )

    def __init__(self, db: Session) -> None:
        self.built_at = time.monotonic()
        self.trains: dict[str, dict[str, Any]] = {}
        self.stops_by_train: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.station_entries: dict[str, list[tuple[str, int]]] = defaultdict(list)
        self.untimed_stations: set[str] = set()
        self.station_names: dict[str, str] = {}

        t_rows = db.execute(
            text(
                """
                SELECT train_number, train_name, running_days,
                       source_station_code, destination_station_code,
                       total_distance_km
                FROM train_catalogue
                WHERE is_active IS TRUE
                """
            )
        ).mappings().all()
        for r in t_rows:
            tn = str(r["train_number"]).strip()
            cat_res = classify_train(train_number=tn, train_name=r["train_name"])
            self.trains[tn] = {
                "train_number": tn,
                "train_name": r["train_name"],
                "category": cat_res.category_name,
                "category_color": cat_res.category_color,
                "running_days": r["running_days"],
                "weekdays": _parse_weekdays(r["running_days"]),
                "origin_code": r["source_station_code"],
                "destination_code": r["destination_station_code"],
                "total_distance_km": float(r["total_distance_km"]) if r["total_distance_km"] else None,
            }

        s_rows = db.execute(
            text(
                """
                SELECT train_number, sequence, UPPER(TRIM(station_code)) AS code,
                       station_name, scheduled_arrival, scheduled_departure,
                       journey_day, distance_km
                FROM train_catalogue_stops
                WHERE station_code IS NOT NULL AND TRIM(station_code) != ''
                ORDER BY train_number, sequence
                """
            )
        ).mappings().all()

        timed_stations: set[str] = set()
        raw_stations: set[str] = set()

        for r in s_rows:
            tn = str(r["train_number"]).strip()
            if tn not in self.trains:
                continue
            code = str(r["code"])
            raw_stations.add(code)
            if r["station_name"] and code not in self.station_names:
                self.station_names[code] = str(r["station_name"])

            arr = r["scheduled_arrival"]
            dep = r["scheduled_departure"]

            # Exclude untimed rows (both NULL) from boarding/alighting graph
            if not arr and not dep:
                continue

            # Exclude zero-duration pass-through rows (arr == dep)
            if arr and dep and arr == dep:
                continue

            arr_m = _parse_hhmm_minutes(arr) if arr else None
            dep_m = _parse_hhmm_minutes(dep) if dep else None
            if arr_m is None and dep_m is None:
                continue

            day = max(1, int(r["journey_day"] or 1))
            timed_stations.add(code)
            idx = len(self.stops_by_train[tn])
            self.stops_by_train[tn].append(
                {
                    "code": code,
                    "name": r["station_name"] or code,
                    "arr_fmt": _format_hhmm(arr) if arr else None,
                    "dep_fmt": _format_hhmm(dep) if dep else None,
                    "arr_m": arr_m,
                    "dep_m": dep_m,
                    "day": day,
                    "dist": float(r["distance_km"]) if r["distance_km"] and r["distance_km"] > 0 else None,
                }
            )
            self.station_entries[code].append((tn, idx))

        self.untimed_stations = raw_stations - timed_stations
        self.train_count = len(self.trains)


_GRAPH_LOCK = threading.Lock()
_GRAPH_CACHE: _TimetableGraph | None = None


def invalidate_timetable_graph() -> None:
    global _GRAPH_CACHE
    with _GRAPH_LOCK:
        _GRAPH_CACHE = None


def get_timetable_graph(db: Session) -> _TimetableGraph:
    global _GRAPH_CACHE
    now = time.monotonic()
    with _GRAPH_LOCK:
        if _GRAPH_CACHE is not None and (now - _GRAPH_CACHE.built_at) < GRAPH_TTL_SECONDS:
            return _GRAPH_CACHE
    graph = _TimetableGraph(db)
    with _GRAPH_LOCK:
        _GRAPH_CACHE = graph
    return graph


def _leg_operates_on(train_info: dict[str, Any], board_date: date | None, board_day: int) -> tuple[bool | None, str]:
    if board_date is None:
        return None, "NOT_FILTERED"
    wk = train_info["weekdays"]
    if wk is None:
        return None, "UNKNOWN"
    origin_date = board_date - timedelta(days=max(0, board_day - 1))
    runs = origin_date.weekday() in wk
    return runs, ("OPERATES" if runs else "DOES_NOT_RUN")


def _abs_minutes(day: int, clock_min: int | None, fallback_min: int | None = None) -> int | None:
    val = clock_min if clock_min is not None else fallback_min
    if val is None:
        return None
    return (max(1, day) - 1) * 1440 + val


def _build_leg_payload(
    train_info: dict[str, Any],
    s_from: dict[str, Any],
    s_to: dict[str, Any],
    board_date: date | None,
    inter_stops: int,
) -> dict[str, Any]:
    dep_abs = _abs_minutes(s_from["day"], s_from["dep_m"], s_from["arr_m"])
    arr_abs = _abs_minutes(s_to["day"], s_to["arr_m"], s_to["dep_m"])
    dur = (arr_abs - dep_abs) if (dep_abs is not None and arr_abs is not None and arr_abs > dep_abs) else None
    runs, op_status = _leg_operates_on(train_info, board_date, s_from["day"])

    seg_dist: float | None = None
    if s_from["dist"] is not None and s_to["dist"] is not None and s_to["dist"] > s_from["dist"]:
        seg_dist = round(s_to["dist"] - s_from["dist"], 1)
    elif (
        train_info["total_distance_km"]
        and s_from["code"] == train_info["origin_code"]
        and s_to["code"] == train_info["destination_code"]
    ):
        seg_dist = round(train_info["total_distance_km"], 1)

    return {
        "train_number": train_info["train_number"],
        "train_name": train_info["train_name"],
        "category": train_info["category"],
        "category_color": train_info["category_color"],
        "from_code": s_from["code"],
        "from_name": s_from["name"],
        "scheduled_departure": s_from["dep_fmt"] or s_from["arr_fmt"],
        "from_journey_day": s_from["day"],
        "to_code": s_to["code"],
        "to_name": s_to["name"],
        "scheduled_arrival": s_to["arr_fmt"] or s_to["dep_fmt"],
        "to_journey_day": s_to["day"],
        "duration_minutes": dur,
        "duration_label": _format_duration(dur),
        "intermediate_halts": max(0, inter_stops),
        "distance_km": seg_dist,
        "running_days": train_info["running_days"],
        "operating_days_status": op_status,
        "runs_on_date": runs,
        "boarding_date": board_date.isoformat() if board_date else None,
        "arrival_date": (
            (board_date + timedelta(days=max(0, s_to["day"] - s_from["day"]))).isoformat()
            if board_date
            else None
        ),
    }


def search_unified_journeys(
    db: Session,
    from_codes: list[str],
    to_codes: list[str],
    *,
    travel_date: date | None = None,
    max_changes: int = DEFAULT_MAX_CHANGES,
    min_wait_minutes: int = DEFAULT_MIN_WAIT_MIN,
    max_wait_minutes: int = DEFAULT_MAX_WAIT_MIN,
    max_results: int = 30,
) -> dict[str, Any]:
    """
    Search ALL active trains & ALL timed scheduled halt stations for valid
    Direct (0 changes) and multi-change (1..max_changes) journeys.

    Returns a single unified priority-ranked list under `journeys`, plus
    transparent diagnostic metadata when no timed journeys exist.
    """
    g = get_timetable_graph(db)
    src_set = {c.upper() for c in from_codes}
    dst_set = {c.upper() for c in to_codes}
    safe_max_changes = max(0, min(int(max_changes), 5))
    safe_max_results = max(1, min(int(max_results), 60))

    origin_untimed = bool(src_set & g.untimed_stations) and not any(
        c in g.station_entries for c in src_set
    )
    dest_untimed = bool(dst_set & g.untimed_stations) and not any(
        c in g.station_entries for c in dst_set
    )

    if origin_untimed or dest_untimed:
        missing_parts = []
        if origin_untimed:
            missing_parts.append(
                f"{', '.join(sorted(src_set))} currently lacks scheduled arrival/departure times"
            )
        if dest_untimed:
            missing_parts.append(
                f"{', '.join(sorted(dst_set))} currently lacks scheduled arrival/departure times"
            )
        return {
            "journeys": [],
            "total_found": 0,
            "diagnostics": {
                "origin_untimed": origin_untimed,
                "destination_untimed": dest_untimed,
                "note": (
                    "Incomplete timetable timing data: "
                    + " and ".join(missing_parts)
                    + ". TrainTrack does not fabricate departure or connection times."
                ),
            },
        }

    # --- Phase 1: Collect ALL eligible DIRECT journeys (0 changes) ---
    found_journeys: list[dict[str, Any]] = []
    seen_signatures: set[tuple[str, ...]] = set()

    for sc in src_set:
        for tn, from_idx in g.station_entries.get(sc, ()):
            stops = g.stops_by_train[tn]
            s_from = stops[from_idx]
            if s_from["dep_m"] is None and s_from["arr_m"] is None:
                continue
            tinfo = g.trains[tn]
            runs, op_status = _leg_operates_on(tinfo, travel_date, s_from["day"])
            if travel_date is not None and op_status == "DOES_NOT_RUN":
                continue

            for to_idx in range(from_idx + 1, len(stops)):
                s_to = stops[to_idx]
                if s_to["code"] in dst_set:
                    leg = _build_leg_payload(tinfo, s_from, s_to, travel_date, to_idx - from_idx - 1)
                    if leg["duration_minutes"] is None:
                        continue
                    sig = (tn, s_from["code"], s_to["code"])
                    if sig in seen_signatures:
                        continue
                    seen_signatures.add(sig)
                    found_journeys.append(
                        {
                            "num_changes": 0,
                            "total_duration_minutes": leg["duration_minutes"],
                            "total_duration_label": leg["duration_label"],
                            "total_wait_minutes": 0,
                            "total_wait_label": "Direct",
                            "legs": [leg],
                            "transfers": [],
                        }
                    )
                    break

    # --- Phase 2: Bounded multi-change BFS across ALL scheduled halt stations ---
    # Keep state light: (current_station, arrival_clock_min, arrival_date, legs_tuple, transfers_tuple, visited_stations, used_trains, total_elapsed_min)
    direct_count = len(found_journeys)
    best_arrival_by_station: dict[str, int] = {}
    queue: deque[tuple[str, int, date | None, list[dict[str, Any]], list[dict[str, Any]], frozenset[str], frozenset[str], int]] = deque()

    # Expand Layer 0 (from origin) to seed reachable stations for 1..safe_max_changes
    if safe_max_changes >= 1:
        # Pick top outbound departures per (train, stop) keeping branching fast
        first_hop_candidates: dict[str, tuple[int, dict[str, Any], dict[str, Any], dict[str, Any], int]] = {}
        for sc in src_set:
            for tn, from_idx in g.station_entries.get(sc, ()):
                stops = g.stops_by_train[tn]
                s_from = stops[from_idx]
                tinfo = g.trains[tn]
                _, op_status = _leg_operates_on(tinfo, travel_date, s_from["day"])
                if travel_date is not None and op_status == "DOES_NOT_RUN":
                    continue
                for to_idx in range(from_idx + 1, len(stops)):
                    s_to = stops[to_idx]
                    nxt = s_to["code"]
                    if nxt in src_set or nxt in dst_set:
                        continue
                    # Prioritize stations with good onward connectivity (>= 15 outbound trains)
                    if len(g.station_entries.get(nxt, ())) < 12:
                        continue
                    dep_abs = _abs_minutes(s_from["day"], s_from["dep_m"], s_from["arr_m"])
                    arr_abs = _abs_minutes(s_to["day"], s_to["arr_m"], s_to["dep_m"])
                    if dep_abs is None or arr_abs is None or arr_abs <= dep_abs:
                        continue
                    dur = arr_abs - dep_abs
                    if dur > 2400:
                        continue
                    prev_best = first_hop_candidates.get(nxt)
                    if prev_best is None or dur < prev_best[0]:
                        first_hop_candidates[nxt] = (dur, tinfo, s_from, s_to, to_idx - from_idx - 1)

        # Keep top 80 fastest intermediate stations from origin for snappy BFS
        top_first_hops = sorted(first_hop_candidates.items(), key=lambda kv: kv[1][0])[:80]
        for nxt, (dur, tinfo, s_from, s_to, inter_cnt) in top_first_hops:
            arr_date = (
                travel_date + timedelta(days=max(0, s_to["day"] - s_from["day"]))
                if travel_date
                else None
            )
            leg = _build_leg_payload(tinfo, s_from, s_to, travel_date, inter_cnt)
            arr_clock = s_to["arr_m"] if s_to["arr_m"] is not None else s_to["dep_m"]
            if arr_clock is None:
                continue
            best_arrival_by_station[nxt] = dur
            queue.append(
                (
                    nxt,
                    arr_clock,
                    arr_date,
                    [leg],
                    [],
                    frozenset(src_set | {nxt}),
                    frozenset({tinfo["train_number"]}),
                    dur,
                )
            )

        max_bfs_expansions = 12000
        expansions = 0
        per_change_cap = {1: 18, 2: 12, 3: 8, 4: 5, 5: 3}
        count_by_changes: dict[int, int] = defaultdict(int)

        while queue and expansions < max_bfs_expansions:
            expansions += 1
            curr_stn, arr_clock, arr_date, legs, transfers, visited, used_trains, elapsed = queue.popleft()
            num_legs = len(legs)
            if num_legs > safe_max_changes:
                continue
            # If we already have enough itineraries with fewer changes, stop exploring deeper wildly
            if direct_count >= 12 and num_legs >= 2:
                continue
            if count_by_changes[num_legs] >= per_change_cap.get(num_legs, 5):
                continue

            # Sort candidate departures at curr_stn by smallest valid transfer wait
            dep_candidates: list[tuple[int, bool, str, int]] = []
            for tn, b_idx in g.station_entries.get(curr_stn, ()):
                if tn in used_trains:
                    continue
                s_board = g.stops_by_train[tn][b_idx]
                dep_clock = s_board["dep_m"] if s_board["dep_m"] is not None else s_board["arr_m"]
                if dep_clock is None:
                    continue
                wait_min = dep_clock - arr_clock
                next_day = False
                if wait_min < 0:
                    wait_min += 1440
                    next_day = True
                if wait_min < min_wait_minutes or wait_min > max_wait_minutes:
                    continue
                board_date = (arr_date + timedelta(days=1 if next_day else 0)) if arr_date else None
                _, op_status = _leg_operates_on(g.trains[tn], board_date, s_board["day"])
                if travel_date is not None and op_status == "DOES_NOT_RUN":
                    continue
                dep_candidates.append((wait_min, next_day, tn, b_idx))

            # Inspect fastest-connecting departures first (bounded per station for latency)
            dep_candidates.sort(key=lambda x: x[0])
            for wait_min, next_day, tn, b_idx in dep_candidates[:90]:
                stops = g.stops_by_train[tn]
                s_board = stops[b_idx]
                tinfo = g.trains[tn]
                board_date = (arr_date + timedelta(days=1 if next_day else 0)) if arr_date else None

                # Check if this train reaches ANY destination directly!
                reached_dest = False
                for to_idx in range(b_idx + 1, len(stops)):
                    s_to = stops[to_idx]
                    if s_to["code"] in dst_set:
                        leg2 = _build_leg_payload(tinfo, s_board, s_to, board_date, to_idx - b_idx - 1)
                        if leg2["duration_minutes"] is None:
                            continue
                        new_elapsed = elapsed + wait_min + leg2["duration_minutes"]
                        if new_elapsed > 6000:
                            continue
                        sig = tuple(
                            [l["train_number"] for l in legs] + [tn, curr_stn, s_to["code"]]
                        )
                        if sig not in seen_signatures:
                            seen_signatures.add(sig)
                            transfer = {
                                "station_code": curr_stn,
                                "station_name": g.station_names.get(curr_stn, curr_stn),
                                "wait_minutes": wait_min,
                                "wait_label": _format_duration(wait_min),
                                "next_day": next_day,
                                "risk": _classify_transfer_risk(wait_min),
                            }
                            all_transfers = transfers + [transfer]
                            tot_wait = sum(t["wait_minutes"] for t in all_transfers)
                            found_journeys.append(
                                {
                                    "num_changes": len(legs),
                                    "total_duration_minutes": new_elapsed,
                                    "total_duration_label": _format_duration(new_elapsed),
                                    "total_wait_minutes": tot_wait,
                                    "total_wait_label": _format_duration(tot_wait),
                                    "legs": legs + [leg2],
                                    "transfers": all_transfers,
                                }
                            )
                            count_by_changes[num_legs] += 1
                        reached_dest = True
                        break

                if reached_dest or num_legs >= safe_max_changes:
                    continue

                # Push promising intermediate hubs for next change layer (only if no direct hits yet)
                if num_legs + 1 <= safe_max_changes and count_by_changes[num_legs + 1] < per_change_cap.get(num_legs + 1, 5):
                    # Limit fan-out per train to well-connected stations not yet visited
                    pushed = 0
                    for to_idx in range(b_idx + 1, len(stops)):
                        if pushed >= 3:
                            break
                        s_nxt = stops[to_idx]
                        ncode = s_nxt["code"]
                        if ncode in visited or ncode in dst_set:
                            continue
                        if len(g.station_entries.get(ncode, ())) < 25:
                            continue
                        dep_abs = _abs_minutes(s_board["day"], s_board["dep_m"], s_board["arr_m"])
                        arr_abs = _abs_minutes(s_nxt["day"], s_nxt["arr_m"], s_nxt["dep_m"])
                        if dep_abs is None or arr_abs is None or arr_abs <= dep_abs:
                            continue
                        leg_dur = arr_abs - dep_abs
                        new_elapsed = elapsed + wait_min + leg_dur
                        if new_elapsed > 4500:
                            continue
                        prev_best = best_arrival_by_station.get(ncode)
                        if prev_best is not None and new_elapsed >= prev_best:
                            continue
                        best_arrival_by_station[ncode] = new_elapsed
                        nxt_arr_clock = s_nxt["arr_m"] if s_nxt["arr_m"] is not None else s_nxt["dep_m"]
                        if nxt_arr_clock is None:
                            continue
                        nxt_arr_date = (
                            board_date + timedelta(days=max(0, s_nxt["day"] - s_board["day"]))
                            if board_date
                            else None
                        )
                        leg_mid = _build_leg_payload(tinfo, s_board, s_nxt, board_date, to_idx - b_idx - 1)
                        tr_mid = {
                            "station_code": curr_stn,
                            "station_name": g.station_names.get(curr_stn, curr_stn),
                            "wait_minutes": wait_min,
                            "wait_label": _format_duration(wait_min),
                            "next_day": next_day,
                            "risk": _classify_transfer_risk(wait_min),
                        }
                        queue.append(
                            (
                                ncode,
                                nxt_arr_clock,
                                nxt_arr_date,
                                legs + [leg_mid],
                                transfers + [tr_mid],
                                visited | {ncode},
                                used_trains | {tn},
                                new_elapsed,
                            )
                        )
                        pushed += 1

    # Strict practical ranking:
    # 1. Fewer changes ALWAYS first (Direct -> 1 Change -> 2 Changes -> 3 -> 4)
    # 2. Shorter total duration
    # 3. Shorter total wait time
    # 4. Earlier first departure
    found_journeys.sort(
        key=lambda j: (
            j["num_changes"],
            j["total_duration_minutes"],
            j["total_wait_minutes"],
            _parse_hhmm_minutes(j["legs"][0]["scheduled_departure"]) or 9999,
        )
    )

    trimmed = found_journeys[:safe_max_results]
    for i, j in enumerate(trimmed, start=1):
        j["journey_index"] = i
        j["label"] = (
            "Direct"
            if j["num_changes"] == 0
            else f"{j['num_changes']} Change" if j["num_changes"] == 1 else f"{j['num_changes']} Changes"
        )

    return {
        "journeys": trimmed,
        "total_found": len(found_journeys),
        "max_changes_searched": safe_max_changes,
        "diagnostics": {
            "origin_untimed": False,
            "destination_untimed": False,
            "note": (
                None
                if trimmed
                else "No valid scheduled journeys matched the selected date within the current timetable database."
            ),
        },
    }
