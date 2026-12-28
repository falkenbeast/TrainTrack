import unittest

from fastapi.testclient import TestClient

from app.main import app


class TestStationConnectivity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_nearby_connectivity_lko_and_radius(self) -> None:
        resp = self.client.get(
            "/api/v1/stations/LKO/nearby-connectivity",
            params={"radius_km": 50, "limit": 15},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["data"]
        self.assertEqual(data["station_code"], "LKO")
        self.assertEqual(data["radius_km"], 50.0)
        self.assertTrue(data["has_coordinates"])
        self.assertGreater(len(data["items"]), 0)
        codes = [x["station_code"] for x in data["items"]]
        # Selected station excluded & no duplicates
        self.assertNotIn("LKO", codes)
        self.assertEqual(len(codes), len(set(codes)))
        # Sorted by distance ascending
        dists = [x["distance_km"] for x in data["items"]]
        self.assertEqual(dists, sorted(dists))
        self.assertTrue(all(d <= 50.0 for d in dists))
        self.assertGreater(data["summary"]["distinct_reachable_destinations"], 0)
        self.assertIn("NR", data["summary"]["zones_represented"])

    def test_pair_connections_ndls_to_cnb(self) -> None:
        resp = self.client.get("/api/v1/stations/NDLS/connections/CNB")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["data"]
        self.assertEqual(data["from_station_code"], "NDLS")
        self.assertEqual(data["to_station_code"], "CNB")
        self.assertGreater(data["direct_service_count"], 0)
        self.assertGreater(len(data["items"]), 0)

    def test_invalid_inputs(self) -> None:
        self.assertEqual(
            self.client.get("/api/v1/stations/LKO/nearby-connectivity", params={"radius_km": 150}).status_code,
            422,
        )
        self.assertEqual(
            self.client.get("/api/v1/stations/LKO/nearby-connectivity", params={"radius_km": 0}).status_code,
            422,
        )
        self.assertEqual(
            self.client.get("/api/v1/stations/ZZZZZ/nearby-connectivity").status_code,
            404,
        )
        self.assertEqual(
            self.client.get("/api/v1/stations/LKO/connections/LKO").status_code,
            422,
        )


if __name__ == "__main__":
    unittest.main()
