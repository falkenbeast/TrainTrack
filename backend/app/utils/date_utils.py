from datetime import date, datetime, timedelta, timezone
import re
from typing import Any
from zoneinfo import ZoneInfo


IST_TIMEZONE = ZoneInfo("Asia/Kolkata")
UTC_TIMEZONE = timezone.utc

_MONTH_ABBR_TO_NUM = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}


def parse_journey_date(value: date | str | None) -> date | None:
    """Parse an ISO YYYY-MM-DD journey date string or pass through a date."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None

    cleaned = value.strip()
    if not cleaned:
        return None

    try:
        return datetime.strptime(cleaned, "%Y-%m-%d").date()
    except ValueError:
        return None


def to_ist(dt: datetime) -> datetime:
    """Return a timezone-aware datetime in Asia/Kolkata."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST_TIMEZONE)
    return dt.astimezone(IST_TIMEZONE)


def to_utc(dt: datetime | None) -> datetime | None:
    """Convert a datetime (assumed Asia/Kolkata if naive) to UTC-aware."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST_TIMEZONE)
    return dt.astimezone(UTC_TIMEZONE)


def parse_time_only(value: str | None) -> tuple[int, int] | None:
    """Parse an HH:MM time string into (hour, minute)."""
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", value)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour, minute


def parse_time_only_with_reference(
    time_str: str | None,
    reference_date: date,
    previous_dt: datetime | None = None,
) -> datetime | None:
    """
    Resolve an HH:MM time string against a reference date in Asia/Kolkata,
    rolling forward by one day if it crosses midnight relative to previous_dt.
    """
    parsed = parse_time_only(time_str)
    if parsed is None:
        return None

    hour, minute = parsed
    candidate = datetime(
        reference_date.year,
        reference_date.month,
        reference_date.day,
        hour,
        minute,
        tzinfo=IST_TIMEZONE,
    )

    if previous_dt is not None:
        prev_ist = to_ist(previous_dt)
        if candidate < prev_ist:
            candidate += timedelta(days=1)

    return candidate


def parse_ntes_full_datetime(value: str | None) -> datetime | None:
    """
    Parse an NTES 'DD-Mon-YYYY HH:MM' string into an Asia/Kolkata datetime.
    """
    if not isinstance(value, str):
        return None
    cleaned = re.sub(r"\s+", " ", value).strip()
    match = re.fullmatch(
        r"(\d{1,2})-([A-Za-z]{3})-(\d{4})\s+(\d{1,2}):(\d{2})",
        cleaned,
    )
    if not match:
        return None

    day = int(match.group(1))
    month = _MONTH_ABBR_TO_NUM.get(match.group(2).lower())
    year = int(match.group(3))
    hour = int(match.group(4))
    minute = int(match.group(5))

    if month is None or not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None

    try:
        return datetime(year, month, day, hour, minute, tzinfo=IST_TIMEZONE)
    except ValueError:
        return None


def parse_ntes_iso_datetime(value: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    return to_utc(parsed)


def resolve_ntes_day_month_datetime(
    time_str: str | None,
    date_str: str | None,
    journey_date: date | str,
    reference_dt: datetime | None = None,
) -> datetime | None:
    """
    Resolve NTES time + date strings (DD-Mon or DD-Mon-YYYY) to an
    Asia/Kolkata-aware datetime, handling midnight, month, and year rollovers.
    """
    parsed_time = parse_time_only(time_str)
    if parsed_time is None or not isinstance(date_str, str):
        return None

    hour, minute = parsed_time
    cleaned_date = date_str.strip()

    # Full DD-Mon-YYYY date present (e.g., current_position detail row)
    full_match = re.fullmatch(
        r"(\d{1,2})-([A-Za-z]{3})-(\d{4})",
        cleaned_date,
    )
    if full_match:
        day = int(full_match.group(1))
        month = _MONTH_ABBR_TO_NUM.get(full_match.group(2).lower())
        year = int(full_match.group(3))
        if month is None:
            return None
        try:
            return datetime(year, month, day, hour, minute, tzinfo=IST_TIMEZONE)
        except ValueError:
            return None

    # Day-month only (e.g., "23-Dec" or "01-Jan")
    dm_match = re.fullmatch(r"(\d{1,2})-([A-Za-z]{3})", cleaned_date)
    if not dm_match:
        return None

    day = int(dm_match.group(1))
    month = _MONTH_ABBR_TO_NUM.get(dm_match.group(2).lower())
    j_date = parse_journey_date(journey_date)
    if month is None or j_date is None:
        return None

    anchor_date = to_ist(reference_dt).date() if reference_dt is not None else j_date

    candidates: list[date] = []
    for year in (anchor_date.year - 1, anchor_date.year, anchor_date.year + 1):
        try:
            candidates.append(date(year, month, day))
        except ValueError:
            continue

    if not candidates:
        return None

    # Pick the calendar date closest to the anchor date; this cleanly resolves
    # multi-day journeys as well as Dec->Jan year rollovers without misreading
    # legitimate multi-day spans as year rollovers.
    best_date = min(
        candidates,
        key=lambda d: (abs((d - anchor_date).days), d < j_date),
    )

    return datetime(
        best_date.year,
        best_date.month,
        best_date.day,
        hour,
        minute,
        tzinfo=IST_TIMEZONE,
    )


def parse_ntes_time_dict(
    time_dict: dict[str, Any] | None,
    journey_date: date | str,
    reference_dt: datetime | None = None,
) -> tuple[datetime | None, bool]:
    """
    Convert an NTES time entry {'time', 'date', 'is_dynamic'} into
    (utc_datetime, is_dynamic).
    """
    if not isinstance(time_dict, dict):
        return None, False

    is_dynamic = bool(time_dict.get("is_dynamic", False))
    ist_dt = resolve_ntes_day_month_datetime(
        time_str=time_dict.get("time"),
        date_str=time_dict.get("date"),
        journey_date=journey_date,
        reference_dt=reference_dt,
    )
    return to_utc(ist_dt), is_dynamic


def parse_delay_minutes(value: str | int | None) -> int | None:
    """
    Normalize NTES delay labels into integer minutes.

    Preserves validated scraper behaviour:
      On Time     -> 0
      45 min      -> 45
      01:13 Hr    -> 73
      1 Hr 13 Min -> 73
      2 Hr        -> 120
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if not isinstance(value, str):
        return None

    cleaned = re.sub(r"\s+", " ", value).strip()
    if not cleaned:
        return None

    if cleaned.lower() in {"on time", "ontime"}:
        return 0

    clock_match = re.search(r"\b(\d{1,2}):(\d{2})\s*Hr\b", cleaned, re.I)
    if clock_match:
        return int(clock_match.group(1)) * 60 + int(clock_match.group(2))

    hours_match = re.search(r"\b(\d+)\s*Hr\b", cleaned, re.I)
    minutes_match = re.search(r"\b(\d+)\s*Min\b", cleaned, re.I)

    total = 0
    if hours_match:
        total += int(hours_match.group(1)) * 60
    if minutes_match:
        total += int(minutes_match.group(1))

    return total if (hours_match or minutes_match) else None
