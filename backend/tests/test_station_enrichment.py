import unittest

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.services.station_enrichment_service import (
    audit_station_enrichment_coverage,
    get_station_enrichment_map,
    lookup_state_by_point_in_polygon,
    normalize_railway_zone,
    resolve_station_state_zone,
)


class TestStationEnrichment(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_state_enrichment_point_in_polygon(self) -> None:
        res = lookup_state_by_point_in_polygon(26.830675, 80.925291)
        self.assertEqual(res["state"], "Uttar Pradesh")
        self.assertEqual(res["source"], "POINT_IN_POLYGON")

    def test_missing_and_invalid_coordinates(self) -> None:
        self.assertIsNone(lookup_state_by_point_in_polygon(None, 80.9)["state"])
        self.assertIsNone(lookup_state_by_point_in_polygon(999.0, 80.9)["state"])
        self.assertIsNone(lookup_state_by_point_in_polygon(0.0, 0.0)["state"])

    def test_near_state_boundary_flagged(self) -> None:
        # Anand Vihar (ANVR) lies right along Delhi / Uttar Pradesh border
        res = lookup_state_by_point_in_polygon(28.6486144, 77.3140236)
        self.assertIsNotNone(res["state"])
        self.assertTrue(res["near_boundary"])

    def test_existing_verified_metadata_not_overwritten(self) -> None:
        db = SessionLocal()
        try:
            st, zn = resolve_station_state_zone(
                db,
                station_code="LKO",
                stored_state="Verified State",
                stored_zone="WR",
            )
            self.assertEqual(st, "Verified State")
            self.assertEqual(zn, "WR")
        finally:
            db.close()

    def test_enrichment_idempotency(self) -> None:
        db = SessionLocal()
        try:
            r1 = resolve_station_state_zone(db, station_code="LKO", stored_state=None, stored_zone=None)
            r2 = resolve_station_state_zone(db, station_code="LKO", stored_state=None, stored_zone=None)
            self.assertEqual(r1, r2)
            self.assertEqual(r1, ("Uttar Pradesh", "NR"))
        finally:
            db.close()

    def test_lko_state_zone_and_platform_handling(self) -> None:
        resp = self.client.get("/api/v1/stations/LKO/intelligence")
        self.assertEqual(resp.status_code, 200)
        basic = resp.json()["data"]["basic"]
        self.assertEqual(basic["station_code"], "LKO")
        self.assertEqual(basic["state"], "Uttar Pradesh")
        self.assertEqual(basic["zone"], "NR")
        self.assertIn("platform_count", basic)
        self.assertIn("mapped_osm_platform_count", basic)
        self.assertIn("platform_count_verified", basic)

    def test_bounds_api_includes_enriched_state_and_zone(self) -> None:
        resp = self.client.get(
            "/api/v1/stations/bounds",
            params={
                "min_lon": 80.5,
                "min_lat": 26.5,
                "max_lon": 81.2,
                "max_lat": 27.1,
                "limit": 50,
            },
        )
        self.assertEqual(resp.status_code, 200)
        rows = resp.json()["data"]
        lko = next((r for r in rows if r["station_code"] == "LKO"), None)
        self.assertIsNotNone(lko)
        self.assertEqual(lko["state"], "Uttar Pradesh")
        self.assertEqual(lko["zone"], "NR")

    def test_missing_station_metadata_does_not_fail(self) -> None:
        db = SessionLocal()
        try:
            st, zn = resolve_station_state_zone(
                db,
                station_code="ZZZZZ_NONEXISTENT",
                stored_state=None,
                stored_zone=None,
            )
            self.assertIsNone(st)
            self.assertIsNone(zn)
        finally:
            db.close()

    def test_audit_coverage_report(self) -> None:
        db = SessionLocal()
        try:
            rep = audit_station_enrichment_coverage(db)
            self.assertGreater(rep["after"]["has_state"], rep["before"]["has_state"])
            self.assertGreater(rep["after"]["has_zone"], rep["before"]["has_zone_valid"])
            self.assertGreaterEqual(rep["after"]["has_zone"], 8000)
            self.assertGreater(rep["after"]["zone_coverage_pct"], 88.0)
            self.assertIn("OSM_STATION_OPERATOR", rep["zone_source_distribution"])
            self.assertIn("HIGH", rep["zone_confidence_distribution"])
        finally:
            db.close()

    def test_normalize_railway_zone(self) -> None:
        self.assertEqual(normalize_railway_zone("North Central Railway"), "NCR")
        self.assertEqual(normalize_railway_zone("ECoR"), "ECoR")
        self.assertEqual(normalize_railway_zone("Konkan Railway Corporation Limited"), "KR")
        self.assertIsNone(normalize_railway_zone("?"))
        self.assertIsNone(normalize_railway_zone("Indian Railways"))
        self.assertIsNone(normalize_railway_zone("Delhi Metro Rail Corporation Limited"))
        self.assertIsNone(normalize_railway_zone("SR;Canara Bank"))

    def test_osm_operator_enrichment_and_conflict_handling(self) -> None:
        db = SessionLocal()
        try:
            enr = get_station_enrichment_map(db)
            # Enriched via OSM operator
            self.assertEqual(enr["VGLJ"]["zone"], "NCR")
            self.assertEqual(enr["VGLJ"]["zone_source"], "OSM_STATION_OPERATOR")
            self.assertEqual(enr["MBDP"]["zone"], "NR")
            self.assertEqual(enr["NBJU"]["zone"], "ECR")
            # Placeholder '?' in DB replaced by verified OSM operator
            self.assertEqual(enr["LLBR"]["zone"], "NFR")
            # Conflicting OSM operators left unresolved
            self.assertIsNone(enr["BBK"]["zone"])
            self.assertEqual(enr["BBK"]["zone_source"], "CONFLICTING_OSM_OPERATOR")
            # No evidence left unresolved
            self.assertIsNone(enr["BLYC"]["zone"])
            self.assertEqual(enr["BLYC"]["zone_source"], "UNRESOLVED")
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
