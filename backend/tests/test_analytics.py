from datetime import date, datetime, timezone
from pathlib import Path
import sys
import unittest

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session


BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import engine, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Journey, JourneyStop, Route, Station, Train  # noqa: E402


class TestHistoricalAnalytics(unittest.TestCase):
    """16-case PostgreSQL integration test suite for analytics endpoints."""

    def setUp(self):
        self.connection = engine.connect()
        self.outer_tx = self.connection.begin()
        self.db = Session(
            bind=self.connection,
            join_transaction_mode="create_savepoint",
        )

        def _override_get_db():
            yield self.db

        app.dependency_overrides[get_db] = _override_get_db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.db.close()
        self.outer_tx.rollback()
        self.connection.close()

    def _seed_sample_history(self):
        t1 = Train(train_number="99701", train_name="ALPHA EXP")
        t2 = Train(train_number="99702", train_name="BETA EXP")
        s1 = Station(station_code="ANA1", station_name="STATION ONE")
        s2 = Station(station_code="ANA2", station_name="STATION TWO")
        self.db.add_all([t1, t2, s1, s2])
        self.db.flush()

        r1 = Route(
            train_id=t1.id,
            route_name="ANA1 - ANA2",
            origin_station_id=s1.id,
            destination_station_id=s2.id,
            total_distance_km=500,
        )
        self.db.add(r1)
        self.db.flush()

        # Use isolated future-year range 2035-01-01..2035-01-03 so live records
        # never interfere with exact assertions.
        j1 = Journey(
            train_id=t1.id,
            route_id=r1.id,
            journey_date=date(2035, 1, 1),
            journey_status="COMPLETED",
            total_distance_km=500,
            progress_percentage=100,
            overall_delay_minutes=0,  # Zero delay (on-time)
            completed_at=datetime(2035, 1, 1, 18, 0, tzinfo=timezone.utc),
        )
        j2 = Journey(
            train_id=t1.id,
            route_id=r1.id,
            journey_date=date(2035, 1, 2),
            journey_status="COMPLETED",
            total_distance_km=500,
            progress_percentage=100,
            overall_delay_minutes=30,  # Delayed (>15m)
            completed_at=datetime(2035, 1, 2, 18, 30, tzinfo=timezone.utc),
        )
        j3 = Journey(
            train_id=t2.id,
            route_id=None,  # Incomplete: no route
            journey_date=date(2035, 1, 2),
            journey_status="CANCELLED",
            total_distance_km=None,
            progress_percentage=None,
            overall_delay_minutes=None,  # Missing delay must NOT count as zero
        )
        j4 = Journey(
            train_id=t2.id,
            route_id=None,
            journey_date=date(2035, 1, 3),
            journey_status="RUNNING",
            total_distance_km=300,
            progress_percentage=50,
            overall_delay_minutes=10,  # On-time (<=15m)
        )
        self.db.add_all([j1, j2, j3, j4])
        self.db.flush()

        self.db.add(
            JourneyStop(
                journey_id=j1.id,
                station_id=s1.id,
                raw_station_name="STATION ONE",
                raw_station_code="ANA1",
                stop_sequence=1,
                departure_delay_minutes=0,
            )
        )
        self.db.flush()

    def test_empty_date_range_analytics(self):
        resp = self.client.get(
            "/api/v1/analytics/overview?start_date=2099-01-01&end_date=2099-01-10"
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["data"]
        self.assertEqual(data["total_journeys"], 0)
        self.assertIsNone(data["average_delay_minutes"])
        self.assertIsNone(data["on_time_percentage"])

    def test_overview_status_counts_zero_and_missing_delay(self):
        self._seed_sample_history()
        resp = self.client.get(
            "/api/v1/analytics/overview?start_date=2035-01-01&end_date=2035-01-03"
        )
        self.assertEqual(resp.status_code, 200)
        d = resp.json()["data"]
        self.assertEqual(d["total_journeys"], 4)
        self.assertEqual(d["completed_journeys"], 2)
        self.assertEqual(d["cancelled_journeys"], 1)
        self.assertEqual(d["running_journeys"], 1)
        self.assertEqual(d["distinct_trains"], 2)
        # Only 3 journeys have overall_delay_minutes (0, 30, 10 -> avg 13.3)
        self.assertEqual(d["delay_sample_count"], 3)
        self.assertAlmostEqual(d["average_delay_minutes"], 13.3, places=1)
        # 2 of 3 valid samples (0 and 10) are <= 15m -> 66.7%
        self.assertAlmostEqual(d["on_time_percentage"], 66.7, places=1)

    def test_journey_trends_and_date_filtering(self):
        self._seed_sample_history()
        resp = self.client.get(
            "/api/v1/analytics/journey-trends?start_date=2035-01-01&end_date=2035-01-03"
        )
        self.assertEqual(resp.status_code, 200)
        trends = resp.json()["data"]
        self.assertEqual(len(trends), 3)
        self.assertEqual(trends[1]["date"], "2035-01-02")
        self.assertEqual(trends[1]["completed"], 1)
        self.assertEqual(trends[1]["cancelled"], 1)

    def test_delay_analytics_and_distribution(self):
        self._seed_sample_history()
        resp = self.client.get(
            "/api/v1/analytics/delays?start_date=2035-01-01&end_date=2035-01-03&min_samples=1"
        )
        self.assertEqual(resp.status_code, 200)
        d = resp.json()["data"]
        self.assertEqual(d["sample_count"], 3)
        self.assertEqual(d["max_delay_minutes"], 30)
        self.assertEqual(d["min_delay_minutes"], 0)
        buckets = {b["range"]: b["count"] for b in d["distribution"]}
        self.assertEqual(buckets["On Time (0m)"], 1)
        self.assertEqual(buckets["1-15m"], 1)
        self.assertEqual(buckets["16-30m"], 1)

    def test_train_and_route_performance(self):
        self._seed_sample_history()
        r_trains = self.client.get(
            "/api/v1/analytics/trains?start_date=2035-01-01&end_date=2035-01-03"
        )
        self.assertEqual(r_trains.status_code, 200)
        self.assertEqual(r_trains.json()["data"]["total"], 2)

        r_single = self.client.get(
            "/api/v1/analytics/trains/99701?start_date=2035-01-01&end_date=2035-01-03"
        )
        self.assertEqual(r_single.status_code, 200)
        self.assertEqual(r_single.json()["data"]["completion_percentage"], 100.0)

        r_routes = self.client.get(
            "/api/v1/analytics/routes?start_date=2035-01-01&end_date=2035-01-03"
        )
        self.assertEqual(r_routes.status_code, 200)
        routes = r_routes.json()["data"]
        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]["journey_count"], 2)

    def test_pagination_search_detail_and_csv_export(self):
        self._seed_sample_history()
        r_page = self.client.get(
            "/api/v1/analytics/journeys?start_date=2035-01-01&end_date=2035-01-03&page=1&page_size=2"
        )
        self.assertEqual(r_page.status_code, 200)
        pdata = r_page.json()["data"]
        self.assertEqual(pdata["total"], 4)
        self.assertEqual(len(pdata["items"]), 2)

        r_detail = self.client.get(
            "/api/v1/analytics/trains/99701/journeys/2035-01-01"
        )
        self.assertEqual(r_detail.status_code, 200)
        self.assertEqual(len(r_detail.json()["data"]["stops"]), 1)

        r_csv = self.client.get(
            "/api/v1/analytics/journeys/export?start_date=2035-01-01&end_date=2035-01-03"
        )
        self.assertEqual(r_csv.status_code, 200)
        self.assertIn("text/csv", r_csv.headers["content-type"])
        self.assertIn("99701", r_csv.text)
        self.assertNotIn("train_id", r_csv.text)

    def test_invalid_date_range_and_missing_train(self):
        r_bad = self.client.get(
            "/api/v1/analytics/overview?start_date=2035-01-10&end_date=2035-01-01"
        )
        self.assertEqual(r_bad.status_code, 422)

        r_404 = self.client.get("/api/v1/analytics/trains/99999")
        self.assertEqual(r_404.status_code, 404)


if __name__ == "__main__":
    unittest.main()
