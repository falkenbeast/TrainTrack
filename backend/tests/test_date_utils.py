from datetime import date, datetime, timezone
from pathlib import Path
import sys
import unittest


BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.utils.date_utils import (  # noqa: E402
    IST_TIMEZONE,
    UTC_TIMEZONE,
    parse_delay_minutes,
    parse_journey_date,
    parse_ntes_full_datetime,
    parse_ntes_iso_datetime,
    parse_ntes_time_dict,
    parse_time_only_with_reference,
    resolve_ntes_day_month_datetime,
    to_ist,
    to_utc,
)


class TestDateUtils(unittest.TestCase):
    """Tests for Asia/Kolkata parsing, UTC conversion, and year/day rollovers."""

    def test_same_day_timestamp(self):
        dt = resolve_ntes_day_month_datetime(
            "13:38",
            "23-Dec",
            journey_date="2026-12-23",
        )
        self.assertEqual(
            dt,
            datetime(2026, 12, 23, 13, 38, tzinfo=IST_TIMEZONE),
        )
        utc_dt = to_utc(dt)
        self.assertEqual(utc_dt.tzinfo, UTC_TIMEZONE)
        self.assertEqual(utc_dt, datetime(2026, 12, 23, 8, 8, tzinfo=UTC_TIMEZONE))

    def test_year_rollover_december_to_january(self):
        dt = resolve_ntes_day_month_datetime(
            "02:15",
            "01-Jan",
            journey_date="2026-12-31",
        )
        self.assertEqual(
            dt,
            datetime(2027, 1, 1, 2, 15, tzinfo=IST_TIMEZONE),
        )

    def test_month_rollover(self):
        dt = resolve_ntes_day_month_datetime(
            "04:10",
            "01-Mar",
            journey_date="2026-02-28",
        )
        self.assertEqual(
            dt,
            datetime(2026, 3, 1, 4, 10, tzinfo=IST_TIMEZONE),
        )

    def test_multi_day_journey_does_not_misread_year(self):
        day1 = resolve_ntes_day_month_datetime(
            "16:00",
            "10-Nov",
            journey_date="2026-11-10",
        )
        day3 = resolve_ntes_day_month_datetime(
            "09:30",
            "12-Nov",
            journey_date="2026-11-10",
            reference_dt=day1,
        )
        self.assertEqual(
            day3,
            datetime(2026, 11, 12, 9, 30, tzinfo=IST_TIMEZONE),
        )

    def test_time_only_midnight_rollover(self):
        prev = datetime(2026, 12, 23, 23, 50, tzinfo=IST_TIMEZONE)
        next_dt = parse_time_only_with_reference(
            "00:15",
            reference_date=date(2026, 12, 23),
            previous_dt=prev,
        )
        self.assertEqual(
            next_dt,
            datetime(2026, 12, 24, 0, 15, tzinfo=IST_TIMEZONE),
        )

    def test_full_ntes_datetime_and_iso_conversion(self):
        full_dt = parse_ntes_full_datetime("23-Dec-2026 13:38")
        self.assertEqual(
            full_dt,
            datetime(2026, 12, 23, 13, 38, tzinfo=IST_TIMEZONE),
        )

        iso_utc = parse_ntes_iso_datetime("2026-12-23T13:38:00+05:30")
        self.assertEqual(
            iso_utc,
            datetime(2026, 12, 23, 8, 8, tzinfo=UTC_TIMEZONE),
        )

    def test_ntes_time_dict_dynamic_and_missing(self):
        utc_dt, is_dyn = parse_ntes_time_dict(
            {"time": "14:20", "date": "23-Dec", "is_dynamic": True},
            journey_date="2026-12-23",
        )
        self.assertTrue(is_dyn)
        self.assertEqual(utc_dt, datetime(2026, 12, 23, 8, 50, tzinfo=UTC_TIMEZONE))

        none_dt, none_dyn = parse_ntes_time_dict(None, journey_date="2026-12-23")
        self.assertIsNone(none_dt)
        self.assertFalse(none_dyn)

    def test_invalid_and_missing_values(self):
        self.assertIsNone(parse_journey_date("not-a-date"))
        self.assertIsNone(parse_journey_date(None))
        self.assertIsNone(parse_ntes_full_datetime("invalid"))
        self.assertIsNone(parse_ntes_iso_datetime(""))
        self.assertIsNone(
            resolve_ntes_day_month_datetime("25:99", "23-Dec", "2026-12-23")
        )
        self.assertIsNone(
            resolve_ntes_day_month_datetime("12:00", "31-Feb", "2026-02-28")
        )

    def test_delay_parsing(self):
        self.assertEqual(parse_delay_minutes("On Time"), 0)
        self.assertEqual(parse_delay_minutes("45 min"), 45)
        self.assertEqual(parse_delay_minutes("01:13 Hr"), 73)
        self.assertEqual(parse_delay_minutes("01:15 Hr"), 75)
        self.assertEqual(parse_delay_minutes("1 Hr 13 Min"), 73)
        self.assertEqual(parse_delay_minutes("2 Hr"), 120)
        self.assertIsNone(parse_delay_minutes("unknown"))
        self.assertIsNone(parse_delay_minutes(None))


if __name__ == "__main__":
    unittest.main()
