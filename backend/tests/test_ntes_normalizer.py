from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest


BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.utils.ntes_normalizer import (  # noqa: E402
    normalize_journey_status,
    normalize_ntes_payload,
    normalize_station_code,
    normalize_station_name,
)


class TestNTESNormalizer(unittest.TestCase):
    """Tests for NTES payload normalization and incomplete-record preservation."""

    def test_station_code_and_name_normalization(self):
        self.assertEqual(normalize_station_code(" ndls "), "NDLS")
        self.assertEqual(normalize_station_code("khbh."), "KHBH")
        self.assertIsNone(normalize_station_code(None))
        self.assertIsNone(normalize_station_code("   "))

        self.assertEqual(normalize_station_name("  NEW   DELHI "), "NEW DELHI")
        self.assertEqual(normalize_station_name("NDLS"), "NDLS")

    def test_journey_status_never_infers_cancelled(self):
        self.assertEqual(normalize_journey_status("running"), "RUNNING")
        self.assertEqual(normalize_journey_status(None), "DATA_AVAILABLE")
        self.assertEqual(normalize_journey_status("UNKNOWN_TEXT"), "DATA_AVAILABLE")
        self.assertEqual(normalize_journey_status("CANCELLED"), "CANCELLED")

    def test_full_payload_with_incomplete_and_repeated_stations(self):
        payload = {
            "train_number": " 12301 ",
            "train_name": "HOWRAH   RAJDHANI",
            "journey_date": "2026-12-31",
            "journey_status": "RUNNING",
            "route": "HWH - NDLS",
            "progress_percentage": 42,
            "total_distance_km": 1447,
            "current_distance_km": 600,
            "source_website": "https://enquiry.indianrail.gov.in/mntes/",
            "retrieved_at": "2026-12-31T23:55:00+05:30",
            "current_position": {
                "station_name": "HARDOI KARNA BLOCK H",
                "station_code": "khbh",
                "departure_time": "00:10",
                "departure_date": "01-Jan",
                "updated_at": "01-Jan-2027 00:15",
            },
            "upcoming_station": {
                "station_name": "NEW DELHI",
                "station_code": "ndls",
                "status": "UPCOMING",
                "distance_km": 1447,
            },
            "stations": [
                {
                    "station_name": "  HOWRAH JN ",
                    "station_code": "hwh",
                    "platform": "9",
                    "distance_km": 0,
                    "is_stopping": True,
                    "is_non_stopping": False,
                    "arrival": None,
                    "departure": {
                        "scheduled": {"time": "16:50", "date": "31-Dec", "is_dynamic": False},
                        "actual": {"time": "16:50", "date": "31-Dec", "is_dynamic": False},
                        "delay": "On Time",
                        "delay_minutes": 0,
                    },
                },
                {
                    # Incomplete station: missing station_code and platform
                    "station_name": "UNKNOWN HALT",
                    "station_code": None,
                    "platform": None,
                    "distance_km": None,
                    "is_stopping": False,
                    "is_non_stopping": True,
                    "arrival": None,
                    "departure": None,
                },
                {
                    # Year rollover + dynamic ETA
                    "station_name": "NEW DELHI",
                    "station_code": "NDLS",
                    "platform": "16",
                    "distance_km": 1447,
                    "is_stopping": True,
                    "is_non_stopping": False,
                    "arrival": {
                        "scheduled": {"time": "10:05", "date": "01-Jan", "is_dynamic": False},
                        "actual": {"time": "11:20", "date": "01-Jan", "is_dynamic": True},
                        "delay": "01:15 Hr",
                        "delay_minutes": 75,
                    },
                    "departure": None,
                },
                {
                    # Repeated station name at a different sequence
                    "station_name": "NEW DELHI",
                    "station_code": "NDLS",
                    "platform": "16",
                    "distance_km": 1447,
                    "is_stopping": True,
                    "is_non_stopping": False,
                    "arrival": None,
                    "departure": None,
                },
            ],
        }

        norm = normalize_ntes_payload(payload)
        self.assertEqual(norm["train_number"], "12301")
        self.assertEqual(norm["train_name"], "HOWRAH RAJDHANI")
        self.assertEqual(len(norm["stations"]), 4)

        # Incomplete station preserved with nullable station_code
        incomplete = norm["stations"][1]
        self.assertEqual(incomplete["stop_sequence"], 2)
        self.assertEqual(incomplete["station_name"], "UNKNOWN HALT")
        self.assertIsNone(incomplete["station_code"])
        self.assertFalse(incomplete["is_stopping"])

        # Year rollover + dynamic indicator preserved + UTC-aware
        ndls = norm["stations"][2]
        self.assertTrue(ndls["arrival"]["is_dynamic"])
        self.assertEqual(ndls["arrival"]["delay_minutes"], 75)
        self.assertEqual(
            ndls["arrival"]["scheduled_at"],
            datetime(2027, 1, 1, 4, 35, tzinfo=timezone.utc),
        )
        self.assertEqual(
            ndls["arrival"]["actual_at"],
            datetime(2027, 1, 1, 5, 50, tzinfo=timezone.utc),
        )

        # Repeated station at sequence 4 preserved
        self.assertEqual(norm["stations"][3]["stop_sequence"], 4)

        # Current position timestamps resolved to UTC
        self.assertEqual(
            norm["current_position"]["last_departed_at"],
            datetime(2026, 12, 31, 18, 40, tzinfo=timezone.utc),
        )
        self.assertEqual(
            norm["current_position"]["source_updated_at"],
            datetime(2026, 12, 31, 18, 45, tzinfo=timezone.utc),
        )


if __name__ == "__main__":
    unittest.main()
