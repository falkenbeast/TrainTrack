import unittest

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.services.punctuality_collector_service import get_punctuality_overview
from app.services.travel_tools_service import (
    get_travel_tool_train_schedule,
    parse_travel_date,
    plan_journey,
)


class TestStage3Overhaul2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_schedule_distance_hierarchy_and_monotonicity(self):
        db = SessionLocal()
        try:
            # Verified journey_stop distances (12301)
            s12301 = get_travel_tool_train_schedule(db, "12301")
            self.assertEqual(s12301["distance_meta"]["source"], "JOURNEY_STOP_VERIFIED")
            self.assertEqual(s12301["stops"][0]["distance_km"], 0.0)
            dists = [s["distance_km"] for s in s12301["stops"] if s["distance_km"] is not None]
            self.assertEqual(dists, sorted(dists))
            self.assertGreater(dists[-1], 1400)

            # Route-scaled estimate (13019) clearly labelled
            s13019 = get_travel_tool_train_schedule(db, "13019")
            self.assertEqual(s13019["distance_meta"]["source"], "ROUTE_ESTIMATE")
            self.assertEqual(s13019["stops"][0]["distance_km"], 0.0)
            d13019 = [s["distance_km"] for s in s13019["stops"] if s["distance_km"] is not None]
            self.assertEqual(d13019, sorted(d13019))
            self.assertEqual(s13019["stops"][-1]["distance_km"], s13019["total_distance_km"])

            # Verified timetable distances (15043)
            s15043 = get_travel_tool_train_schedule(db, "15043")
            self.assertEqual(s15043["distance_meta"]["source"], "TIMETABLE_VERIFIED")
            self.assertEqual(s15043["stops"][-1]["distance_km"], 342.0)
        finally:
            db.close()

    def test_unified_journey_planner_mandatory_cases(self):
        db = SessionLocal()
        try:
            # MSBR lacks timing data -> honest diagnostic, no fabricated trains
            msbr = plan_journey(db, "MSBR", "JP", travel_date=parse_travel_date("21-01-2027"))
            self.assertEqual(msbr["total_journeys"], 0)
            self.assertTrue(msbr["diagnostics"]["origin_untimed"])

            # Lucknow -> Nellore across all 3 requested dates
            for ds in ("30-12-2026", "31-12-2026", "09-01-2027"):
                res = plan_journey(db, "LKO", "NLR", travel_date=parse_travel_date(ds), max_changes=4)
                self.assertGreater(res["total_journeys"], 0, f"No journeys LKO->NLR on {ds}")
                # Verify strict non-decreasing num_changes ordering (Direct before 1C before 2C...)
                changes = [j["num_changes"] for j in res["journeys"]]
                self.assertEqual(changes, sorted(changes))
                # Verify no duplicate train legs within any journey
                for j in res["journeys"]:
                    tns = [l["train_number"] for l in j["legs"]]
                    self.assertEqual(len(tns), len(set(tns)))

            # LKO->KGM Sat: Direct 13019 ranked first
            lko_kgm = plan_journey(db, "LKO", "KGM", travel_date=parse_travel_date("02-01-2027"))
            self.assertEqual(lko_kgm["journeys"][0]["num_changes"], 0)
            self.assertEqual(lko_kgm["journeys"][0]["legs"][0]["train_number"], "13019")

            # LJN->KGM Sat: 0 direct, connecting journeys present
            ljn_sat = plan_journey(db, "LJN", "KGM", travel_date=parse_travel_date("02-01-2027"))
            self.assertEqual(ljn_sat["direct_count"], 0)
            self.assertGreater(ljn_sat["connecting_count"], 0)

            # LJN->KGM Sun: Direct 15043 ranked first
            ljn_sun = plan_journey(db, "LJN", "KGM", travel_date=parse_travel_date("03-01-2027"))
            self.assertEqual(ljn_sun["journeys"][0]["num_changes"], 0)
            self.assertEqual(ljn_sun["journeys"][0]["legs"][0]["train_number"], "15043")

            # LJN->KGM Tue: Direct 12209 ranked first
            ljn_tue = plan_journey(db, "LJN", "KGM", travel_date=parse_travel_date("05-01-2027"))
            self.assertEqual(ljn_tue["journeys"][0]["num_changes"], 0)
            self.assertEqual(ljn_tue["journeys"][0]["legs"][0]["train_number"], "12209")
        finally:
            db.close()

    def test_regional_network_journey_coverage(self):
        db = SessionLocal()
        try:
            for orig, dst in (
                ("CSMT", "PUNE"),   # West
                ("RKMP", "NDLS"),   # Central -> North
                ("PRYJ", "NDLS"),   # North
                ("MAS", "SBC"),     # South
                ("HWH", "NDLS"),    # East -> North
                ("GHY", "HWH"),     # Northeast -> East
            ):
                res = plan_journey(db, orig, dst, travel_date=parse_travel_date("02-01-2027"))
                self.assertGreater(res["total_journeys"], 0, f"No journeys for {orig}->{dst}")
                changes = [j["num_changes"] for j in res["journeys"]]
                self.assertEqual(changes, sorted(changes))
        finally:
            db.close()

    def test_punctuality_overview_separates_coverage_and_delays(self):
        res = self.client.get("/api/v1/travel-tools/punctuality-overview")
        self.assertEqual(res.status_code, 200)
        data = res.json()["data"]
        self.assertIn("delay_statistics", data)
        self.assertIn("network_coverage", data)
        self.assertGreater(data["network_coverage"]["matched_catalogue_trains"], 2000)
        self.assertGreater(data["network_coverage"]["catalogue_coverage_percentage"], 40.0)
        # Never fabricate zero-minute delay observations from GPS points
        self.assertEqual(data["delay_statistics"]["delay_sample_count"], 94)


if __name__ == "__main__":
    unittest.main()
