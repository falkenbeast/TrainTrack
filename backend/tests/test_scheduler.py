from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session


BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import settings  # noqa: E402
from app.core.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Journey, Train, TrainPosition  # noqa: E402
from app.utils.date_utils import IST_TIMEZONE  # noqa: E402
from app.workers.scheduler import NTESScheduler, ntes_scheduler  # noqa: E402
from app.workers.train_updater import run_refresh_cycle, select_eligible_journeys  # noqa: E402


def _mock_ntes_payload(
    *,
    train_number: str,
    journey_date: str,
    updated_at: str | None = None,
    departure_time: str = "19:40",
) -> dict:
    if updated_at is None:
        fresh_ist = datetime.now(IST_TIMEZONE) - timedelta(minutes=2)
        updated_at = fresh_ist.strftime("%d-%b-%Y %H:%M")
    return {
        "train_number": train_number,
        "train_name": f"TRAIN {train_number}",
        "journey_date": journey_date,
        "journey_date_found": True,
        "journey_status": "RUNNING",
        "route": "HWH_S - NDLS_S",
        "progress_percentage": 40,
        "current_position": {
            "station_name": "HOWRAH JN",
            "station_code": "HWH_S",
            "departure_time": departure_time,
            "departure_date": "23-Dec-2026",
            "updated_at": updated_at,
        },
        "current_distance_km": 400,
        "upcoming_station": {
            "station_name": "NEW DELHI",
            "station_code": "NDLS_S",
            "status": "UPCOMING",
            "distance_km": 1447,
        },
        "total_distance_km": 1447,
        "station_count": 2,
        "stations": [
            {
                "station_name": "HOWRAH JN",
                "station_code": "HWH_S",
                "platform": "9",
                "distance_km": 0,
                "is_stopping": True,
                "is_non_stopping": False,
                "arrival": None,
                "departure": {
                    "scheduled": {"time": "16:50", "date": "23-Dec", "is_dynamic": False},
                    "actual": {"time": "16:50", "date": "23-Dec", "is_dynamic": False},
                    "delay": "On Time",
                    "delay_minutes": 0,
                },
            },
            {
                "station_name": "NEW DELHI",
                "station_code": "NDLS_S",
                "platform": "16",
                "distance_km": 1447,
                "is_stopping": True,
                "is_non_stopping": False,
                "arrival": {
                    "scheduled": {"time": "10:05", "date": "24-Dec", "is_dynamic": False},
                    "actual": {"time": "10:20", "date": "24-Dec", "is_dynamic": True},
                    "delay": "15 Min",
                    "delay_minutes": 15,
                },
                "departure": None,
            },
        ],
        "raw_text": f"{train_number} TRAIN",
        "source_website": "https://enquiry.indianrail.gov.in/mntes/",
        "retrieved_at": "2026-12-23T19:45:00+05:30",
    }


class TestSchedulerLifecycle(unittest.IsolatedAsyncioTestCase):
    """Tests for NTESScheduler async lifecycle and configuration."""

    def test_default_eight_minute_interval(self):
        self.assertEqual(settings.NTES_REFRESH_INTERVAL_SECONDS, 480)
        scheduler = NTESScheduler()
        self.assertEqual(scheduler.interval_seconds, 480)

    async def test_startup_shutdown_and_no_duplicate_startup(self):
        scheduler = NTESScheduler(interval_seconds=480)
        started_first = await scheduler.start()
        started_second = await scheduler.start()
        self.assertTrue(started_first)
        self.assertFalse(started_second)
        self.assertTrue(scheduler.get_status()["running"])

        await scheduler.stop()
        self.assertFalse(scheduler.get_status()["running"])

    def test_fastapi_lifespan_starts_and_stops_scheduler(self):
        with TestClient(app) as client:
            resp = client.get("/api/v1/system/scheduler")
            self.assertEqual(resp.status_code, 200)
            sched = resp.json()["scheduler"]
            self.assertTrue(sched["running"])
            self.assertEqual(sched["interval_seconds"], 480)
        self.assertFalse(ntes_scheduler.get_status()["running"])


class TestSchedulerSelectionAndRefresh(unittest.TestCase):
    """Transaction-isolated PostgreSQL tests for journey selection & refresh."""

    def setUp(self):
        self.connection = engine.connect()
        self.outer_tx = self.connection.begin()
        self.created_sessions: list[Session] = []
        self.closed_count = 0

    def _session_factory(self) -> Session:
        session = Session(
            bind=self.connection,
            join_transaction_mode="create_savepoint",
        )
        orig_close = session.close

        def _tracked_close():
            self.closed_count += 1
            orig_close()

        session.close = _tracked_close  # type: ignore[method-assign]
        self.created_sessions.append(session)
        return session

    def tearDown(self):
        for s in self.created_sessions:
            try:
                Session.close(s)
            except Exception:
                pass
        self.outer_tx.rollback()
        self.connection.close()

    def test_active_journey_selection_excludes_completed_and_cancelled(self):
        db = self._session_factory()
        now_utc = datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc)
        today = datetime(2026, 12, 23, tzinfo=IST_TIMEZONE).date()

        t_run = Train(train_number="99401", train_name="RUNNING EXP")
        t_soon = Train(train_number="99402", train_name="SOON EXP")
        t_comp = Train(train_number="99403", train_name="DONE EXP")
        t_canc = Train(train_number="99404", train_name="CANCELLED EXP")
        t_old = Train(train_number="99405", train_name="OLD EXP")
        db.add_all([t_run, t_soon, t_comp, t_canc, t_old])
        db.flush()

        db.add_all([
            Journey(train_id=t_run.id, journey_date=today, journey_status="RUNNING"),
            Journey(
                train_id=t_soon.id,
                journey_date=today,
                journey_status="YET_TO_START",
                scheduled_first_departure_at=now_utc + timedelta(minutes=30),
            ),
            Journey(train_id=t_comp.id, journey_date=today, journey_status="COMPLETED"),
            Journey(train_id=t_canc.id, journey_date=today, journey_status="CANCELLED"),
            Journey(
                train_id=t_old.id,
                journey_date=today - timedelta(days=10),
                journey_status="DATA_AVAILABLE",
            ),
        ])
        db.commit()

        eligible = select_eligible_journeys(db, max_journeys=10, now_utc=now_utc)
        eligible_nums = [tn for tn, _ in eligible]
        self.assertIn("99401", eligible_nums)
        self.assertIn("99402", eligible_nums)
        self.assertNotIn("99403", eligible_nums)
        self.assertNotIn("99404", eligible_nums)
        self.assertNotIn("99405", eligible_nums)
        self.assertLess(eligible_nums.index("99401"), eligible_nums.index("99402"))
        db.close()

    def test_refresh_cycle_isolation_dedup_snapshots_and_session_cleanup(self):
        db = self._session_factory()
        today = datetime.now(IST_TIMEZONE).date()
        t_ok = Train(train_number="99410", train_name="OK EXP")
        t_fail = Train(train_number="99411", train_name="FAIL EXP")
        db.add_all([t_ok, t_fail])
        db.flush()

        j_ok = Journey(train_id=t_ok.id, journey_date=today, journey_status="RUNNING")
        j_fail = Journey(train_id=t_fail.id, journey_date=today, journey_status="RUNNING")
        db.add_all([j_ok, j_fail])
        db.commit()
        j_ok_id = j_ok.id
        db.close()

        def _scraper(tn: str, jd: str) -> dict:
            if tn == "99411":
                raise RuntimeError("NTES page, jQuery, or train search did not finish loading within the expected time.")
            return _mock_ntes_payload(train_number=tn, journey_date=jd)

        # First cycle: 99411 fails (unavailable), 99410 succeeds and writes 1 snapshot
        summary1 = run_refresh_cycle(
            max_journeys=50,
            request_delay_seconds=0,
            session_factory=self._session_factory,
            scraper_fn=_scraper,
        )
        self.assertGreaterEqual(summary1["successful_refreshes"], 1)
        self.assertGreaterEqual(summary1["unavailable_responses"], 1)

        # Second cycle with identical source data: must NOT create duplicate TrainPosition
        summary2 = run_refresh_cycle(
            max_journeys=50,
            request_delay_seconds=0,
            session_factory=self._session_factory,
            scraper_fn=_scraper,
        )
        self.assertGreaterEqual(summary2["successful_refreshes"], 1)

        check_db = self._session_factory()
        positions = check_db.execute(
            select(TrainPosition).where(TrainPosition.journey_id == j_ok_id)
        ).scalars().all()
        self.assertEqual(len(positions), 1)
        self.assertTrue(positions[0].is_current)
        self.assertIsNone(positions[0].estimated_latitude)
        self.assertIsNone(positions[0].estimated_longitude)
        self.assertIsNone(positions[0].location)
        check_db.close()

        # Every opened session was closed
        self.assertEqual(self.closed_count, len(self.created_sessions))


if __name__ == "__main__":
    unittest.main()
