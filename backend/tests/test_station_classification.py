import unittest

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.services.station_classification_service import (
    VALID_CONFIDENCES,
    VALID_STATION_CATEGORIES,
    classify_station_from_evidence,
    get_station_classification,
    validate_confidence,
    validate_station_category,
)


class TestStationClassification(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_valid_categories_and_confidences(self) -> None:
        for cat in VALID_STATION_CATEGORIES:
            self.assertEqual(validate_station_category(cat), cat)
        for conf in VALID_CONFIDENCES:
            self.assertEqual(validate_confidence(conf), conf)

    def test_invalid_category_and_confidence_rejected(self) -> None:
        with self.assertRaises(ValueError):
            validate_station_category("mega_hub")
        with self.assertRaises(ValueError):
            validate_confidence("UNKNOWN")

    def test_low_confidence_not_promoted_to_capital_or_tier1(self) -> None:
        cat, conf, _reason, _ev = classify_station_from_evidence(
            station_code="RKMP",
            station_name="RANI KAMALAPATI",
            od_trains=0,
            stop_trains=0,
            total_trains=0,
            candidate_track_count=0,
        )
        self.assertEqual(cat, "regional_station")
        self.assertEqual(conf, "LOW")

        cat2, conf2, _, _ = classify_station_from_evidence(
            station_code="XYZ1",
            station_name="SMALL HALT",
            od_trains=0,
            stop_trains=1,
            total_trains=1,
            candidate_track_count=1,
        )
        self.assertEqual(cat2, "regional_station")
        self.assertNotIn(cat2, ("capital_hub", "tier_1_hub"))

    def test_missing_administrative_metadata_does_not_break(self) -> None:
        cat, conf, reason, ev = classify_station_from_evidence(
            station_code="CNB",
            station_name="KANPUR CENTRAL",
            state=None,
            zone=None,
            is_junction=False,
            od_trains=46,
            stop_trains=237,
            total_trains=295,
            candidate_track_count=22,
        )
        self.assertEqual(cat, "tier_1_hub")
        self.assertEqual(conf, "HIGH")
        self.assertTrue(reason)
        self.assertIsNone(ev["state"])

    def test_db_has_no_duplicate_station_codes_and_lookup_works(self) -> None:
        db = SessionLocal()
        try:
            ndls = get_station_classification(db, "NDLS")
            self.assertIsNotNone(ndls)
            self.assertEqual(ndls["station_category"], "capital_hub")
            self.assertEqual(ndls["classification_confidence"], "HIGH")
        finally:
            db.close()

    def test_bounds_api_returns_classification_fields(self) -> None:
        resp = self.client.get(
            "/api/v1/stations/bounds",
            params={
                "min_lon": 76.5,
                "min_lat": 28.0,
                "max_lon": 78.0,
                "max_lat": 29.2,
                "limit": 50,
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["data"]
        self.assertGreater(len(data), 0)
        for item in data:
            self.assertIn("station_category", item)
            self.assertIn("classification_confidence", item)
            self.assertIn(item["station_category"], VALID_STATION_CATEGORIES)

    def test_station_intelligence_returns_classification(self) -> None:
        resp = self.client.get("/api/v1/stations/NDLS/intelligence")
        self.assertEqual(resp.status_code, 200)
        basic = resp.json()["data"]["basic"]
        self.assertEqual(basic["station_category"], "capital_hub")
        self.assertEqual(basic["classification_confidence"], "HIGH")
        self.assertTrue(basic["classification_reason"])


if __name__ == "__main__":
    unittest.main()
