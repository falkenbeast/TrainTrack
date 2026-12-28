import unittest

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.services.catalogue_route_geometry_service import (
    QUALITY_COMPLETE,
    audit_catalogue_route_geometry_coverage,
    compute_and_persist_catalogue_route_geometry,
)


class TestCatalogueRouteGeometry(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_representative_trains_complete_geometry(self) -> None:
        cases = [
            ("24033", 62),
            ("12002", 86),
            ("22436", 3),
            ("12301", 217),
            ("12951", 201),
        ]
        for tn, expected_hops in cases:
            resp = self.client.get(f"/api/v1/trains/{tn}/route-geometry")
            self.assertEqual(resp.status_code, 200, tn)
            data = resp.json()["data"]
            self.assertTrue(data["geometry_available"], tn)
            self.assertEqual(data["geometry_quality"], QUALITY_COMPLETE, tn)
            self.assertEqual(data["geometry_source"], "OSM_CONNECTED_TRACK_GRAPH", tn)
            self.assertEqual(data["covered_hops"], expected_hops, tn)
            self.assertEqual(data["total_hops"], expected_hops, tn)
            self.assertGreater(data["matched_segments"], 0, tn)
            self.assertIn(data["geometry"]["type"], ("LineString", "MultiLineString"), tn)

    def test_nationwide_coverage_audit(self) -> None:
        db = SessionLocal()
        try:
            rep = audit_catalogue_route_geometry_coverage(db)
            self.assertGreaterEqual(rep["eligible_trains"], 5100)
            self.assertGreaterEqual(rep["geometry_coverage_pct"], 99.5)
            self.assertGreaterEqual(rep["complete"], 3700)
            self.assertGreaterEqual(rep["complete_coverage_pct"], 73.0)
        finally:
            db.close()

    def test_compute_idempotency(self) -> None:
        db = SessionLocal()
        try:
            res = compute_and_persist_catalogue_route_geometry(db, "24033", commit=True)
            self.assertIsNotNone(res)
            self.assertEqual(res["geometry_quality"], QUALITY_COMPLETE)
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
