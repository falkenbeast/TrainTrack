from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.scrapers.ntes_scraper import parse_train_html, parse_time_value  # noqa: E402


def _build_ntes_html(
    *,
    train_number: str = "13066",
    train_name: str = "ANVT HWH EXP",
    panel_id: str = "train25-dec-2026",
) -> str:
    """Build realistic NTES HTML covering overnight journey, dynamic vs recorded actuals, and repeated stations."""
    return f"""
    <html>
      <body>
        <h3>{train_number} - {train_name}</h3>
        <div id="{panel_id}">
          <div class="stopRow">
            <div>
              <span></span>
            </div>
            <div></div>
            <div>
              <div>
                <b>ANAND VIHAR TRM</b>
                <b>ANVT PF 4</b>
                <span>0 KMs</span>
              </div>
              <div>
                <span>23:10 25-Dec</span>
                <span>23:25 25-Dec</span>
                <span>15 Min</span>
              </div>
            </div>
          </div>

          <div class="stopRow">
            <div>
              <span>01:20 26-Dec</span>
              <span>01:38 26-Dec</span>
              <span>18 Min</span>
            </div>
            <div></div>
            <div>
              <div>
                <b>MORADABAD</b>
                <b>MB PF 1</b>
                <span>161 KMs</span>
              </div>
              <div>
                <span>01:28 26-Dec</span>
                <span>01:46 26-Dec</span>
                <span>18 Min</span>
              </div>
            </div>
          </div>

          <div class="stopRow">
            <div>
              <span>04:50 26-Dec</span>
              <span>05:10 26-Dec*</span>
              <span>20 Min</span>
            </div>
            <div></div>
            <div>
              <div>
                <b>LUCKNOW NR</b>
                <b>LKO PF 2</b>
                <span>486 KMs</span>
              </div>
              <div>
                <span>05:00 26-Dec</span>
                <span>05:20 26-Dec*</span>
                <span>20 Min</span>
              </div>
            </div>
          </div>

          <div class="stopRow">
            <div>
              <span>07:10 26-Dec</span>
            </div>
            <div></div>
            <div>
              <div>
                <b>MORADABAD</b>
                <b>MB PF 3</b>
                <span>610 KMs</span>
              </div>
              <div>
                <span>07:15 26-Dec</span>
              </div>
            </div>
          </div>
        </div>
      </body>
    </html>
    """


class NtesIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.mock_db = MagicMock()
        app.dependency_overrides[get_db] = lambda: self.mock_db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_parse_time_value_recorded_vs_dynamic(self):
        recorded = parse_time_value("01:38 26-Dec")
        self.assertEqual(recorded, {"time": "01:38", "date": "26-Dec", "is_dynamic": False})

        dynamic = parse_time_value("05:10 26-Dec*")
        self.assertEqual(dynamic, {"time": "05:10", "date": "26-Dec", "is_dynamic": True})

    def test_parse_train_html_overnight_actuals_and_repeated_station(self):
        html = _build_ntes_html(
            train_number="13066",
            train_name="ANVT HWH EXP",
            panel_id="train25-dec-2026",
        )
        parsed = parse_train_html(html, "13066", "2026-12-25")

        self.assertEqual(parsed["train_number"], "13066")
        self.assertEqual(parsed["journey_date"], "2026-12-25")
        self.assertEqual(parsed["station_count"], 4)

        anvt = parsed["stations"][0]
        self.assertEqual(anvt["station_code"], "ANVT")
        self.assertEqual(anvt["departure"]["scheduled"]["time"], "23:10")
        self.assertEqual(anvt["departure"]["actual"]["time"], "23:25")
        self.assertFalse(anvt["departure"]["actual"]["is_dynamic"])
        self.assertEqual(anvt["departure"]["delay_minutes"], 15)

        mb_first = parsed["stations"][1]
        self.assertEqual(mb_first["station_code"], "MB")
        self.assertEqual(mb_first["arrival"]["actual"]["date"], "26-Dec")
        self.assertEqual(mb_first["arrival"]["actual"]["time"], "01:38")
        self.assertEqual(mb_first["departure"]["actual"]["time"], "01:46")

        lko = parsed["stations"][2]
        self.assertEqual(lko["station_code"], "LKO")
        self.assertTrue(lko["arrival"]["actual"]["is_dynamic"])
        self.assertTrue(lko["departure"]["actual"]["is_dynamic"])

        mb_repeat = parsed["stations"][3]
        self.assertEqual(mb_repeat["station_code"], "MB")
        self.assertEqual(mb_repeat["distance_km"], 610)
        self.assertIsNone(mb_repeat["arrival"]["actual"])

    def test_parse_train_html_missing_panel_raises(self):
        with self.assertRaises(RuntimeError) as ctx:
            parse_train_html("<html><body><div>empty</div></body></html>", "13066", "2026-12-25")
        self.assertIn("2026-12-25", str(ctx.exception))

    def test_parse_train_html_empty_stations_raises(self):
        html = '<html><body><div id="train25-dec-2026"><p>No stops</p></div></body></html>'
        with self.assertRaises(RuntimeError) as ctx:
            parse_train_html(html, "13066", "2026-12-25")
        self.assertIn("no station records", str(ctx.exception).lower())

    @patch("app.api.routes.trains.ingest_ntes_payload")
    @patch("app.api.routes.trains.scrape_train")
    def test_search_endpoint_returns_ntes_actuals(self, mock_scrape, mock_ingest):
        html = _build_ntes_html()
        mock_scrape.return_value = parse_train_html(html, "13066", "2026-12-25")

        response = self.client.post(
            "/api/v1/trains/search",
            json={"train_number": "13066", "journey_date": "2026-12-25"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["success"])
        self.assertEqual(body["data"]["train_number"], "13066")
        self.assertEqual(body["data"]["journey_date"], "2026-12-25")
        self.assertEqual(len(body["data"]["stations"]), 4)
        mock_scrape.assert_called_once_with("13066", "2026-12-25")
        mock_ingest.assert_called_once()

    @patch("app.api.routes.trains.scrape_train")
    def test_search_endpoint_empty_payload_returns_502(self, mock_scrape):
        mock_scrape.return_value = {}

        response = self.client.post(
            "/api/v1/trains/search",
            json={"train_number": "13066", "journey_date": "2026-12-25"},
        )
        self.assertEqual(response.status_code, 502)
        self.assertIn("empty", response.json()["detail"].lower())

    @patch("app.api.routes.trains.scrape_train")
    def test_search_endpoint_timeout_returns_502(self, mock_scrape):
        mock_scrape.side_effect = RuntimeError(
            "NTES page, jQuery, or train search did not finish loading within the expected time."
        )

        response = self.client.post(
            "/api/v1/trains/search",
            json={"train_number": "13066", "journey_date": "2026-12-25"},
        )
        self.assertEqual(response.status_code, 502)
        self.assertIn("expected time", response.json()["detail"].lower())

    @patch("app.api.routes.trains.scrape_train")
    def test_search_endpoint_http_or_waf_failure_returns_502(self, mock_scrape):
        mock_scrape.side_effect = RuntimeError("Train information was not returned by NTES.")

        response = self.client.post(
            "/api/v1/trains/search",
            json={"train_number": "13066", "journey_date": "2026-12-25"},
        )
        self.assertEqual(response.status_code, 502)
        self.assertIn("not returned by ntes", response.json()["detail"].lower())


if __name__ == "__main__":
    unittest.main()
