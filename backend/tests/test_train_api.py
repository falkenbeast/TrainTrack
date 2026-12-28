from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session


BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import engine, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Journey, JourneyStop, Train  # noqa: E402


def _mock_scraper_payload(
    *,
    train_number: str = "12301",
    journey_date: str = "2026-12-23",
    incomplete: bool = False,
) -> dict:
    stations = [
        {
            "station_name": "HOWRAH JN",
            "station_code": "HWH" if not incomplete else None,
            "platform": "9" if not incomplete else None,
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
            "station_code": "NDLS",
            "platform": "16",
            "distance_km": 1447,
            "is_stopping": True,
            "is_non_stopping": False,
            "arrival": {
                "scheduled": {"time": "10:05", "date": "24-Dec", "is_dynamic": False},
                "actual": None if incomplete else {"time": "10:20", "date": "24-Dec", "is_dynamic": True},
                "delay": None if incomplete else "15 Min",
                "delay_minutes": None if incomplete else 15,
            },
            "departure": None,
        },
    ]
    return {
        "train_number": train_number,
        "train_name": "HOWRAH RAJDHANI",
        "journey_date": journey_date,
        "journey_date_found": True,
        "journey_status": "DATA_AVAILABLE" if incomplete else "RUNNING",
        "route": "HWH - NDLS",
        "progress_percentage": None if incomplete else 35,
        "current_position": None if incomplete else {
            "station_name": "HOWRAH JN",
            "station_code": "HWH",
            "departure_time": "16:50",
            "departure_date": "23-Dec-2026",
            "updated_at": "23-Dec-2026 17:00",
        },
        "current_distance_km": None if incomplete else 500,
        "upcoming_station": None if incomplete else {
            "station_name": "NEW DELHI",
            "station_code": "NDLS",
            "status": "UPCOMING",
            "distance_km": 1447,
        },
        "total_distance_km": 1447,
        "station_count": 2,
        "stations": stations,
        "raw_text": "12301 HOWRAH RAJDHANI",
        "source_website": "https://enquiry.indianrail.gov.in/mntes/",
        "retrieved_at": "2026-12-23T17:05:00+05:30",
    }


class TestTrainSearchAPI(unittest.TestCase):
    """Integration and error-handling tests for POST /api/v1/trains/search."""

    def setUp(self):
        self.connection = engine.connect()
        self.outer_tx = self.connection.begin()
        self.db = Session(
            bind=self.connection,
            join_transaction_mode="create_savepoint",
        )
        self.closed_sessions = 0

        def _override_get_db():
            try:
                yield self.db
            finally:
                self.closed_sessions += 1

        app.dependency_overrides[get_db] = _override_get_db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.db.close()
        self.outer_tx.rollback()
        self.connection.close()

    def test_successful_search_persistence_and_contract(self):
        payload = _mock_scraper_payload(train_number="99201", journey_date="2026-12-23")
        with patch("app.api.routes.trains.scrape_train", return_value=payload) as mock_scrape:
            resp = self.client.post(
                "/api/v1/trains/search",
                json={"train_number": "99201", "journey_date": "2026-12-23"},
            )

        mock_scrape.assert_called_once_with("99201", "2026-12-23")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["success"], True)
        self.assertEqual(body["message"], "Train information retrieved.")
        self.assertEqual(body["data"]["train_number"], "99201")
        self.assertEqual(body["data"]["raw_text"], "12301 HOWRAH RAJDHANI")
        self.assertNotIn("train_id", body["data"])
        self.assertEqual(self.closed_sessions, 1)

        train = self.db.execute(
            select(Train).where(Train.train_number == "99201")
        ).scalar_one_or_none()
        self.assertIsNotNone(train)

        journeys = self.db.execute(
            select(Journey).where(Journey.train_id == train.id)
        ).scalars().all()
        self.assertEqual(len(journeys), 1)

        stops = self.db.execute(
            select(JourneyStop).where(JourneyStop.journey_id == journeys[0].id)
        ).scalars().all()
        self.assertEqual(len(stops), 2)

    def test_repeated_searches_do_not_create_duplicate_journeys(self):
        payload = _mock_scraper_payload(train_number="99202", journey_date="2026-12-23")
        with patch("app.api.routes.trains.scrape_train", return_value=payload):
            r1 = self.client.post(
                "/api/v1/trains/search",
                json={"train_number": "99202", "journey_date": "2026-12-23"},
            )
            r2 = self.client.post(
                "/api/v1/trains/search",
                json={"train_number": "99202", "journey_date": "2026-12-23"},
            )

        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(self.closed_sessions, 2)

        train = self.db.execute(
            select(Train).where(Train.train_number == "99202")
        ).scalar_one()
        journey_count = self.db.execute(
            select(func.count(Journey.id)).where(Journey.train_id == train.id)
        ).scalar_one()
        self.assertEqual(journey_count, 1)

    def test_incomplete_ntes_payload_persists_safely(self):
        payload = _mock_scraper_payload(
            train_number="99203",
            journey_date="2026-12-23",
            incomplete=True,
        )
        with patch("app.api.routes.trains.scrape_train", return_value=payload):
            resp = self.client.post(
                "/api/v1/trains/search",
                json={"train_number": "99203", "journey_date": "2026-12-23"},
            )

        self.assertEqual(resp.status_code, 200)
        train = self.db.execute(
            select(Train).where(Train.train_number == "99203")
        ).scalar_one()
        journey = self.db.execute(
            select(Journey).where(Journey.train_id == train.id)
        ).scalar_one()
        stops = self.db.execute(
            select(JourneyStop)
            .where(JourneyStop.journey_id == journey.id)
            .order_by(JourneyStop.stop_sequence)
        ).scalars().all()
        self.assertEqual(len(stops), 2)
        self.assertIsNone(stops[0].station_id)
        self.assertEqual(stops[0].raw_station_name, "HOWRAH JN")

    def test_invalid_train_number_returns_422(self):
        with patch("app.api.routes.trains.scrape_train") as mock_scrape:
            resp = self.client.post(
                "/api/v1/trains/search",
                json={"train_number": "12AB", "journey_date": "2026-12-23"},
            )
        self.assertEqual(resp.status_code, 422)
        mock_scrape.assert_not_called()
        self.assertEqual(self.closed_sessions, 1)

    def test_scraper_failure_returns_502_and_closes_session(self):
        with patch(
            "app.api.routes.trains.scrape_train",
            side_effect=RuntimeError("Train information was not returned by NTES."),
        ):
            resp = self.client.post(
                "/api/v1/trains/search",
                json={"train_number": "99204", "journey_date": "2026-12-23"},
            )
        self.assertEqual(resp.status_code, 502)
        self.assertEqual(self.closed_sessions, 1)

    def test_empty_scraper_result_returns_502(self):
        with patch("app.api.routes.trains.scrape_train", return_value={}):
            resp = self.client.post(
                "/api/v1/trains/search",
                json={"train_number": "99205", "journey_date": "2026-12-23"},
            )
        self.assertEqual(resp.status_code, 502)
        self.assertEqual(self.closed_sessions, 1)

    def test_database_persistence_failure_returns_503_without_leaking_secrets(self):
        payload = _mock_scraper_payload(train_number="99206", journey_date="2026-12-23")
        with (
            patch("app.api.routes.trains.scrape_train", return_value=payload),
            patch(
                "app.api.routes.trains.ingest_ntes_payload",
                side_effect=OperationalError(
                    "INSERT INTO trains",
                    {},
                    Exception("password authentication failed for postgres:secret"),
                ),
            ),
        ):
            resp = self.client.post(
                "/api/v1/trains/search",
                json={"train_number": "99206", "journey_date": "2026-12-23"},
            )

        self.assertEqual(resp.status_code, 503)
        detail = resp.json()["detail"]
        self.assertNotIn("secret", detail)
        self.assertNotIn("INSERT INTO", detail)
        self.assertEqual(self.closed_sessions, 1)

    def test_autocomplete_partial_number_name_and_no_ntes(self):
        with patch("app.api.routes.trains.scrape_train") as mock_scrape:
            r_num = self.client.get("/api/v1/trains/autocomplete?q=130")
            r_name = self.client.get("/api/v1/trains/autocomplete?q=rajdhani")
            r_tejas = self.client.get("/api/v1/trains/autocomplete?q=Tejas")
            r_empty = self.client.get("/api/v1/trains/autocomplete?q=zzzznotrain")

        mock_scrape.assert_not_called()
        self.assertEqual(r_num.status_code, 200)
        self.assertTrue(any(x["train_number"] == "13009" for x in r_num.json()["data"]))

        self.assertEqual(r_name.status_code, 200)
        self.assertTrue(any(x["train_number"] == "12301" for x in r_name.json()["data"]))

        self.assertEqual(r_tejas.status_code, 200)
        self.assertTrue(any(x["train_number"] == "82501" for x in r_tejas.json()["data"]))

        self.assertEqual(r_empty.status_code, 200)
        self.assertEqual(r_empty.json()["data"], [])


    def test_active_journey_date_returns_recent_running_operation(self):
        train_number = "99871"
        train = Train(train_number=train_number, train_name="Date Resolution Test")
        self.db.add(train)
        self.db.flush()
        now = datetime.now(timezone.utc)
        journey = Journey(
            train_id=train.id,
            journey_date=date(2026, 12, 24),
            journey_status="RUNNING",
            last_scraped_at=now,
            source_website="test fixture",
        )
        self.db.add(journey)
        self.db.flush()

        response = self.client.get(
            f"/api/v1/trains/{train_number}/active-journey-date"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["journey_date"], "2026-12-24")
        self.assertEqual(response.json()["data"]["journey_status"], "RUNNING")

    def test_active_journey_date_ignores_stale_running_operation(self):
        train_number = "99872"
        train = Train(train_number=train_number, train_name="Stale Date Test")
        self.db.add(train)
        self.db.flush()
        journey = Journey(
            train_id=train.id,
            journey_date=date(2026, 12, 24),
            journey_status="RUNNING",
            last_scraped_at=datetime.now(timezone.utc) - timedelta(minutes=20),
            source_website="test fixture",
        )
        self.db.add(journey)
        self.db.flush()

        response = self.client.get(
            f"/api/v1/trains/{train_number}/active-journey-date"
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["data"])

    def test_catalogue_search_queries_and_ranking(self):
        with patch("app.api.routes.trains.scrape_train") as mock_scrape:
            for q in ("15005", "150", "Rajdhani", "Tejas", "Rapti", "Delhi"):
                resp = self.client.get(f"/api/v1/trains/catalogue/search?q={q}&limit=10")
                self.assertEqual(resp.status_code, 200, msg=f"Failed for q={q}")
                payload = resp.json()
                self.assertTrue(payload["success"])
                self.assertGreater(len(payload["data"]), 0, msg=f"No results for q={q}")

            # Verify exact match ranks first for 15005 (untracked catalogue train)
            r_15005 = self.client.get("/api/v1/trains/catalogue/search?q=15005").json()["data"]
            self.assertEqual(r_15005[0]["train_number"], "15005")
        mock_scrape.assert_not_called()


if __name__ == "__main__":
    unittest.main()
