import unittest
from fastapi.testclient import TestClient

from app.main import app
from app.services.network_coverage_service import (
    _pct,
    invalidate_network_coverage_cache,
)


class TestNetworkCoverageIntelligence(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_zero_denominator_safe_percentage(self) -> None:
        self.assertIsNone(_pct(0, 0))
        self.assertIsNone(_pct(10, 0))
        self.assertEqual(_pct(50, 100), 50.0)

    def test_network_coverage_summary_api_and_math(self) -> None:
        invalidate_network_coverage_cache()
        resp = self.client.get("/api/v1/network/coverage/summary")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["success"])
        data = body["data"]

        # Station coverage
        sc = data["station_coverage"]
        self.assertEqual(
            sc["with_coordinates"] + sc["without_coordinates"],
            sc["total_stations"],
        )
        self.assertEqual(
            sc["in_catalogue_count"] + sc["absent_from_catalogue_count"],
            sc["total_stations"],
        )
        self.assertGreaterEqual(sc["coordinate_coverage_pct"], 0.0)
        self.assertLessEqual(sc["coordinate_coverage_pct"], 100.0)

        # Infrastructure separation
        inf = data["infrastructure"]
        self.assertEqual(
            inf["conventional_track_segments"] + inf["non_conventional_track_segments"],
            inf["total_track_segments"],
        )
        self.assertIn("OSM-derived", inf["source_note"])

        # Station connectivity
        conn = data["station_connectivity"]
        self.assertIn("proximity_note", conn)
        self.assertEqual(len(conn["classification_breakdown"]), 5)

        # Network topology
        topo = data["topology"]
        self.assertTrue(topo["analysis_available"])
        self.assertGreater(topo["total_nodes"], 0)
        self.assertGreater(topo["total_components"], 0)
        self.assertIsNotNone(data["analysis_run"])
        self.assertIn("not necessarily railway network failures", topo["note"].lower())

        # Train catalogue coverage
        cat = data["catalogue_coverage"]
        self.assertEqual(
            cat["stops_with_times"] + cat["stops_missing_times"],
            cat["total_stops"],
        )
        self.assertEqual(
            cat["source_note"],
            "Coverage reflects the timetable records currently available in TrainTrack.",
        )

        # Geographic coverage honesty
        geo = data["geographic_coverage"]
        self.assertFalse(geo["completeness_measurable"])
        self.assertEqual(geo["completeness_label"], "Unavailable")


if __name__ == "__main__":
    unittest.main()
