import unittest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.database import SessionLocal
from app.main import app
from app.models.station import Station
from app.models.topology import StationTrackConnectivity


class TestStationIntelligence(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_station_search_exact_and_partial(self) -> None:
        resp = self.client.get("/api/v1/stations/search", params={"q": "NDLS", "limit": 10})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["success"])
        self.assertGreaterEqual(body["count"], 1)
        self.assertEqual(body["data"][0]["station_code"], "NDLS")
        self.assertTrue(body["data"][0]["has_coordinates"])

        partial_resp = self.client.get("/api/v1/stations/search", params={"q": "Howrah", "limit": 10})
        self.assertEqual(partial_resp.status_code, 200)
        p_body = partial_resp.json()
        codes = [item["station_code"] for item in p_body["data"]]
        self.assertIn("HWH", codes)

    def test_station_intelligence_ndls_and_ynrk(self) -> None:
        for code in ("NDLS", "YNRK"):
            resp = self.client.get(f"/api/v1/stations/{code}/intelligence")
            self.assertEqual(resp.status_code, 200, f"Expected 200 for {code}")
            body = resp.json()
            self.assertTrue(body["success"])
            data = body["data"]
            self.assertEqual(data["basic"]["station_code"], code)
            self.assertIn("network", data)
            self.assertIn("infrastructure", data)
            self.assertIn("routes", data)
            self.assertIn("completeness_note", data["routes"])
            self.assertIn("proximity_note", data["network"])

    def test_station_intelligence_missing_coordinates(self) -> None:
        with SessionLocal() as db:
            st = db.execute(
                select(Station).where(Station.latitude.is_(None)).limit(1)
            ).scalar_one_or_none()
        if st is None:
            self.skipTest("No stations without coordinates in database")
        resp = self.client.get(f"/api/v1/stations/{st.station_code}/intelligence")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["data"]
        self.assertFalse(data["basic"]["has_coordinates"])
        self.assertEqual(data["network"]["connectivity_status"], "MISSING_COORDINATES")
        self.assertEqual(data["network"]["connectivity_label"], "Coordinates unavailable")

    def test_ambiguous_station_not_marked_verified(self) -> None:
        with SessionLocal() as db:
            row = db.execute(
                select(Station.station_code)
                .join(
                    StationTrackConnectivity,
                    StationTrackConnectivity.station_id == Station.id,
                )
                .where(
                    StationTrackConnectivity.connectivity_status
                    == "MULTIPLE_POSSIBLE_CONNECTIONS"
                )
                .limit(1)
            ).scalar_one_or_none()
        if row is None:
            self.skipTest("No ambiguous station connectivity rows found")
        resp = self.client.get(f"/api/v1/stations/{row}/intelligence")
        self.assertEqual(resp.status_code, 200)
        net = resp.json()["data"]["network"]
        self.assertEqual(net["connectivity_status"], "MULTIPLE_POSSIBLE_CONNECTIONS")
        self.assertNotEqual(net["connectivity_label"], "Verified")
        self.assertTrue(net["has_multiple_connections"])

    def test_station_intelligence_not_found_and_invalid(self) -> None:
        resp_404 = self.client.get("/api/v1/stations/ZZZZ99/intelligence")
        self.assertEqual(resp_404.status_code, 404)

        resp_422 = self.client.get("/api/v1/stations/INVALID!@$/intelligence")
        self.assertEqual(resp_422.status_code, 422)

    def test_station_catalogue_trains_many_pagination_and_sorting(self) -> None:
        resp1 = self.client.get(
            "/api/v1/stations/NDLS/trains",
            params={"page": 1, "limit": 10, "sort_by": "train_number"},
        )
        self.assertEqual(resp1.status_code, 200)
        d1 = resp1.json()["data"]
        self.assertEqual(d1["station_code"], "NDLS")
        self.assertGreaterEqual(d1["total_trains"], 200)
        self.assertEqual(len(d1["items"]), 10)
        self.assertEqual(
            d1["source_note"],
            "Showing trains available in the TrainTrack railway timetable catalogue.",
        )

        nums1 = [x["train_number"] for x in d1["items"]]
        self.assertEqual(nums1, sorted(nums1))

        resp2 = self.client.get(
            "/api/v1/stations/NDLS/trains",
            params={"page": 2, "limit": 10, "sort_by": "train_number"},
        )
        self.assertEqual(resp2.status_code, 200)
        nums2 = [x["train_number"] for x in resp2.json()["data"]["items"]]
        self.assertEqual(len(set(nums1) & set(nums2)), 0)

        resp_name = self.client.get(
            "/api/v1/stations/NDLS/trains",
            params={"page": 1, "limit": 10, "sort_by": "train_name"},
        )
        self.assertEqual(resp_name.status_code, 200)
        names = [x["train_name"] for x in resp_name.json()["data"]["items"]]
        self.assertEqual(len(names), 10)
        self.assertNotEqual(
            [x["train_number"] for x in resp_name.json()["data"]["items"]],
            nums1,
        )
        self.assertLess(names[0].lower(), names[-1].lower())

    def test_station_catalogue_trains_search_and_empty(self) -> None:
        resp_num = self.client.get(
            "/api/v1/stations/NDLS/trains",
            params={"q": "1230", "page": 1, "limit": 10},
        )
        self.assertEqual(resp_num.status_code, 200)
        d_num = resp_num.json()["data"]
        self.assertGreaterEqual(d_num["total_trains"], 1)
        self.assertTrue(any("1230" in x["train_number"] for x in d_num["items"]))

        resp_name = self.client.get(
            "/api/v1/stations/NDLS/trains",
            params={"q": "Rajdhani", "page": 1, "limit": 10},
        )
        self.assertEqual(resp_name.status_code, 200)
        d_name = resp_name.json()["data"]
        self.assertGreaterEqual(d_name["total_trains"], 1)
        self.assertTrue(all("rajdhani" in x["train_name"].lower() for x in d_name["items"]))

        resp_empty = self.client.get("/api/v1/stations/YNRK/trains")
        self.assertEqual(resp_empty.status_code, 200)
        d_empty = resp_empty.json()["data"]
        self.assertEqual(d_empty["total_trains"], 0)
        self.assertEqual(d_empty["items"], [])

    def test_station_catalogue_trains_multi_visit_and_missing_times(self) -> None:
        # Check origin/destination missing arrival or departure handling on NDLS
        resp = self.client.get(
            "/api/v1/stations/NDLS/trains",
            params={"q": "12301", "page": 1, "limit": 10},
        )
        self.assertEqual(resp.status_code, 200)
        items = resp.json()["data"]["items"]
        self.assertEqual(len(items), 1)
        t = items[0]
        self.assertEqual(t["train_number"], "12301")
        # 12301 terminates at NDLS -> scheduled_departure is None -> UNAVAILABLE
        self.assertIsNotNone(t["scheduled_arrival"])
        self.assertIsNone(t["scheduled_departure"])
        self.assertEqual(t["arrival_status"], "AVAILABLE")
        self.assertEqual(t["departure_status"], "UNAVAILABLE")

        # Verify a train visiting a station more than once preserves all visits
        # without duplicating the train entry
        from app.models.train_catalogue import TrainCatalogueStop
        from sqlalchemy import func
        with SessionLocal() as db:
            multi = db.execute(
                select(
                    TrainCatalogueStop.train_number,
                    TrainCatalogueStop.station_code,
                    func.count(TrainCatalogueStop.id).label("cnt"),
                )
                .join(Station, func.upper(func.trim(Station.station_code)) == TrainCatalogueStop.station_code)
                .where(TrainCatalogueStop.station_code.is_not(None))
                .group_by(TrainCatalogueStop.train_number, TrainCatalogueStop.station_code)
                .having(func.count(TrainCatalogueStop.id) > 1)
                .limit(1)
            ).one_or_none()
        if multi is not None:
            m_resp = self.client.get(
                f"/api/v1/stations/{multi.station_code}/trains",
                params={"q": multi.train_number, "page": 1, "limit": 10},
            )
            self.assertEqual(m_resp.status_code, 200)
            m_data = m_resp.json()["data"]
            matched = [x for x in m_data["items"] if x["train_number"] == multi.train_number]
            self.assertEqual(len(matched), 1)
            self.assertEqual(matched[0]["visit_count"], multi.cnt)
            self.assertEqual(len(matched[0]["visits"]), multi.cnt)

        # Verify invalid sort_by, unknown station, and invalid station code
        self.assertEqual(
            self.client.get("/api/v1/stations/NDLS/trains", params={"sort_by": "bad"}).status_code,
            422,
        )
        self.assertEqual(self.client.get("/api/v1/stations/ZZZZ99/trains").status_code, 404)
        self.assertEqual(self.client.get("/api/v1/stations/INVALID!@$/trains").status_code, 422)


if __name__ == "__main__":
    unittest.main()
