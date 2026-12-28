import unittest

from fastapi.testclient import TestClient

from app.main import app


class TestStationTimetableBoard(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_major_and_regional_stations_arrivals_and_departures(self) -> None:
        for code in ("LKO", "LJN", "NDLS", "HWH", "BCT", "MAS", "MBP"):
            for btype in ("departures", "arrivals"):
                resp = self.client.get(
                    f"/api/v1/stations/{code}/board",
                    params={"board_type": btype, "board_date": "2026-12-28", "limit": 5},
                )
                self.assertEqual(resp.status_code, 200, f"{code} {btype}")
                data = resp.json()["data"]
                self.assertEqual(data["station_code"], code)
                self.assertEqual(data["board_type"], btype)
                self.assertGreater(data["total_items"], 0, f"{code} {btype} empty")
                for item in data["items"]:
                    self.assertIn(
                        item["passenger_status"],
                        ("YET TO START", "RUNNING", "COMPLETED"),
                    )
                    if btype == "departures":
                        self.assertIsNotNone(item["scheduled_departure"])
                    else:
                        self.assertIsNotNone(item["scheduled_arrival"])

    def test_search_category_filter_and_empty_state(self) -> None:
        resp = self.client.get(
            "/api/v1/stations/NDLS/board",
            params={
                "board_type": "departures",
                "board_date": "2026-12-28",
                "category": "Rajdhani",
                "limit": 10,
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["data"]
        self.assertGreater(data["total_items"], 0)
        for item in data["items"]:
            self.assertEqual(item["category_name"], "Rajdhani")

        empty_resp = self.client.get(
            "/api/v1/stations/LKO/board",
            params={"q": "ZZZZ_NONEXISTENT_TRAIN_999"},
        )
        self.assertEqual(empty_resp.status_code, 200)
        self.assertEqual(empty_resp.json()["data"]["total_items"], 0)
        self.assertEqual(empty_resp.json()["data"]["items"], [])

    def test_running_day_filtering_for_non_daily_train(self) -> None:
        # 12303 (Poorva Express) originates HWH on Mon,Tue,Fri,Sat (not Wed)
        mon_resp = self.client.get(
            "/api/v1/stations/HWH/board",
            params={"board_type": "departures", "board_date": "2026-12-28", "q": "12303"},
        )
        self.assertEqual(mon_resp.status_code, 200)
        mon_nums = [x["train_number"] for x in mon_resp.json()["data"]["items"]]
        self.assertIn("12303", mon_nums)

        wed_resp = self.client.get(
            "/api/v1/stations/HWH/board",
            params={"board_type": "departures", "board_date": "2026-12-30", "q": "12303"},
        )
        self.assertEqual(wed_resp.status_code, 200)
        wed_nums = [x["train_number"] for x in wed_resp.json()["data"]["items"]]
        self.assertNotIn("12303", wed_nums)

    def test_missing_station_returns_404(self) -> None:
        resp = self.client.get("/api/v1/stations/ZZZZZ/board")
        self.assertEqual(resp.status_code, 404)


if __name__ == "__main__":
    unittest.main()
