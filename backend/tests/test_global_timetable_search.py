from datetime import date
import unittest

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.services.travel_tools_service import (
    find_trains_between_stations,
    parse_travel_date,
)


class TestGlobalTimetableSearch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_indian_date_parsing_dd_mm_yyyy(self):
        # 02-01-2027 MUST be 2 January 2027 (Saturday), NEVER 1 February 2027
        d = parse_travel_date("02-01-2027")
        self.assertEqual(d, date(2027, 1, 2))
        self.assertEqual(d.weekday(), 5)  # Saturday

        self.assertEqual(parse_travel_date("02/01/2027"), date(2027, 1, 2))
        self.assertEqual(parse_travel_date("2027-01-02"), date(2027, 1, 2))

        with self.assertRaises(ValueError):
            parse_travel_date("32-01-2027")

    def test_lko_ljn_kgm_mandatory_regression_02_01_2027(self):
        # API accepts DD-MM-YYYY directly
        r_lko = self.client.get(
            "/api/v1/travel-tools/trains-between-stations?from=LKO&to=KGM&date=02-01-2027&only_running=true"
        )
        self.assertEqual(r_lko.status_code, 200)
        d_lko = r_lko.json()["data"]
        self.assertEqual(d_lko["travel_date"], "2027-01-02")
        self.assertEqual(d_lko["travel_weekday"], "Sat")
        nums_lko = [t["train_number"] for t in d_lko["trains"]]
        self.assertIn("13019", nums_lko)
        self.assertNotIn("12209", nums_lko)
        self.assertNotIn("15043", nums_lko)

        # LJN is strictly separate from LKO — on Saturday 02-01-2027, 0 direct trains run LJN->KGM
        r_ljn_sat = self.client.get(
            "/api/v1/travel-tools/trains-between-stations?from=LJN&to=KGM&date=02-01-2027&only_running=true"
        )
        self.assertEqual(r_ljn_sat.status_code, 200)
        d_ljn_sat = r_ljn_sat.json()["data"]
        self.assertEqual(d_ljn_sat["total_matches"], 0)
        self.assertIn("LKO", d_ljn_sat["nearby_terminals"]["from"])

        # Sunday 03-01-2027: 15043 operates from LJN->KGM
        r_ljn_sun = self.client.get(
            "/api/v1/travel-tools/trains-between-stations?from=LJN&to=KGM&date=03-01-2027&only_running=true"
        )
        nums_sun = [t["train_number"] for t in r_ljn_sun.json()["data"]["trains"]]
        self.assertIn("15043", nums_sun)
        self.assertNotIn("12209", nums_sun)

        # Tuesday 05-01-2027: 12209 Garib Rath operates from LJN->KGM (weekly Tue)
        r_ljn_tue = self.client.get(
            "/api/v1/travel-tools/trains-between-stations?from=LJN&to=KGM&date=05-01-2027&only_running=true"
        )
        nums_tue = [t["train_number"] for t in r_ljn_tue.json()["data"]["trains"]]
        self.assertIn("12209", nums_tue)
        self.assertNotIn("15043", nums_tue)

    def test_hwh_ndls_weekday_filtering_12301_vs_12305(self):
        db = SessionLocal()
        try:
            sat_nums = [
                t["train_number"]
                for t in find_trains_between_stations(db, "HWH", "NDLS", travel_date=date(2027, 1, 2))["trains"]
            ]
            sun_nums = [
                t["train_number"]
                for t in find_trains_between_stations(db, "HWH", "NDLS", travel_date=date(2027, 1, 3))["trains"]
            ]
            self.assertIn("12301", sat_nums)
            self.assertNotIn("12305", sat_nums)
            self.assertIn("12305", sun_nums)
            self.assertNotIn("12301", sun_nums)
        finally:
            db.close()

    def test_renamed_station_aliases_globally(self):
        db = SessionLocal()
        try:
            for orig, dst in (
                ("CSMT", "PUNE"),
                ("MMCT", "NDLS"),
                ("RKMP", "NDLS"),
                ("PRYJ", "NDLS"),
                ("DDU", "NDLS"),
                ("MAS", "SBC"),
                ("PNBE", "NDLS"),
            ):
                res = find_trains_between_stations(db, orig, dst, only_running_on_date=False)
                self.assertGreater(res["total_matches"], 0, f"No matches for {orig}->{dst}")
        finally:
            db.close()

    def test_negative_cases_wrong_order_same_station_invalid(self):
        self.assertEqual(
            self.client.get("/api/v1/travel-tools/trains-between-stations?from=LKO&to=LKO").status_code,
            422,
        )
        self.assertEqual(
            self.client.get("/api/v1/travel-tools/trains-between-stations?from=BAD$CODE&to=KGM").status_code,
            422,
        )
        self.assertEqual(
            self.client.get("/api/v1/travel-tools/trains-between-stations?from=LKO&to=KGM&date=99-99-2027").status_code,
            422,
        )


if __name__ == "__main__":
    unittest.main()
