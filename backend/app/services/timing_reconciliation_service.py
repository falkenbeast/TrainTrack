"""
Centralized, reusable station-level actual arrival/departure timing reconciliation.

Design guarantees:
- Source priority: LOCO (primary) -> NTES (fallback), evaluated INDEPENDENTLY
  for arrival and departure on every station event.
- LOCO remains authoritative whenever it supplies a valid non-dynamic actual event;
  NTES never overwrites a valid LOCO event (disagreements are logged in diagnostics).
- Never infers actual arrival from actual departure or vice versa.
- Never fabricates actual timestamps from scheduled times, speed, position, or ETAs.
- Strictly isolates journey instances by (train_number, journey_date) so concurrent
  runs of the same train number never cross-contaminate.
- Rejects stale/older responses using `observation_timestamp` so older updates
  never overwrite newer verified actual events.
- Preserves previously verified actual events when a later response omits them
  (`retained_unconfirmed=True`).
- Matches stations using verified station-code aliases + strict sequential order
  for repeated stops + normalized name fallback (never cross-matching two
  different known station codes).
- Handles overnight/midnight transitions cleanly when computing delays.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))

# Officially renamed station code aliases ONLY (never merge physically distinct stations like LKO and LJN).
_ALIAS_GROUPS: tuple[tuple[str, ...], ...] = (
    ("CSMT", "CSTM"),
    ("MMCT", "BCT"),
    ("DDU", "MGS"),
    ("PRYJ", "ALD"),
    ("BSBS", "MUV"),
    ("VGLJ", "JHS"),
    ("RKMP", "HBJ"),
    ("AYC", "FD"),
    ("MBDP", "PBH"),
)

_ALIAS_MAP: dict[str, tuple[str, ...]] = {}
for _grp in _ALIAS_GROUPS:
    for _code in _grp:
        _ALIAS_MAP[_code] = _grp

_MONTH_NUM: dict[str, int] = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

_RE_HM = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*$")
_RE_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_RE_DM_SHORT = re.compile(r"^(\d{1,2})[\s-]+([A-Za-z]{3})$")
_RE_DMY = re.compile(r"^(\d{1,2})-(\d{1,2})-(\d{4})$")


def _clean_code(code: Any) -> str | None:
    if not code:
        return None
    s = re.sub(r"[^A-Za-z0-9]", "", str(code)).upper()
    return s or None


def _are_codes_equivalent(a: str | None, b: str | None) -> bool:
    ca, cb = _clean_code(a), _clean_code(b)
    if not ca or not cb:
        return False
    if ca == cb:
        return True
    grp = _ALIAS_MAP.get(ca)
    return bool(grp and cb in grp)


def _code_equivalents(code: str | None) -> tuple[str, ...]:
    c = _clean_code(code)
    if not c:
        return ()
    return _ALIAS_MAP.get(c, (c,))


def _norm_name_strict(name: Any) -> str:
    s = str(name or "").strip().upper()
    s = re.sub(r"[^A-Z0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _clean_hm(val: Any) -> str | None:
    if not val:
        return None
    m = _RE_HM.match(str(val))
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if 0 <= hh <= 23 and 0 <= mm <= 59:
        return f"{hh:02d}:{mm:02d}"
    return None


def _parse_obs_ts(val: Any) -> datetime | None:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    if isinstance(val, (int, float)):
        sec = float(val) / 1000.0 if float(val) > 1e12 else float(val)
        return datetime.fromtimestamp(sec, tz=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(val).strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _resolve_date(date_val: Any, fallback_journey_date: str | None) -> date | None:
    if isinstance(date_val, date) and not isinstance(date_val, datetime):
        return date_val
    if date_val:
        s = str(date_val).strip()
        m_iso = _RE_ISO_DATE.match(s)
        if m_iso:
            try:
                return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
            except ValueError:
                pass
        m_dmy = _RE_DMY.match(s)
        if m_dmy:
            try:
                return date(int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1)))
            except ValueError:
                pass
        m_dm = _RE_DM_SHORT.match(s)
        if m_dm and fallback_journey_date:
            base = _resolve_date(fallback_journey_date, None)
            mon = _MONTH_NUM.get(m_dm.group(2).lower())
            day = int(m_dm.group(1))
            if base and mon:
                best: date | None = None
                best_diff = 10**9
                for yr in (base.year - 1, base.year, base.year + 1):
                    try:
                        cand = date(yr, mon, day)
                    except ValueError:
                        continue
                    diff = abs((cand - base).days)
                    if diff < best_diff:
                        best_diff = diff
                        best = cand
                return best
    if fallback_journey_date:
        return _resolve_date(fallback_journey_date, None)
    return None


def _to_ist_dt(time_hm: str | None, date_val: Any, fallback_journey_date: str | None) -> datetime | None:
    hm = _clean_hm(time_hm)
    if not hm:
        return None
    d = _resolve_date(date_val, fallback_journey_date)
    if not d:
        return None
    hh, mm = int(hm[:2]), int(hm[3:5])
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST)


def _compute_delay_minutes(
    sched_block: dict[str, Any] | None,
    actual_block: dict[str, Any] | None,
    journey_date: str | None,
) -> int | None:
    if not sched_block or not actual_block:
        return None
    s_time = _clean_hm(sched_block.get("time"))
    a_time = _clean_hm(actual_block.get("time"))
    if not s_time or not a_time:
        return None
    s_dt = _to_ist_dt(s_time, sched_block.get("date"), journey_date)
    a_dt = _to_ist_dt(a_time, actual_block.get("date") or sched_block.get("date"), journey_date)
    if s_dt and a_dt:
        diff = int(round((a_dt - s_dt).total_seconds() / 60.0))
        # Guard against unreasonable >36h jumps when provider date is missing
        if not actual_block.get("date") and diff < -720:
            diff += 1440
        elif not actual_block.get("date") and diff > 1080:
            diff -= 1440
        return diff
    return None


def _extract_valid_actual(block: Any, default_source: str) -> dict[str, Any] | None:
    if not isinstance(block, dict):
        return None
    if block.get("is_dynamic") is True:
        return None
    hm = _clean_hm(block.get("time"))
    if not hm:
        return None
    return {
        "time": hm,
        "date": block.get("date") or None,
        "is_dynamic": False,
        "source": str(block.get("source") or default_source).upper(),
        "observation_timestamp": block.get("observation_timestamp") or None,
        "retained_unconfirmed": bool(block.get("retained_unconfirmed", False)),
    }


def _index_stops_sequentially(stops: list[dict[str, Any]] | None) -> tuple[dict[str, list[tuple[int, dict[str, Any]]]], dict[str, list[tuple[int, dict[str, Any]]]]]:
    by_code: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    by_name: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for idx, st in enumerate(stops or []):
        if not isinstance(st, dict):
            continue
        code = _clean_code(st.get("station_code"))
        if code:
            for eq in _code_equivalents(code):
                by_code.setdefault(eq, []).append((idx, st))
        nm = _norm_name_strict(st.get("station_name"))
        if nm:
            by_name.setdefault(nm, []).append((idx, st))
    return by_code, by_name


def _match_next_stop(
    base_stop: dict[str, Any],
    by_code: dict[str, list[tuple[int, dict[str, Any]]]],
    by_name: dict[str, list[tuple[int, dict[str, Any]]]],
    last_idx: int,
) -> tuple[dict[str, Any] | None, int]:
    code = _clean_code(base_stop.get("station_code"))
    name = _norm_name_strict(base_stop.get("station_name"))
    if code and code in by_code:
        for idx, st in by_code[code]:
            if idx > last_idx:
                return st, idx
    if name and name in by_name:
        for idx, st in by_name[name]:
            if idx <= last_idx:
                continue
            cand_code = _clean_code(st.get("station_code"))
            if not code or not cand_code or _are_codes_equivalent(code, cand_code):
                return st, idx
    return None, last_idx


def _pick_event(
    *,
    previous: dict[str, Any] | None,
    loko: dict[str, Any] | None,
    ntes: dict[str, Any] | None,
    loko_ts: datetime | None,
    ntes_ts: datetime | None,
    prev_ts: datetime | None,
    is_future: bool,
) -> tuple[dict[str, Any] | None, str | None, dict[str, Any] | None]:
    """
    Resolve one timing event (arrival OR departure independently).
    Returns (chosen_block, source_name, disagreement_or_reason).
    """
    if is_future:
        return None, None, {"unavailable_reason": "FUTURE_JOURNEY"}

    # Stale guard: ignore incoming snapshot older than already-recorded verified event
    loko_is_stale = bool(loko_ts and prev_ts and loko_ts < prev_ts)
    ntes_is_stale = bool(ntes_ts and prev_ts and ntes_ts < prev_ts)

    eff_loko = None if loko_is_stale else loko
    eff_ntes = None if ntes_is_stale else ntes

    disagreement: dict[str, Any] | None = None
    if eff_loko and eff_ntes and eff_loko["time"] != eff_ntes["time"]:
        disagreement = {
            "loko_time": eff_loko["time"],
            "ntes_time": eff_ntes["time"],
            "chosen_source": "LOCO",
        }

    # Priority 1: LOCO
    if eff_loko:
        out = {
            **eff_loko,
            "source": "LOCO",
            "observation_timestamp": loko_ts.isoformat() if loko_ts else eff_loko.get("observation_timestamp"),
            "retained_unconfirmed": False,
        }
        return out, "LOCO", disagreement

    # Priority 2: NTES fallback for missing LOCO event
    if eff_ntes:
        out = {
            **eff_ntes,
            "source": "NTES",
            "observation_timestamp": ntes_ts.isoformat() if ntes_ts else eff_ntes.get("observation_timestamp"),
            "retained_unconfirmed": False,
        }
        return out, "NTES", None

    # Preserve previously verified actual event when later snapshot omits or sends stale data
    if previous:
        out = {
            **previous,
            "retained_unconfirmed": True,
        }
        reason = "STALE_RESPONSE_IGNORED" if (loko_is_stale or ntes_is_stale) else "RETAINED_FROM_PREVIOUS"
        return out, str(previous.get("source") or "LOCO").upper(), {"unavailable_reason": reason}

    reason = (
        "STALE_RESPONSE_IGNORED"
        if (loko_is_stale or ntes_is_stale)
        else "UNAVAILABLE_FROM_LOCO_AND_NTES"
    )
    return None, None, {"unavailable_reason": reason}


def reconcile_station_timings(
    *,
    train_number: str,
    journey_date: str,
    base_stations: list[dict[str, Any]],
    previous_stations: list[dict[str, Any]] | None = None,
    loko_snapshot: dict[str, Any] | None = None,
    ntes_snapshot: dict[str, Any] | None = None,
    is_future: bool = False,
) -> dict[str, Any]:
    """
    Reconcile station-wise scheduled & actual arrival/departure timings for ONE
    `(train_number, journey_date)` journey instance.

    Each snapshot dict may carry:
      - `train_number`, `journey_date` (strictly checked for instance isolation)
      - `observation_timestamp` (ISO string or epoch)
      - `stations`: list of station dicts with `station_code`, `station_name`,
        `scheduled_arrival`, `scheduled_departure`, `actual_arrival`, `actual_departure`.
    """
    tn = str(train_number or "").strip()
    jd = str(journey_date or "").strip()[:10]

    def _matches_instance(snap: dict[str, Any] | None) -> bool:
        if not isinstance(snap, dict):
            return False
        s_tn = str(snap.get("train_number") or tn).strip()
        s_jd = str(snap.get("journey_date") or jd).strip()[:10]
        return s_tn == tn and s_jd == jd

    prev_valid = previous_stations if isinstance(previous_stations, list) else []
    loko_valid = loko_snapshot if _matches_instance(loko_snapshot) else None
    ntes_valid = ntes_snapshot if _matches_instance(ntes_snapshot) else None
    ntes_attempted = isinstance(ntes_snapshot, dict)

    loko_ts = _parse_obs_ts(loko_valid.get("observation_timestamp")) if loko_valid else None
    ntes_ts = _parse_obs_ts(ntes_valid.get("observation_timestamp")) if ntes_valid else None

    loko_by_code, loko_by_name = _index_stops_sequentially(loko_valid.get("stations") if loko_valid else None)
    ntes_by_code, ntes_by_name = _index_stops_sequentially(ntes_valid.get("stations") if ntes_valid else None)
    prev_by_code, prev_by_name = _index_stops_sequentially(prev_valid)

    last_loko_idx = -1
    last_ntes_idx = -1
    last_prev_idx = -1

    reconciled_stations: list[dict[str, Any]] = []
    missing_from_loko: list[dict[str, str]] = []
    ntes_supplied: list[dict[str, str]] = []
    disagreements: list[dict[str, Any]] = []
    unavailable_events: list[dict[str, str]] = []
    source_counts = {"LOCO": 0, "NTES": 0, "MISSING": 0}

    total = len(base_stations or [])
    for idx, base in enumerate(base_stations or []):
        is_origin = bool(base.get("is_origin")) or idx == 0
        is_dest = bool(base.get("is_destination")) or idx == total - 1
        st_code = _clean_code(base.get("station_code")) or ""

        loko_st, last_loko_idx = _match_next_stop(base, loko_by_code, loko_by_name, last_loko_idx)
        ntes_st, last_ntes_idx = _match_next_stop(base, ntes_by_code, ntes_by_name, last_ntes_idx)
        prev_st, last_prev_idx = _match_next_stop(base, prev_by_code, prev_by_name, last_prev_idx)

        sch_arr = base.get("scheduled_arrival") or (loko_st or {}).get("scheduled_arrival") or (ntes_st or {}).get("scheduled_arrival")
        sch_dep = base.get("scheduled_departure") or (loko_st or {}).get("scheduled_departure") or (ntes_st or {}).get("scheduled_departure")

        prev_arr_default_src = str((prev_st or {}).get("arrival_source") or "LOCO").upper()
        prev_dep_default_src = str((prev_st or {}).get("departure_source") or "LOCO").upper()
        prev_arr = None if is_origin else _extract_valid_actual((prev_st or {}).get("actual_arrival"), prev_arr_default_src)
        prev_dep = None if is_dest else _extract_valid_actual((prev_st or {}).get("actual_departure"), prev_dep_default_src)
        prev_arr_ts = _parse_obs_ts((prev_arr or {}).get("observation_timestamp") or (prev_st or {}).get("observation_timestamp"))
        prev_dep_ts = _parse_obs_ts((prev_dep or {}).get("observation_timestamp") or (prev_st or {}).get("observation_timestamp"))

        loko_arr = None if is_origin else _extract_valid_actual((loko_st or {}).get("actual_arrival"), "LOCO")
        loko_dep = None if is_dest else _extract_valid_actual((loko_st or {}).get("actual_departure"), "LOCO")
        ntes_arr = None if is_origin else _extract_valid_actual((ntes_st or {}).get("actual_arrival"), "NTES")
        ntes_dep = None if is_dest else _extract_valid_actual((ntes_st or {}).get("actual_departure"), "NTES")

        if not is_origin and not loko_arr:
            missing_from_loko.append({"station_code": st_code, "event": "arrival"})
        if not is_dest and not loko_dep:
            missing_from_loko.append({"station_code": st_code, "event": "departure"})

        act_arr, arr_src, arr_meta = (
            (None, None, None)
            if is_origin
            else _pick_event(
                previous=prev_arr,
                loko=loko_arr,
                ntes=ntes_arr,
                loko_ts=loko_ts,
                ntes_ts=ntes_ts,
                prev_ts=prev_arr_ts,
                is_future=is_future,
            )
        )
        act_dep, dep_src, dep_meta = (
            (None, None, None)
            if is_dest
            else _pick_event(
                previous=prev_dep,
                loko=loko_dep,
                ntes=ntes_dep,
                loko_ts=loko_ts,
                ntes_ts=ntes_ts,
                prev_ts=prev_dep_ts,
                is_future=is_future,
            )
        )

        if not is_origin:
            if arr_src == "NTES" and not loko_arr:
                ntes_supplied.append({"station_code": st_code, "event": "arrival"})
            if arr_src in ("LOCO", "NTES"):
                source_counts[arr_src] += 1
            else:
                source_counts["MISSING"] += 1
                unavailable_events.append({
                    "station_code": st_code,
                    "event": "arrival",
                    "reason": (arr_meta or {}).get("unavailable_reason", "UNAVAILABLE"),
                })
            if arr_meta and "loko_time" in arr_meta:
                disagreements.append({"station_code": st_code, "event": "arrival", **arr_meta})

        if not is_dest:
            if dep_src == "NTES" and not loko_dep:
                ntes_supplied.append({"station_code": st_code, "event": "departure"})
            if dep_src in ("LOCO", "NTES"):
                source_counts[dep_src] += 1
            else:
                source_counts["MISSING"] += 1
                unavailable_events.append({
                    "station_code": st_code,
                    "event": "departure",
                    "reason": (dep_meta or {}).get("unavailable_reason", "UNAVAILABLE"),
                })
            if dep_meta and "loko_time" in dep_meta:
                disagreements.append({"station_code": st_code, "event": "departure", **dep_meta})

        arr_delay = _compute_delay_minutes(sch_arr, act_arr, jd)
        dep_delay = _compute_delay_minutes(sch_dep, act_dep, jd)

        obs_candidates = [
            dt
            for dt in (
                _parse_obs_ts((act_arr or {}).get("observation_timestamp")),
                _parse_obs_ts((act_dep or {}).get("observation_timestamp")),
            )
            if dt is not None
        ]
        latest_obs = max(obs_candidates).isoformat() if obs_candidates else None

        arr_ok = is_origin or bool(act_arr)
        dep_ok = is_dest or bool(act_dep)
        any_retained = bool(
            (act_arr and act_arr.get("retained_unconfirmed"))
            or (act_dep and act_dep.get("retained_unconfirmed"))
        )
        if arr_ok and dep_ok and (act_arr or act_dep):
            freshness = "RETAINED" if any_retained else "COMPLETE"
        elif (not is_origin and act_arr) or (not is_dest and act_dep):
            freshness = "RETAINED" if any_retained else "PARTIAL"
        elif is_future:
            freshness = "FUTURE"
        else:
            freshness = "UNAVAILABLE"

        reconciled_stations.append({
            "station_code": st_code or base.get("station_code"),
            "station_name": base.get("station_name"),
            "is_origin": is_origin,
            "is_destination": is_dest,
            "scheduled_arrival": sch_arr,
            "scheduled_departure": sch_dep,
            "actual_arrival": act_arr,
            "actual_departure": act_dep,
            "arrival_delay": arr_delay,
            "departure_delay": dep_delay,
            "arrival_source": arr_src,
            "departure_source": dep_src,
            "arrival_retained_unconfirmed": bool(act_arr and act_arr.get("retained_unconfirmed")),
            "departure_retained_unconfirmed": bool(act_dep and act_dep.get("retained_unconfirmed")),
            "observation_timestamp": latest_obs,
            "freshness_status": freshness,
        })

    return {
        "train_number": tn,
        "journey_date": jd,
        "stations": reconciled_stations,
        "diagnostics": {
            "loko_instance_matched": loko_valid is not None,
            "ntes_fallback_attempted": ntes_attempted,
            "ntes_instance_matched": ntes_valid is not None,
            "source_counts": source_counts,
            "missing_from_loko": missing_from_loko,
            "ntes_supplied": ntes_supplied,
            "disagreements": disagreements,
            "unavailable_events": unavailable_events,
        },
    }
