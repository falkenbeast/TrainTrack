import unittest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.services.geospatial_service import match_located_stops_to_railway_tracks
from app.services.route_intelligence_service import (
    _compute_duration_minutes,
    _parse_halt_minutes,
)


class TestRouteIntelligence(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_route_intelligence_lookup_and_ordering(self) -> None:
        resp = self.client.get("/api/v1/routes/train/12301/intelligence")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["success"])
        data = body["data"]

        basic = data["basic"]
        self.assertEqual(basic["train_number"], "12301")
        self.assertGreaterEqual(basic["total_stops"], 2)
        self.assertIsNotNone(basic["origin"])
        self.assertIsNotNone(basic["destination"])

        stops = data["stops"]
        self.assertEqual(len(stops), basic["total_stops"])
        seqs = [s["sequence"] for s in stops]
        self.assertEqual(seqs, sorted(seqs))
        self.assertTrue(stops[0]["is_origin"])
        self.assertTrue(stops[-1]["is_destination"])

        comp = data["completeness"]
        self.assertFalse(comp["is_officially_verified"])
        self.assertIn(
            comp["status"],
            {"COMPLETE_CATALOGUE", "PARTIAL_CATALOGUE", "MISSING_CRITICAL_DATA", "UNAVAILABLE"},
        )

        net = data["network"]
        self.assertIn("limitations", net)
        self.assertGreaterEqual(len(net["limitations"]), 1)
        if net["hop_coverage_pct"] is not None:
            self.assertGreaterEqual(net["hop_coverage_pct"], 0.0)
            self.assertLessEqual(net["hop_coverage_pct"], 100.0)
        if net["station_network_coverage_pct"] is not None:
            self.assertGreaterEqual(net["station_network_coverage_pct"], 0.0)
            self.assertLessEqual(net["station_network_coverage_pct"], 100.0)

        geom = data["geometry"]
        self.assertIn("geometry_available", geom)
        self.assertIn(geom["geometry_source"], {"OSM_CONNECTED_TRACK_GRAPH", "UNAVAILABLE"})

    def test_route_intelligence_second_train_13009(self) -> None:
        resp = self.client.get("/api/v1/routes/train/13009/intelligence")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["data"]
        self.assertEqual(data["basic"]["train_number"], "13009")
        self.assertGreaterEqual(len(data["stops"]), 2)

    def test_route_intelligence_not_found_and_invalid(self) -> None:
        resp_404 = self.client.get("/api/v1/routes/train/999999/intelligence")
        self.assertEqual(resp_404.status_code, 404)

        resp_422 = self.client.get("/api/v1/routes/train/ABC12/intelligence")
        self.assertEqual(resp_422.status_code, 422)

        # Also verify /api/v1/trains/catalogue/{train_number}/route endpoint
        cat_ok = self.client.get("/api/v1/trains/catalogue/12301/route")
        self.assertEqual(cat_ok.status_code, 200)
        self.assertEqual(cat_ok.json()["data"]["basic"]["train_number"], "12301")
        self.assertEqual(
            self.client.get("/api/v1/trains/catalogue/999999/route").status_code, 404
        )
        self.assertEqual(
            self.client.get("/api/v1/trains/catalogue/ABC12/route").status_code, 422
        )

    def test_missing_times_and_insufficient_stops_helpers(self) -> None:
        self.assertEqual(_compute_duration_minutes([]), (None, None))
        self.assertEqual(
            _compute_duration_minutes(
                [{"scheduled_departure": None}, {"scheduled_arrival": "10:00"}]
            ),
            (None, None),
        )
        self.assertEqual(
            _compute_duration_minutes(
                [
                    {"scheduled_departure": "16:55", "journey_day": 1},
                    {"scheduled_arrival": "09:55", "journey_day": 2},
                ]
            ),
            (1020, "17h 00m"),
        )
        self.assertIsNone(_parse_halt_minutes(None, None, "10:00"))
        self.assertEqual(_parse_halt_minutes(None, "10:00", "10:00"), 0)
        self.assertEqual(_parse_halt_minutes("5 min", None, None), 5)

    def test_match_located_stops_insufficient_coords(self) -> None:
        with SessionLocal() as db:
            res = match_located_stops_to_railway_tracks(db, [(1, 77.22, 28.64)])
        self.assertFalse(res["geometry_available"])
        self.assertEqual(res["geometry_source"], "UNAVAILABLE")
        self.assertEqual(res["total_hops"], 0)


if __name__ == "__main__":
    unittest.main()
