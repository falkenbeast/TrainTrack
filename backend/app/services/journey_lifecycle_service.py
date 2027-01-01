from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.journey import Journey
from app.models.train import Train
from app.models.train_catalogue import TrainCatalogue, TrainCatalogueStop
from app.models.train_journey_lifecycle import TrainJourneyLifecycle

IST = timezone(timedelta(hours=5, minutes=30))

PASSENGER_STATUSES = ("YET TO START", "RUNNING", "COMPLETED")

RECENTLY_COMPLETED_GRACE_HOURS = 5
RECENTLY_COMPLETED_GRACE_SECONDS = RECENTLY_COMPLETED_GRACE_HOURS * 3600

LIFECYCLE_STATES = (
    "UPCOMING",
    "RUNNING",
    "RECENTLY_COMPLETED",
    "COMPLETED_EXPIRED",
    "CANCELLED",
    "NOT_OPERATED",
    "UNKNOWN",
)

OPERATIONAL_STATUSES = (
    "YET_TO_START",
    "RUNNING",
    "DELAYED",
    "CANCELLED",
    "NOT_OPERATED",
    "SCHEDULED",
    "STATUS_UNAVAILABLE",
    "COMPLETED",
)

ROUTE_PRESENTATION_MODES = {
    "UPCOMING": "PLANNED_WHITE",
    "RUNNING": "PROGRESS_SPLIT",
    "RECENTLY_COMPLETED": "COMPLETED_GREEN",
    "COMPLETED_EXPIRED": "PLANNED_WHITE",
    "CANCELLED": "NEUTRAL",
    "NOT_OPERATED": "NEUTRAL",
    "UNKNOWN": "NEUTRAL",
}


def _format_human_date(d: date) -> str:
    return f"{d.day} {d.strftime('%b %Y')}"


def _norm_provider_status(raw: str | None) -> str:
    s = str(raw or "").strip().upper().replace(" ", "_").replace("-", "_")
    if not s:
        return ""
    if "CANCEL" in s:
        return "CANCELLED"
    if s in ("NOT_OPERATED", "DID_NOT_OPERATE", "NOT_RUN", "NOT_RUNNING_ON_DATE"):
        return "NOT_OPERATED"
    if s in ("COMPLETED", "END", "ENDED", "ARRIVED", "FINISHED"):
        return "COMPLETED"
    if s == "DELAYED":
        return "DELAYED"
    if s in ("RUNNING", "LIVE", "IN_TRANSIT"):
        return "RUNNING"
    if s in ("YET_TO_START", "NOT_STARTED", "UPCOMING", "SCHEDULED"):
        return "YET_TO_START"
    return s

_DAY_TOKEN_MAP = {
    "MON": 0, "M": 0,
    "TUE": 1, "TU": 1,
    "WED": 2, "W": 2,
    "THU": 3, "TH": 3,
    "FRI": 4, "F": 4,
    "SAT": 5, "SA": 5,
    "SUN": 6, "SU": 6,
}


def now_ist(reference_now: datetime | None = None) -> datetime:
    if reference_now is None:
        return datetime.now(IST)
    if reference_now.tzinfo is None:
        return reference_now.replace(tzinfo=IST)
    return reference_now.astimezone(IST)


def parse_clock_hm(value: str | None) -> tuple[int, int] | None:
    if not value:
        return None
    m = re.match(r"^\s*(\d{1,2}):(\d{2})(?::\d{2})?\s*$", str(value))
    if not m:
        return None
    h, mn = int(m.group(1)), int(m.group(2))
    if h > 23 or mn > 59:
        return None
    return h, mn


def parse_iso_datetime_ist(value: str | datetime | None, default_date: date | None = None) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=IST) if value.tzinfo is None else value.astimezone(IST)
    s = str(value).strip()
    if not s:
        return None
    # Handle HH:MM(:SS) relative to default_date
    hm = parse_clock_hm(s)
    if hm is not None and default_date is not None:
        return datetime(default_date.year, default_date.month, default_date.day, hm[0], hm[1], tzinfo=IST)
    try:
        iso = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        return dt.replace(tzinfo=IST) if dt.tzinfo is None else dt.astimezone(IST)
    except ValueError:
        return None


def parse_running_days(running_days: str | None) -> set[int] | None:
    """
    Parse running_days string into a set of Python weekday ints (0=Mon .. 6=Sun).
    Returns None if running_days is unavailable/unparseable.
    """
    if not running_days:
        return None
    raw = str(running_days).strip()
    if not raw:
        return None
    upper = raw.upper()
    if "DAILY" in upper or "ALL DAYS" in upper or upper == "1111111":
        return {0, 1, 2, 3, 4, 5, 6}
    # 7-bit string like "1010100"
    if re.fullmatch(r"[01]{7}", upper):
        days = {idx for idx, ch in enumerate(upper) if ch == "1"}
        return days or None
    # Day tokens like "Mon,Wed,Fri" or "M W F"
    found: set[int] = set()
    for tok in re.split(r"[\s,;/|]+", upper):
        if not tok:
            continue
        for k, idx in _DAY_TOKEN_MAP.items():
            if tok.startswith(k) and (len(k) >= 2 or tok == k):
                found.add(idx)
                break
    return found or None


def is_train_operating_on_date(service_date: date, running_days: str | None) -> bool | None:
    weekdays = parse_running_days(running_days)
    if weekdays is None:
        return None
    return service_date.weekday() in weekdays


def find_next_scheduled_service_date(
    after_date: date,
    running_days: str | None,
    *,
    include_after_date: bool = False,
    max_lookahead_days: int = 14,
) -> date | None:
    weekdays = parse_running_days(running_days)
    if weekdays is None:
        return None
    start_offset = 0 if include_after_date else 1
    for offset in range(start_offset, max_lookahead_days + 1):
        cand = after_date + timedelta(days=offset)
        if cand.weekday() in weekdays:
            return cand
    return None


def compute_scheduled_datetime_ist(
    service_date: date,
    clock_str: str | None,
    journey_day: int | None = 1,
) -> datetime | None:
    hm = parse_clock_hm(clock_str)
    if hm is None:
        return None
    day_offset = max(0, int(journey_day or 1) - 1)
    target_date = service_date + timedelta(days=day_offset)
    return datetime(
        target_date.year,
        target_date.month,
        target_date.day,
        hm[0],
        hm[1],
        tzinfo=IST,
    )


def resolve_journey_lifecycle(
    *,
    train_number: str,
    service_date: date | None = None,
    origin_station: dict[str, Any] | None = None,
    destination_station: dict[str, Any] | None = None,
    scheduled_departure_str: str | None = None,
    scheduled_arrival_str: str | None = None,
    destination_journey_day: int | None = 1,
    running_days: str | None = None,
    provider_status: str | None = None,
    loco_status: str | None = None,
    ntes_status: str | None = None,
    has_live_position: bool = False,
    actual_final_arrival_at: str | datetime | None = None,
    actual_departure_at: str | datetime | None = None,
    provider_completed_at: str | datetime | None = None,
    provider_reported_completed: bool = False,
    cancelled: bool = False,
    loco_cancelled: bool = False,
    ntes_cancelled: bool = False,
    not_operated: bool = False,
    provider_error: bool = False,
    provider_empty: bool = False,
    observation_timestamp: str | datetime | None = None,
    max_observation_age_seconds: int = 7200,
    delay_minutes: int | None = None,
    provider_service_date: date | None = None,
    reference_now: datetime | None = None,
) -> dict[str, Any]:
    """
    Canonical backend journey lifecycle resolver.
    Distinguishes internal `lifecycle_state` (UPCOMING, RUNNING, RECENTLY_COMPLETED,
    COMPLETED_EXPIRED, CANCELLED, NOT_OPERATED, UNKNOWN) AND authoritative 8-state
    `operational_status` (YET_TO_START, RUNNING, DELAYED, CANCELLED, NOT_OPERATED,
    SCHEDULED, STATUS_UNAVAILABLE, COMPLETED), kept strictly separate from
    `data_availability` (AVAILABLE, PARTIAL, UNAVAILABLE, CONFLICT).
    All railway service times are interpreted in Asia/Kolkata (IST).
    """
    now_dt = now_ist(reference_now)
    today_ist = now_dt.date()
    svc_date = service_date or today_ist
    human_date = _format_human_date(svc_date)

    sched_dep_dt = compute_scheduled_datetime_ist(svc_date, scheduled_departure_str, 1)
    dest_day = int(destination_journey_day or 1)
    sched_arr_dt = compute_scheduled_datetime_ist(svc_date, scheduled_arrival_str, dest_day)
    if sched_dep_dt and sched_arr_dt and sched_arr_dt < sched_dep_dt and dest_day <= 1:
        sched_arr_dt = sched_arr_dt + timedelta(days=1)

    dest_date = sched_arr_dt.date() if sched_arr_dt else svc_date
    sched_dep_hhmm = sched_dep_dt.strftime("%H:%M") if sched_dep_dt else None

    # 1. Journey-instance isolation: reject provider payload belonging to another date
    instance_mismatch = bool(
        provider_service_date is not None and provider_service_date != svc_date
    )

    # 2. Stale-observation guard: ignore expired provider updates when evaluating transitions
    obs_dt = parse_iso_datetime_ist(observation_timestamp)
    observation_stale = bool(
        obs_dt is not None
        and (now_dt - obs_dt).total_seconds() > max_observation_age_seconds
    )

    eff_provider_usable = not instance_mismatch and not observation_stale

    actual_arr_dt = (
        None
        if instance_mismatch
        else parse_iso_datetime_ist(actual_final_arrival_at, default_date=dest_date)
    )
    actual_dep_dt = (
        None
        if instance_mismatch
        else parse_iso_datetime_ist(actual_departure_at, default_date=svc_date)
    )
    # Guard against impossible early departure (> 2 hours before scheduled origin departure)
    if actual_dep_dt is not None and sched_dep_dt is not None:
        if (sched_dep_dt - actual_dep_dt).total_seconds() > 7200:
            actual_dep_dt = None

    # Never treat a future timestamp (> 5 min ahead) as an already-verified actual departure/arrival
    verified_actual_dep = (
        actual_dep_dt is not None and actual_dep_dt <= now_dt + timedelta(minutes=5)
    )
    actual_arrival_available = (
        actual_arr_dt is not None and actual_arr_dt <= now_dt + timedelta(minutes=5)
    )

    provider_comp_dt = (
        None
        if not eff_provider_usable
        else parse_iso_datetime_ist(provider_completed_at, default_date=dest_date)
    )

    norm_p = _norm_provider_status(provider_status) if eff_provider_usable else ""
    norm_loco = _norm_provider_status(loco_status) if eff_provider_usable else ""
    norm_ntes = _norm_provider_status(ntes_status) if eff_provider_usable else ""

    eff_loco_cancelled = bool(eff_provider_usable and (loco_cancelled or norm_loco == "CANCELLED"))
    eff_ntes_cancelled = bool(eff_provider_usable and (ntes_cancelled or norm_ntes == "CANCELLED"))

    # Detect authoritative cancellation disagreement between Loco and NTES
    loco_contradicts_cancel = norm_loco in ("RUNNING", "DELAYED", "COMPLETED", "YET_TO_START")
    ntes_contradicts_cancel = norm_ntes in ("RUNNING", "DELAYED", "COMPLETED", "YET_TO_START")
    provider_conflict: dict[str, Any] | None = None
    if (eff_loco_cancelled and ntes_contradicts_cancel) or (
        eff_ntes_cancelled and loco_contradicts_cancel
    ):
        provider_conflict = {
            "loco_status": "CANCELLED" if eff_loco_cancelled else (norm_loco or "UNKNOWN"),
            "ntes_status": "CANCELLED" if eff_ntes_cancelled else (norm_ntes or "UNKNOWN"),
            "reason": "CANCELLATION_DISAGREEMENT",
        }

    is_cancelled = False
    if provider_conflict is None:
        is_cancelled = bool(
            eff_loco_cancelled
            or eff_ntes_cancelled
            or (eff_provider_usable and (cancelled or norm_p == "CANCELLED"))
        )

    is_not_operated = bool(
        not is_cancelled
        and provider_conflict is None
        and (
            (eff_provider_usable and not_operated)
            or norm_loco == "NOT_OPERATED"
            or norm_ntes == "NOT_OPERATED"
            or norm_p == "NOT_OPERATED"
        )
    )

    eff_status = norm_loco or norm_ntes or norm_p
    eff_delay = (
        delay_minutes
        if eff_provider_usable and isinstance(delay_minutes, int) and not isinstance(delay_minutes, bool)
        else None
    )

    # Determine completion timestamp + evidence source
    completion_ts: datetime | None = None
    completion_evidence: str | None = None

    if actual_arrival_available and actual_arr_dt is not None:
        completion_ts = actual_arr_dt
        completion_evidence = "ACTUAL_ARRIVAL"
    elif provider_comp_dt is not None and provider_comp_dt <= now_dt + timedelta(minutes=5):
        completion_ts = provider_comp_dt
        completion_evidence = "PROVIDER_COMPLETED"
    elif (
        eff_provider_usable
        and (provider_reported_completed or eff_status == "COMPLETED")
        and sched_arr_dt is not None
        and now_dt >= sched_arr_dt
    ):
        completion_ts = sched_arr_dt
        completion_evidence = "SCHEDULED_WITH_COMPLETION_EVIDENCE"

    def _build_payload(
        state: str,
        *,
        passenger_status: str,
        operational_status: str,
        status_message: str | None = None,
        data_availability: str = "AVAILABLE",
        route_mode: str,
        show_marker: bool,
        progress_pct: float | None = None,
        grace_active: bool = False,
        grace_remaining_s: int | None = None,
        next_svc_date: date | None = None,
        next_dep_dt: datetime | None = None,
        status_note: str | None = None,
        evidence_source: str | None = None,
        evidence_confidence: str = "MEDIUM",
    ) -> dict[str, Any]:
        return {
            "train_number": str(train_number),
            "lifecycle_state": state,
            "operational_status": operational_status,
            "passenger_status": passenger_status,
            "display_status": passenger_status,
            "status_message": status_message,
            "data_availability": data_availability,
            "provider_conflict": provider_conflict,
            "observation_stale": observation_stale,
            "instance_mismatch": instance_mismatch,
            "delay_minutes": eff_delay,
            "service_date": svc_date.isoformat(),
            "origin": origin_station,
            "destination": destination_station,
            "scheduled_departure": sched_dep_dt.isoformat() if sched_dep_dt else None,
            "scheduled_arrival": sched_arr_dt.isoformat() if sched_arr_dt else None,
            "actual_departure": actual_dep_dt.isoformat() if (actual_dep_dt and verified_actual_dep) else None,
            "actual_final_arrival": actual_arr_dt.isoformat() if actual_arr_dt else None,
            "actual_arrival_available": actual_arrival_available,
            "final_arrival_station": destination_station,
            "completion_timestamp": completion_ts.isoformat() if completion_ts else None,
            "completion_evidence_source": completion_evidence,
            "evidence_source": evidence_source,
            "evidence_confidence": evidence_confidence,
            "grace_period_hours": RECENTLY_COMPLETED_GRACE_HOURS,
            "grace_period_active": grace_active,
            "grace_remaining_seconds": grace_remaining_s,
            "next_service_known": next_svc_date is not None,
            "next_service_date": next_svc_date.isoformat() if next_svc_date else None,
            "next_scheduled_departure": next_dep_dt.isoformat() if next_dep_dt else None,
            "show_estimated_marker": show_marker,
            "route_presentation_mode": route_mode,
            "progress_percent": progress_pct,
            "status_note": status_note,
        }

    # 0. Authoritative provider conflict about cancellation -> never assert CANCELLED
    if provider_conflict is not None:
        return _build_payload(
            "UNKNOWN",
            passenger_status="YET TO START",
            operational_status="STATUS_UNAVAILABLE",
            status_message="Live running status is currently unavailable. This does not confirm cancellation.",
            data_availability="CONFLICT",
            route_mode="PLANNED_WHITE",
            show_marker=False,
            progress_pct=0.0,
            status_note=None,
            evidence_source="PROVIDER_CONFLICT",
            evidence_confidence="LOW",
        )

    # 1. CANCELLED (authoritative unconflicted evidence only)
    if is_cancelled:
        cancel_src = (
            "NTES_CANCELLATION"
            if eff_ntes_cancelled and not eff_loco_cancelled
            else "LOCO_CANCELLATION"
            if eff_loco_cancelled
            else "CANCELLATION_EVIDENCE"
        )
        return _build_payload(
            "CANCELLED",
            passenger_status="YET TO START",
            operational_status="CANCELLED",
            status_message=f"This train has been cancelled for {human_date}.",
            data_availability="AVAILABLE",
            route_mode="PLANNED_WHITE",
            show_marker=False,
            progress_pct=0.0,
            status_note=None,
            evidence_source=cancel_src,
            evidence_confidence="HIGH",
        )

    # 1b. NOT_OPERATED (authoritative confirmation service did not run on selected date)
    if is_not_operated:
        return _build_payload(
            "NOT_OPERATED",
            passenger_status="YET TO START",
            operational_status="NOT_OPERATED",
            status_message=f"This service did not operate on {human_date}.",
            data_availability="AVAILABLE",
            route_mode="PLANNED_WHITE",
            show_marker=False,
            progress_pct=0.0,
            status_note=None,
            evidence_source="NON_OPERATION_EVIDENCE",
            evidence_confidence="HIGH",
        )

    # 2. COMPLETED (actual arrival, provider completion, or provider-reported completed)
    if completion_ts is not None:
        elapsed_s = (now_dt - completion_ts).total_seconds()
        if elapsed_s <= RECENTLY_COMPLETED_GRACE_SECONDS:
            rem_s = max(0, int(RECENTLY_COMPLETED_GRACE_SECONDS - max(0.0, elapsed_s)))
            return _build_payload(
                "RECENTLY_COMPLETED",
                passenger_status="COMPLETED",
                operational_status="COMPLETED",
                status_message="Journey completed.",
                data_availability="AVAILABLE",
                route_mode="COMPLETED_GREEN",
                show_marker=False,
                progress_pct=100.0,
                grace_active=True,
                grace_remaining_s=rem_s,
                status_note=None,
                evidence_source=completion_evidence,
                evidence_confidence="HIGH" if actual_arrival_available else "MEDIUM",
            )

        next_date = find_next_scheduled_service_date(
            max(svc_date, today_ist),
            running_days,
            include_after_date=(today_ist > svc_date),
        )
        if next_date == today_ist and scheduled_departure_str:
            cand_dep = compute_scheduled_datetime_ist(next_date, scheduled_departure_str, 1)
            if cand_dep and cand_dep <= now_dt:
                next_date = find_next_scheduled_service_date(
                    today_ist, running_days, include_after_date=False
                )
        next_dep = (
            compute_scheduled_datetime_ist(next_date, scheduled_departure_str, 1)
            if next_date
            else None
        )
        return _build_payload(
            "COMPLETED_EXPIRED",
            passenger_status="YET TO START",
            operational_status="COMPLETED",
            status_message="Journey completed.",
            data_availability="AVAILABLE",
            route_mode="PLANNED_WHITE",
            show_marker=False,
            progress_pct=0.0,
            next_svc_date=next_date,
            next_dep_dt=next_dep,
            status_note=None,
            evidence_source=completion_evidence,
            evidence_confidence="HIGH" if next_date else "MEDIUM",
        )

    operates = is_train_operating_on_date(svc_date, running_days)
    is_before_sched_dep = sched_dep_dt is not None and now_dt < sched_dep_dt
    has_eff_live_pos = bool(has_live_position and eff_provider_usable)

    # 3. Non-operating weekday without actual departure evidence
    if (
        operates is False
        and not verified_actual_dep
        and not has_eff_live_pos
        and eff_status not in ("RUNNING", "DELAYED")
    ):
        next_date = find_next_scheduled_service_date(
            max(svc_date, today_ist),
            running_days,
            include_after_date=(today_ist > svc_date),
        )
        if next_date == today_ist and scheduled_departure_str:
            cand_dep = compute_scheduled_datetime_ist(next_date, scheduled_departure_str, 1)
            if cand_dep and cand_dep <= now_dt:
                next_date = find_next_scheduled_service_date(
                    today_ist, running_days, include_after_date=False
                )
        next_dep = (
            compute_scheduled_datetime_ist(next_date, scheduled_departure_str, 1)
            if next_date
            else None
        )
        if next_date is not None:
            return _build_payload(
                "UPCOMING",
                passenger_status="YET TO START",
                operational_status="YET_TO_START",
                status_message=f"Scheduled departure at {sched_dep_hhmm} IST" if sched_dep_hhmm else None,
                data_availability="AVAILABLE",
                route_mode="PLANNED_WHITE",
                show_marker=False,
                progress_pct=0.0,
                next_svc_date=next_date,
                next_dep_dt=next_dep,
                status_note=None,
                evidence_source="TIMETABLE_SCHEDULE",
                evidence_confidence="HIGH",
            )

    # 4. Verified legitimate actual origin departure (including early departures!) -> RUNNING
    if verified_actual_dep and actual_arr_dt is None:
        return _build_payload(
            "RUNNING",
            passenger_status="RUNNING",
            operational_status="RUNNING",
            status_message=None,
            data_availability="AVAILABLE",
            route_mode="PROGRESS_SPLIT",
            show_marker=bool(has_eff_live_pos),
            status_note=None,
            evidence_source="ACTUAL_DEPARTURE",
            evidence_confidence="HIGH",
        )

    # 5. Explicit provider-confirmed DELAYED departure (before actual departure)
    if eff_status == "DELAYED" and not verified_actual_dep:
        delay_msg = (
            f"Departure delayed by {eff_delay} minutes"
            if eff_delay is not None and eff_delay > 0
            else "Departure delayed"
        )
        return _build_payload(
            "UPCOMING" if is_before_sched_dep else "RUNNING",
            passenger_status="YET TO START" if is_before_sched_dep else "RUNNING",
            operational_status="DELAYED",
            status_message=delay_msg,
            data_availability="AVAILABLE",
            route_mode="PLANNED_WHITE" if is_before_sched_dep else "PROGRESS_SPLIT",
            show_marker=False if is_before_sched_dep else bool(has_eff_live_pos),
            progress_pct=0.0 if is_before_sched_dep else None,
            status_note=None,
            evidence_source="PROVIDER_DELAYED",
            evidence_confidence="HIGH" if eff_delay is not None else "MEDIUM",
        )

    # 6. Pre-departure guard: BEFORE scheduled origin departure with NO verified actual departure,
    #    parked coordinates or unverified RUNNING provider strings MUST NOT trigger RUNNING!
    if is_before_sched_dep and operates is not False:
        return _build_payload(
            "UPCOMING",
            passenger_status="YET TO START",
            operational_status="YET_TO_START",
            status_message=f"Scheduled departure at {sched_dep_hhmm} IST" if sched_dep_hhmm else "Yet to start",
            data_availability="UNAVAILABLE" if (provider_error or provider_empty or observation_stale) else "AVAILABLE",
            route_mode="PLANNED_WHITE",
            show_marker=False,
            progress_pct=0.0,
            status_note=None,
            evidence_source="TIMETABLE_SCHEDULE",
            evidence_confidence="HIGH",
        )

    # 7. At/after scheduled origin departure: fresh authoritative provider running evidence
    if (eff_status in ("RUNNING", "DELAYED") or has_eff_live_pos) and not is_before_sched_dep:
        return _build_payload(
            "RUNNING",
            passenger_status="RUNNING",
            operational_status="DELAYED" if eff_status == "DELAYED" else "RUNNING",
            status_message=(
                f"Departure delayed by {eff_delay} minutes"
                if eff_status == "DELAYED" and eff_delay is not None and eff_delay > 0
                else None
            ),
            data_availability="AVAILABLE",
            route_mode="PROGRESS_SPLIT",
            show_marker=bool(has_eff_live_pos),
            status_note=None,
            evidence_source="LIVE_POSITION" if has_eff_live_pos else "PROVIDER_STATUS",
            evidence_confidence="HIGH" if (has_eff_live_pos or verified_actual_dep) else "MEDIUM",
        )

    # 8. Explicit provider failure or empty response -> STATUS_UNAVAILABLE (never CANCELLED)
    if provider_error or provider_empty or observation_stale or instance_mismatch:
        return _build_payload(
            "UNKNOWN",
            passenger_status="YET TO START",
            operational_status="STATUS_UNAVAILABLE",
            status_message="Live running status is currently unavailable. This does not confirm cancellation.",
            data_availability="UNAVAILABLE",
            route_mode="PLANNED_WHITE",
            show_marker=False,
            progress_pct=0.0,
            status_note=None,
            evidence_source="PROVIDER_UNAVAILABLE",
            evidence_confidence="LOW",
        )

    # 9. Scheduled departure time has passed with no verified departure, cancellation, or error
    if sched_dep_dt is not None and now_dt >= sched_dep_dt and not verified_actual_dep:
        # Preserve legacy UPCOMING next-service lookup ONLY when running_days is known and svc_date >= today_ist
        next_date = (
            find_next_scheduled_service_date(
                max(svc_date, today_ist),
                running_days,
                include_after_date=False,
            )
            if svc_date >= today_ist and running_days is not None
            else None
        )
        next_dep = (
            compute_scheduled_datetime_ist(next_date, scheduled_departure_str, 1)
            if next_date and scheduled_departure_str
            else None
        )
        return _build_payload(
            "UNKNOWN",
            passenger_status="YET TO START",
            operational_status="SCHEDULED",
            status_message=f"Scheduled departure was {sched_dep_hhmm} IST. Actual departure is not yet confirmed.",
            data_availability="PARTIAL",
            route_mode="PLANNED_WHITE",
            show_marker=False,
            progress_pct=0.0,
            next_svc_date=next_date,
            next_dep_dt=next_dep,
            status_note=None,
            evidence_source="INSUFFICIENT_DEPARTURE_EVIDENCE",
            evidence_confidence="LOW",
        )

    # 10. UPCOMING fallback when provider explicitly reports upcoming/scheduled without timetable clock
    if eff_status == "YET_TO_START" and (sched_dep_dt is None or now_dt < sched_dep_dt):
        return _build_payload(
            "UPCOMING",
            passenger_status="YET TO START",
            operational_status="YET_TO_START",
            status_message=f"Scheduled departure at {sched_dep_hhmm} IST" if sched_dep_hhmm else "Yet to start",
            data_availability="AVAILABLE",
            route_mode="PLANNED_WHITE",
            show_marker=False,
            progress_pct=0.0,
            status_note=None,
            evidence_source="PROVIDER_SCHEDULED",
            evidence_confidence="MEDIUM",
        )

    return _build_payload(
        "UNKNOWN",
        passenger_status="YET TO START",
        operational_status="STATUS_UNAVAILABLE",
        status_message="Live running status is currently unavailable. This does not confirm cancellation.",
        data_availability="UNAVAILABLE",
        route_mode="PLANNED_WHITE",
        show_marker=False,
        progress_pct=0.0,
        status_note=None,
        evidence_source="INSUFFICIENT_EVIDENCE",
        evidence_confidence="LOW",
    )


def resolve_train_lifecycle_from_db(
    db: Session,
    *,
    train_number: str,
    service_date: date | None = None,
    provider_status: str | None = None,
    loco_status: str | None = None,
    ntes_status: str | None = None,
    has_live_position: bool = False,
    actual_final_arrival_at: str | None = None,
    actual_departure_at: str | None = None,
    provider_completed_at: str | None = None,
    provider_reported_completed: bool = False,
    cancelled: bool = False,
    loco_cancelled: bool = False,
    ntes_cancelled: bool = False,
    not_operated: bool = False,
    provider_error: bool = False,
    provider_empty: bool = False,
    observation_timestamp: str | None = None,
    delay_minutes: int | None = None,
    provider_service_date: date | None = None,
    reference_now: datetime | None = None,
) -> dict[str, Any]:
    """
    Load timetable/journey metadata from TrainCatalogue / TrainCatalogueStop / Journey
    and delegate to resolve_journey_lifecycle.
    """
    cleaned = str(train_number or "").strip()
    cat = db.execute(
        select(TrainCatalogue).where(TrainCatalogue.train_number == cleaned)
    ).scalar_one_or_none()

    stops = []
    if cat is not None:
        stops = (
            db.execute(
                select(TrainCatalogueStop)
                .where(TrainCatalogueStop.catalogue_id == cat.id)
                .order_by(TrainCatalogueStop.sequence.asc())
            )
            .scalars()
            .all()
        )

    origin_station = None
    dest_station = None
    sched_dep_str = None
    sched_arr_str = None
    dest_day = 1
    running_days = cat.running_days if cat else None

    if stops:
        first_s = stops[0]
        last_s = stops[-1]
        origin_station = {
            "station_code": first_s.station_code,
            "station_name": first_s.station_name,
        }
        dest_station = {
            "station_code": last_s.station_code,
            "station_name": last_s.station_name,
        }
        sched_dep_str = first_s.scheduled_departure or first_s.scheduled_arrival
        sched_arr_str = last_s.scheduled_arrival or last_s.scheduled_departure
        dest_day = int(last_s.journey_day or 1)
    elif cat is not None:
        origin_station = {
            "station_code": cat.source_station_code,
            "station_name": cat.source_station_name,
        }
        dest_station = {
            "station_code": cat.destination_station_code,
            "station_name": cat.destination_station_name,
        }

    # Check stored Journey/JourneyStop actuals if not explicitly supplied
    eff_actual_arr = actual_final_arrival_at
    eff_actual_dep = actual_departure_at
    eff_status = provider_status
    eff_svc_date = service_date

    train_row = db.execute(
        select(Train).where(Train.train_number == cleaned)
    ).scalar_one_or_none()
    if train_row is not None:
        j_stmt = select(Journey).where(Journey.train_id == train_row.id)
        if eff_svc_date is not None:
            j_stmt = j_stmt.where(Journey.journey_date == eff_svc_date)
        else:
            j_stmt = j_stmt.order_by(Journey.journey_date.desc())
        journey = db.execute(j_stmt).scalars().first()
        if journey is not None:
            from app.models.journey import JourneyStop

            if eff_svc_date is None:
                eff_svc_date = journey.journey_date
            if not eff_status:
                eff_status = journey.journey_status
            if eff_actual_dep is None and journey.actual_first_departure_at is not None:
                first_js = db.execute(
                    select(JourneyStop)
                    .where(JourneyStop.journey_id == journey.id)
                    .order_by(JourneyStop.stop_sequence.asc())
                ).scalars().first()
                if first_js is None or not first_js.departure_is_dynamic:
                    eff_actual_dep = journey.actual_first_departure_at
            if eff_actual_arr is None and journey.actual_final_arrival_at is not None:
                last_js = db.execute(
                    select(JourneyStop)
                    .where(JourneyStop.journey_id == journey.id)
                    .order_by(JourneyStop.stop_sequence.desc())
                ).scalars().first()
                if last_js is None or not last_js.arrival_is_dynamic:
                    eff_actual_arr = journey.actual_final_arrival_at

    result = resolve_journey_lifecycle(
        train_number=cleaned,
        service_date=eff_svc_date,
        origin_station=origin_station,
        destination_station=dest_station,
        scheduled_departure_str=sched_dep_str,
        scheduled_arrival_str=sched_arr_str,
        destination_journey_day=dest_day,
        running_days=running_days,
        provider_status=eff_status,
        loco_status=loco_status,
        ntes_status=ntes_status,
        has_live_position=has_live_position,
        actual_final_arrival_at=eff_actual_arr,
        actual_departure_at=eff_actual_dep,
        provider_completed_at=provider_completed_at,
        provider_reported_completed=provider_reported_completed,
        cancelled=cancelled,
        loco_cancelled=loco_cancelled,
        ntes_cancelled=ntes_cancelled,
        not_operated=not_operated,
        provider_error=provider_error,
        provider_empty=provider_empty,
        observation_timestamp=observation_timestamp,
        delay_minutes=delay_minutes,
        provider_service_date=provider_service_date,
        reference_now=reference_now,
    )
    _persist_lifecycle_record(db, result, provider_status=eff_status, cancelled=cancelled)
    return result


def _persist_lifecycle_record(
    db: Session,
    payload: dict[str, Any],
    *,
    provider_status: str | None = None,
    cancelled: bool = False,
) -> None:
    """Safely upsert resolved lifecycle state into `train_journey_lifecycles`."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    try:
        svc_date_val = date.fromisoformat(payload["service_date"])
        comp_ts = parse_iso_datetime_ist(payload.get("completion_timestamp"))
        comp_exp = (
            comp_ts + timedelta(seconds=RECENTLY_COMPLETED_GRACE_SECONDS)
            if comp_ts is not None
            else None
        )
        next_dt = (
            date.fromisoformat(payload["next_service_date"])
            if payload.get("next_service_date")
            else None
        )
        now_val = now_ist()
        stmt = pg_insert(TrainJourneyLifecycle).values(
            train_number=payload["train_number"],
            service_date=svc_date_val,
            scheduled_origin_departure=parse_iso_datetime_ist(
                payload.get("scheduled_departure")
            ),
            scheduled_final_arrival=parse_iso_datetime_ist(
                payload.get("scheduled_arrival")
            ),
            actual_origin_departure=parse_iso_datetime_ist(
                payload.get("actual_departure")
            ),
            actual_final_arrival=parse_iso_datetime_ist(
                payload.get("actual_final_arrival")
            ),
            provider_status=provider_status,
            is_cancelled=bool(cancelled or payload["lifecycle_state"] == "CANCELLED"),
            completion_evidence_source=payload.get("completion_evidence_source"),
            evidence_source=payload.get("evidence_source"),
            evidence_confidence=payload.get("evidence_confidence"),
            internal_lifecycle_state=payload["lifecycle_state"],
            passenger_status=payload["passenger_status"],
            completion_expires_at=comp_exp,
            next_scheduled_service_date=next_dt,
            last_verified_at=now_val,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_train_journey_lifecycles_num_date",
            set_={
                "scheduled_origin_departure": stmt.excluded.scheduled_origin_departure,
                "scheduled_final_arrival": stmt.excluded.scheduled_final_arrival,
                "actual_origin_departure": stmt.excluded.actual_origin_departure,
                "actual_final_arrival": stmt.excluded.actual_final_arrival,
                "provider_status": stmt.excluded.provider_status,
                "is_cancelled": stmt.excluded.is_cancelled,
                "completion_evidence_source": stmt.excluded.completion_evidence_source,
                "evidence_source": stmt.excluded.evidence_source,
                "evidence_confidence": stmt.excluded.evidence_confidence,
                "internal_lifecycle_state": stmt.excluded.internal_lifecycle_state,
                "passenger_status": stmt.excluded.passenger_status,
                "completion_expires_at": stmt.excluded.completion_expires_at,
                "next_scheduled_service_date": stmt.excluded.next_scheduled_service_date,
                "last_verified_at": stmt.excluded.last_verified_at,
            },
        )
        db.execute(stmt)
        db.commit()
    except Exception:
        db.rollback()


def audit_and_backfill_catalogue_lifecycles(
    db: Session, *, reference_now: datetime | None = None
) -> dict[str, Any]:
    """
    Audit and persist baseline lifecycle states across all active TrainCatalogue trains.
    """
    from collections import Counter
    from sqlalchemy import text

    now_dt = now_ist(reference_now)
    cats = db.execute(
        select(TrainCatalogue.train_number, TrainCatalogue.running_days).where(
            TrainCatalogue.is_active.is_(True)
        )
    ).all()
    stop_bounds = db.execute(
        text(
            """
            WITH ranked AS (
                SELECT tcs.train_number, tcs.sequence, tcs.scheduled_departure, tcs.scheduled_arrival, tcs.journey_day,
                       ROW_NUMBER() OVER (PARTITION BY tcs.train_number ORDER BY tcs.sequence ASC) AS rn_asc,
                       ROW_NUMBER() OVER (PARTITION BY tcs.train_number ORDER BY tcs.sequence DESC) AS rn_desc
                FROM train_catalogue_stops tcs
            )
            SELECT train_number,
                   max(CASE WHEN rn_asc = 1 THEN COALESCE(scheduled_departure, scheduled_arrival) END) AS first_dep,
                   max(CASE WHEN rn_desc = 1 THEN COALESCE(scheduled_arrival, scheduled_departure) END) AS last_arr,
                   max(CASE WHEN rn_desc = 1 THEN journey_day END) AS last_day
            FROM ranked
            GROUP BY train_number
            """
        )
    ).all()
    bounds_map = {r[0]: (r[1], r[2], r[3]) for r in stop_bounds}

    internal_counts: Counter[str] = Counter()
    passenger_counts: Counter[str] = Counter()

    for tn, rdays in cats:
        b = bounds_map.get(tn)
        dep, arr, dday = b if b else (None, None, 1)
        res = resolve_journey_lifecycle(
            train_number=tn,
            scheduled_departure_str=dep,
            scheduled_arrival_str=arr,
            destination_journey_day=dday,
            running_days=rdays,
            reference_now=now_dt,
        )
        internal_counts[res["lifecycle_state"]] += 1
        passenger_counts[res["passenger_status"]] += 1
        _persist_lifecycle_record(db, res)

    return {
        "total_catalogue_trains": len(cats),
        "internal_state_counts": dict(internal_counts),
        "passenger_status_counts": dict(passenger_counts),
    }
