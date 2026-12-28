from datetime import date
import unittest

from fastapi.testclient import TestClient

from app.main import app
from app.services.gtfs_rt_service import (
    MIN_POLL_INTERVAL_SECONDS,
    TRANSIT_RADAR_ATTRIBUTION,
    decode_gtfs_rt_feed,
)
from app.services.travel_tools_service import evaluate_operating_day


def _encode_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _ld(field_num: int, payload: bytes) -> bytes:
    return _encode_varint((field_num << 3) | 2) + _encode_varint(len(payload)) + payload


def _vi(field_num: int, val: int) -> bytes:
    return _encode_varint((field_num << 3) | 0) + _encode_varint(val)


class TestTravelToolsUnit(unittest.TestCase):
    def test_operating_day_with_overnight_offset(self):
        # Mon = 0, Tue = 1. Train runs only Mondays; boarding on Day 2 happens Tuesday.
        runs_tue, status_tue = evaluate_operating_day("Mon", date(2026, 12, 29), 2)
        self.assertTrue(runs_tue)
        self.assertEqual(status_tue, "OPERATES")

        # Boarding on Day 2 on Wednesday means origin was Tuesday -> does NOT run.
        runs_wed, status_wed = evaluate_operating_day("Mon", date(2026, 12, 30), 2)
        self.assertFalse(runs_wed)
        self.assertEqual(status_wed, "DOES_NOT_RUN")

        # Missing running_days is honestly marked UNKNOWN.
        runs_unk, status_unk = evaluate_operating_day(None, date(2026, 12, 28), 1)
        self.assertIsNone(runs_unk)
        self.assertEqual(status_unk, "UNKNOWN")

    def test_gtfs_rt_decoder_minimal_feed(self):
        header = _ld(1, b"2.0") + _vi(3, 1798449175)
        trip = _ld(3, b"20261228") + _ld(5, b"12301")
        veh = _ld(1, trip) + _vi(5, 1798449175) + _ld(7, b"CNB")
        entity = _ld(1, b"12301:20261228") + _ld(4, veh)
        raw = _ld(1, header) + _ld(2, entity)

        decoded = decode_gtfs_rt_feed(raw)
        self.assertEqual(decoded["feed_version"], "2.0")
        self.assertEqual(decoded["vehicle_count"], 1)
        self.assertEqual(decoded["trip_update_count"], 0)
        self.assertEqual(decoded["alert_count"], 0)
        self.assertIn("12301", decoded["vehicles_by_train"])
        self.assertEqual(MIN_POLL_INTERVAL_SECONDS, 60.0)
        self.assertEqual(TRANSIT_RADAR_ATTRIBUTION["url"], "https://transit.bengawalk.com")


class TestTravelToolsApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_trains_between_stations_validation_and_search(self):
        same = self.client.get("/api/v1/travel-tools/trains-between-stations?from=NDLS&to=NDLS")
        self.assertEqual(same.status_code, 422)

        res = self.client.get(
            "/api/v1/travel-tools/trains-between-stations?from=HWH&to=NDLS&date=2026-12-28&limit=10"
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()["data"]
        self.assertGreater(body["total_matches"], 0)
        for tr in body["trains"]:
            # Never return pass-through stations as boarding/alighting stops.
            f_arr = tr["from_station"]["scheduled_arrival"]
            f_dep = tr["from_station"]["scheduled_departure"]
            if f_arr and f_dep:
                self.assertNotEqual(f_arr, f_dep)

    def test_trains_between_stations_mmct_alias(self):
        res = self.client.get("/api/v1/travel-tools/trains-between-stations?from=MMCT&to=NDLS")
        self.assertEqual(res.status_code, 200)
        data = res.json()["data"]
        self.assertIn("BCT", data["searched_codes"]["from"])
        self.assertGreater(data["total_matches"], 0)

    def test_schedule_endpoint_halts_vs_pass_through(self):
        bad = self.client.get("/api/v1/travel-tools/trains/ABC/schedule")
        self.assertEqual(bad.status_code, 422)

        missing = self.client.get("/api/v1/travel-tools/trains/99999/schedule")
        self.assertEqual(missing.status_code, 404)

        res = self.client.get("/api/v1/travel-tools/trains/12301/schedule")
        self.assertEqual(res.status_code, 200)
        data = res.json()["data"]
        self.assertEqual(data["train_number"], "12301")
        self.assertEqual(data["category"], "Rajdhani")
        self.assertGreater(data["pass_through_count"], 0)
        self.assertEqual(len(data["stops"]), data["total_halts"])
        self.assertTrue(all(s["is_halt"] for s in data["stops"]))

    def test_connecting_trains_and_journey_planner(self):
        conn = self.client.get(
            "/api/v1/travel-tools/connecting-trains?from=LKO&to=SBC&date=2026-12-28&limit=5"
        )
        self.assertEqual(conn.status_code, 200)
        cdata = conn.json()["data"]
        self.assertGreater(cdata["total_matches"], 0)
        self.assertIn("disclaimer", cdata)
        first = cdata["connections"][0]
        self.assertIn(first["transfer_risk"], ("TIGHT", "MODERATE", "COMFORTABLE"))
        self.assertGreaterEqual(first["transfer_wait_minutes"], 30)

        plan = self.client.get(
            "/api/v1/travel-tools/journey-planner?from=LKO&to=SBC&date=2026-12-28&limit=5"
        )
        self.assertEqual(plan.status_code, 200)
        pdata = plan.json()["data"]
        self.assertIn("direct_options", pdata)
        self.assertIn("connecting_options", pdata)

    def test_compare_trains(self):
        same = self.client.get("/api/v1/travel-tools/compare?train_a=12301&train_b=12301")
        self.assertEqual(same.status_code, 422)

        res = self.client.get("/api/v1/travel-tools/compare?train_a=12301&train_b=12302")
        self.assertEqual(res.status_code, 200)
        data = res.json()["data"]
        self.assertEqual(data["train_a"]["train_number"], "12301")
        self.assertEqual(data["train_b"]["train_number"], "12302")
        self.assertIn("sample_count", data["train_a"]["historical_punctuality"])

    def test_running_status_three_state_only(self):
        res = self.client.get("/api/v1/travel-tools/trains/22436/running-status?date=2026-12-28")
        self.assertEqual(res.status_code, 200)
        data = res.json()["data"]
        self.assertIn(
            data["lifecycle"]["display_status"],
            ("YET TO START", "RUNNING", "COMPLETED"),
        )

    def test_service_alerts_endpoint(self):
        res = self.client.get("/api/v1/travel-tools/service-alerts")
        self.assertEqual(res.status_code, 200)
        data = res.json()["data"]
        self.assertEqual(data["gtfs_rt_alert_count"], 0)
        self.assertEqual(data["loko_attribution"]["url"], "https://loko.devh.in")


if __name__ == "__main__":
    unittest.main()
