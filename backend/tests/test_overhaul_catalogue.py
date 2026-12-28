import unittest

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.services.catalogue_verification_scheduler import DEFAULT_INTERVAL_SECONDS
from app.services.station_intelligence_service import get_station_timetable_board
from app.services.train_classification_service import _load_stage35_index, classify_train
from app.services.train_service import get_verified_category_map
from app.services.travel_tools_service import get_travel_tool_train_schedule


class TestOverhaulCatalogueAndIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _load_stage35_index.cache_clear()
        cls.client = TestClient(app)

    def test_12435_and_corrected_trains_never_rajdhani(self):
        db = SessionLocal()
        try:
            cat_map = get_verified_category_map(db)
            expected = {
                "12435": "Others",
                "12436": "Others",
                "12235": "Others",
                "12236": "Others",
                "12439": "Superfast Express",
                "12440": "Superfast Express",
                "12493": "Superfast Express",
                "12494": "Superfast Express",
                "22423": "Superfast Express",
                "22424": "Superfast Express",
                "12244": "Shatabdi",
                "12349": "Others",
                "15657": "Others",
                "12301": "Rajdhani",
                "22436": "Vande Bharat",
            }
            for tn, exp_cat in expected.items():
                sch = get_travel_tool_train_schedule(db, tn)
                self.assertIsNotNone(sch, f"{tn} missing in catalogue")
                self.assertEqual(sch["category"], exp_cat, f"Schedule mismatch for {tn}")
                self.assertEqual(cat_map[tn]["category"], exp_cat, f"Shared map mismatch for {tn}")

            # Even if a stale caller passes old 'Rajdhani Exp' name, authoritative override wins
            stale_guard = classify_train(
                train_number="12435",
                train_name="DIBRUGARH TOWN - NEW DELHI Rajdhani Exp",
            )
            self.assertEqual(stale_guard.category_name, "Others")
            self.assertIn("Garib Rath", stale_guard.canonical_train_name)
        finally:
            db.close()

    def test_station_board_returns_complete_paginated_total(self):
        db = SessionLocal()
        try:
            dep = get_station_timetable_board(db, "HWH", board_type="departures", page=1, limit=25)
            self.assertGreater(dep["total_items"], 100)
            self.assertEqual(len(dep["items"]), 25)
            self.assertGreaterEqual(dep["total_pages"], 5)

            dep_last = get_station_timetable_board(
                db, "HWH", board_type="departures", page=dep["total_pages"], limit=25
            )
            self.assertGreater(len(dep_last["items"]), 0)
        finally:
            db.close()

    def test_catalogue_verification_scheduler_status_endpoint(self):
        self.assertEqual(DEFAULT_INTERVAL_SECONDS, 604800)
        res = self.client.get("/api/v1/travel-tools/catalogue-verification/status")
        self.assertEqual(res.status_code, 200)
        data = res.json()["data"]
        self.assertEqual(data["interval_days"], 7.0)


if __name__ == "__main__":
    unittest.main()
