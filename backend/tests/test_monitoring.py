from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import engine, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Journey, JourneyStop, ScrapeExecutionLog, Station, Train, TrainPosition  # noqa: E402


class TestMonitoringDashboardAPI(unittest.TestCase):
    """Transaction-isolated tests for Stage 20.9 monitoring endpoints."""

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

    def test_monitoring_endpoints_are_read_only_and_never_scrape(self):
        with patch("app.scrapers.ntes_scraper.scrape_train") as mock_scrape:
            for path in (
                "/api/v1/monitoring/overview",
                "/api/v1/monitoring/positions?status=ALL",
                "/api/v1/monitoring/scraper",
                "/api/v1/monitoring/scheduler",
                "/api/v1/monitoring/stations",
                "/api/v1/monitoring/journeys",
                "/api/v1/monitoring/position-errors",
            ):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 200, path)
                self.assertTrue(resp.json()["success"], path)
            mock_scrape.assert_not_called()

    def test_overview_positions_and_error_aggregates_no_duplicates(self):
        ov = self.client.get("/api/v1/monitoring/overview").json()["data"]
        self.assertEqual(
            ov["fresh_positions"] + ov["stale_positions"] + ov["unavailable_positions"],
            ov["total_active_journeys"],
        )

        pos_all = self.client.get("/api/v1/monitoring/positions?status=ALL&page_size=100").json()["data"]
        self.assertEqual(pos_all["total"], ov["total_active_journeys"])
        journey_ids = [item["journey_id"] for item in pos_all["items"]]
        self.assertEqual(len(journey_ids), len(set(journey_ids)))

        pos_fresh = self.client.get("/api/v1/monitoring/positions?status=FRESH&page_size=100").json()["data"]
        self.assertEqual(pos_fresh["total"], ov["fresh_positions"])

        pos_stale = self.client.get("/api/v1/monitoring/positions?status=STALE&page_size=100").json()["data"]
        self.assertEqual(pos_stale["total"], ov["stale_positions"])

        pos_unavail = self.client.get("/api/v1/monitoring/positions?status=UNAVAILABLE&page_size=100").json()["data"]
        self.assertEqual(pos_unavail["total"], ov["unavailable_positions"])

    def test_scraper_logs_and_station_and_journey_audit_parity(self):
        now = datetime.now(timezone.utc)
        self.db.add_all(
            [
                ScrapeExecutionLog(
                    train_number="99801",
                    journey_date=date(2026, 12, 24),
                    trigger_source="SCHEDULER",
                    status="SUCCESS",
                    source_complete=True,
                    duration_ms=1200,
                    executed_at=now,
                ),
                ScrapeExecutionLog(
                    train_number="99802",
                    journey_date=date(2026, 12, 24),
                    trigger_source="SCHEDULER",
                    status="FAILED",
                    source_complete=False,
                    error_category="TIMEOUT",
                    duration_ms=5000,
                    executed_at=now - timedelta(minutes=1),
                ),
            ]
        )
        self.db.flush()

        scr = self.client.get("/api/v1/monitoring/scraper").json()["data"]
        self.assertTrue(scr["has_logs"])
        self.assertGreaterEqual(scr["total_attempts"], 2)
        self.assertGreaterEqual(scr["successful_scrapes"], 1)
        self.assertGreaterEqual(scr["failed_scrapes"], 1)
        self.assertGreaterEqual(scr["incomplete_responses"], 1)

        st_q = self.client.get("/api/v1/monitoring/stations").json()["data"]
        self.assertEqual(
            st_q["valid_coordinates_count"] + st_q["missing_coordinates_count"] + st_q["invalid_coordinates_count"],
            st_q["total_stations"],
        )

        jr_int = self.client.get("/api/v1/monitoring/journeys").json()["data"]
        self.assertIn("active_journeys_checked", jr_int)
        self.assertIn("incomplete_observations_count", jr_int)

        errs = self.client.get("/api/v1/monitoring/position-errors").json()["data"]
        cats = {row["category"] for row in errs["breakdown"]}
        self.assertIn("NO_POSITION_EVIDENCE", cats)
        self.assertIn("SOURCE_DATA_INCOMPLETE", cats)
        self.assertIn("SCRAPE_FAILED", cats)
        self.assertIn("POSITION_STALE", cats)


if __name__ == "__main__":
    unittest.main()
