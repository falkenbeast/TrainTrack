from pathlib import Path
import sys
import unittest

from sqlalchemy import func, select
from sqlalchemy.orm import Session


BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import engine  # noqa: E402
from app.models import Journey, JourneyStop, Train  # noqa: E402
from app.services.historical_collection_service import (  # noqa: E402
    ALREADY_COLLECTED,
    COLLECTED,
    COLLECTION_FAILED,
    DRY_RUN_PENDING,
    NO_DATA_AVAILABLE,
    SOURCE_UNAVAILABLE,
    collect_historical_date_range,
    collect_historical_journey,
)


def _historical_payload(
    *,
    train_number: str = "99301",
    journey_date: str = "2026-12-20",
    journey_status: str = "COMPLETED",
    missing_code: bool = False,
) -> dict:
    day = journey_date.split("-")[2]
    return {
        "train_number": train_number,
        "train_name": "HIST EXPRESS",
        "journey_date": journey_date,
        "journey_date_found": True,
        "journey_status": journey_status,
        "route": "HWH_H - NDLS_H",
        "progress_percentage": 100 if journey_status == "COMPLETED" else 50,
        "current_position": None,
        "current_distance_km": 1447,
        "upcoming_station": None,
        "total_distance_km": 1447,
        "station_count": 2,
        "stations": [
            {
                "station_name": "HOWRAH JN",
                "station_code": None if missing_code else "HWH_H",
                "platform": "9",
                "distance_km": 0,
                "is_stopping": True,
                "is_non_stopping": False,
                "arrival": None,
                "departure": {
                    "scheduled": {"time": "16:50", "date": f"{day}-Dec", "is_dynamic": False},
                    "actual": {"time": "16:55", "date": f"{day}-Dec", "is_dynamic": False},
                    "delay": "5 Min",
                    "delay_minutes": 5,
                },
            },
            {
                "station_name": "NEW DELHI",
                "station_code": "NDLS_H",
                "platform": "16",
                "distance_km": 1447,
                "is_stopping": True,
                "is_non_stopping": False,
                "arrival": {
                    "scheduled": {"time": "22:00", "date": f"{day}-Dec", "is_dynamic": False},
                    "actual": {"time": "22:30", "date": f"{day}-Dec", "is_dynamic": False},
                    "delay": "30 Min",
                    "delay_minutes": 30,
                },
                "departure": None,
            },
        ],
        "raw_text": f"{train_number} HIST EXPRESS",
        "source_website": "https://enquiry.indianrail.gov.in/mntes/",
        "retrieved_at": "2026-12-23T18:00:00+05:30",
    }


class TestHistoricalCollection(unittest.TestCase):
    """Transaction-isolated tests for historical journey collection."""

    def setUp(self):
        self.connection = engine.connect()
        self.outer_tx = self.connection.begin()
        self.db = Session(
            bind=self.connection,
            join_transaction_mode="create_savepoint",
        )

    def tearDown(self):
        self.db.close()
        self.outer_tx.rollback()
        self.connection.close()

    def test_successful_collection_and_timing_preservation(self):
        res = collect_historical_journey(
            self.db,
            "99301",
            "2026-12-20",
            scraper_fn=lambda tn, jd: _historical_payload(train_number=tn, journey_date=jd),
        )
        self.assertEqual(res["status"], COLLECTED)
        self.assertEqual(res["journey_status"], "COMPLETED")
        self.assertEqual(res["stop_count"], 2)

        journey = self.db.get(Journey, res["journey_id"])
        self.assertEqual(journey.overall_delay_minutes, 30)
        self.assertNotEqual(
            journey.scheduled_first_departure_at,
            journey.actual_first_departure_at,
        )

    def test_already_collected_and_idempotent_repeated_collection(self):
        calls = 0

        def _scraper(tn, jd):
            nonlocal calls
            calls += 1
            return _historical_payload(train_number=tn, journey_date=jd)

        first = collect_historical_journey(
            self.db, "99302", "2026-12-20", scraper_fn=_scraper
        )
        second = collect_historical_journey(
            self.db, "99302", "2026-12-20", scraper_fn=_scraper
        )

        self.assertEqual(first["status"], COLLECTED)
        self.assertEqual(second["status"], ALREADY_COLLECTED)
        self.assertEqual(calls, 1)

        train = self.db.execute(
            select(Train).where(Train.train_number == "99302")
        ).scalar_one()
        count = self.db.execute(
            select(func.count(Journey.id)).where(Journey.train_id == train.id)
        ).scalar_one()
        self.assertEqual(count, 1)

    def test_unavailable_date_does_not_create_fake_or_cancelled_journey(self):
        def _unavailable(tn, jd):
            raise RuntimeError(f"NTES did not return a journey panel for {jd}.")

        res = collect_historical_journey(
            self.db, "99303", "2026-12-10", scraper_fn=_unavailable
        )
        self.assertEqual(res["status"], NO_DATA_AVAILABLE)
        self.assertIsNone(res["journey_id"])

        train = self.db.execute(
            select(Train).where(Train.train_number == "99303")
        ).scalar_one_or_none()
        self.assertIsNone(train)

    def test_source_unavailable_classification(self):
        def _timeout(tn, jd):
            raise RuntimeError(
                "NTES page, jQuery, or train search did not finish loading within the expected time."
            )

        res = collect_historical_journey(
            self.db, "99304", "2026-12-21", scraper_fn=_timeout
        )
        self.assertEqual(res["status"], SOURCE_UNAVAILABLE)

    def test_missing_station_code_preserved(self):
        res = collect_historical_journey(
            self.db,
            "99305",
            "2026-12-21",
            scraper_fn=lambda tn, jd: _historical_payload(
                train_number=tn, journey_date=jd, missing_code=True
            ),
        )
        self.assertEqual(res["status"], COLLECTED)
        stops = self.db.execute(
            select(JourneyStop)
            .where(JourneyStop.journey_id == res["journey_id"])
            .order_by(JourneyStop.stop_sequence)
        ).scalars().all()
        self.assertEqual(len(stops), 2)
        self.assertIsNone(stops[0].station_id)
        self.assertEqual(stops[0].raw_station_name, "HOWRAH JN")

    def test_date_range_iteration_throttling_and_resume(self):
        sleeps: list[float] = []

        def _scraper(tn, jd):
            if jd == "2026-12-20":
                raise RuntimeError(f"NTES did not return a journey panel for {jd}.")
            return _historical_payload(train_number=tn, journey_date=jd)

        summary = collect_historical_date_range(
            self.db,
            "99306",
            "2026-12-20",
            "2026-12-22",
            delay_seconds=2.5,
            scraper_fn=_scraper,
            sleep_fn=sleeps.append,
        )
        self.assertEqual(summary["counts"]["no_data_available"], 1)
        self.assertEqual(summary["counts"]["collected"], 2)
        self.assertEqual(sleeps, [2.5, 2.5])

        # Re-run: 2026-12-21 and 2026-12-22 are skipped as ALREADY_COLLECTED
        resumed = collect_historical_date_range(
            self.db,
            "99306",
            "2026-12-20",
            "2026-12-22",
            delay_seconds=2.5,
            scraper_fn=_scraper,
            sleep_fn=sleeps.append,
        )
        self.assertEqual(resumed["counts"]["already_collected"], 2)
        self.assertEqual(resumed["counts"]["no_data_available"], 1)

    def test_interrupted_collection_preserves_completed_dates(self):
        def _interrupt_on_second(tn, jd):
            if jd == "2026-12-21":
                raise KeyboardInterrupt()
            return _historical_payload(train_number=tn, journey_date=jd)

        summary = collect_historical_date_range(
            self.db,
            "99307",
            "2026-12-20",
            "2026-12-22",
            delay_seconds=0,
            scraper_fn=_interrupt_on_second,
        )
        self.assertTrue(summary["interrupted"])
        self.assertEqual(summary["counts"]["collected"], 1)

        train = self.db.execute(
            select(Train).where(Train.train_number == "99307")
        ).scalar_one()
        journeys = self.db.execute(
            select(Journey).where(Journey.train_id == train.id)
        ).scalars().all()
        self.assertEqual(len(journeys), 1)
        self.assertEqual(journeys[0].journey_date.isoformat(), "2026-12-20")

    def test_dry_run_mode_skips_scraper_and_database(self):
        called = False

        def _never_called(tn, jd):
            nonlocal called
            called = True
            return {}

        summary = collect_historical_date_range(
            self.db,
            "99308",
            "2026-12-20",
            "2026-12-21",
            dry_run=True,
            scraper_fn=_never_called,
        )
        self.assertFalse(called)
        self.assertEqual(summary["counts"]["dry_run_pending"], 2)
        self.assertEqual(summary["results"][0]["status"], DRY_RUN_PENDING)

        train = self.db.execute(
            select(Train).where(Train.train_number == "99308")
        ).scalar_one_or_none()
        self.assertIsNone(train)


if __name__ == "__main__":
    unittest.main()
