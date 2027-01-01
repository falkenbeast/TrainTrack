"""
Regression tests for centralized station-level actual arrival/departure
timing reconciliation (`timing_reconciliation_service.py`) and
`POST /api/v1/trains/timings/reconcile`.

All tests are deterministic and use mocked provider payloads (zero live
network dependency on Loco or NTES).
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.services.timing_reconciliation_service import reconcile_station_timings


def _base_52264_route():
    return [
        {
            "station_code": "MLN",
            "station_name": "Mailani",
            "is_origin": True,
            "is_destination": False,
            "scheduled_arrival": None,
            "scheduled_departure": {"time": "10:15", "date": "2027-01-01"},
        },
        {
            "station_code": "KKRH",
            "station_name": "Kakraha Rest House",
            "is_origin": False,
            "is_destination": False,
            "scheduled_arrival": {"time": "13:20", "date": "2027-01-01"},
            "scheduled_departure": {"time": "13:21", "date": "2027-01-01"},
        },
        {
            "station_code": "MIW",
            "station_name": "Mihin Purwa",
            "is_origin": False,
            "is_destination": False,
            "scheduled_arrival": {"time": "13:33", "date": "2027-01-01"},
            "scheduled_departure": {"time": "13:34", "date": "2027-01-01"},
        },
        {
            "station_code": "GGH",
            "station_name": "Gaighat Halt",
            "is_origin": False,
            "is_destination": False,
            "scheduled_arrival": {"time": "13:46", "date": "2027-01-01"},
            "scheduled_departure": {"time": "13:47", "date": "2027-01-01"},
        },
        {
            "station_code": "NNP",
            "station_name": "Nanpara Jn",
            "is_origin": False,
            "is_destination": True,
            "scheduled_arrival": {"time": "14:25", "date": "2027-01-01"},
            "scheduled_departure": None,
        },
    ]


class TestTimingReconciliation(unittest.TestCase):
    def test_01_loco_provides_both_arrival_and_departure(self):
        res = reconcile_station_timings(
            train_number="52264",
            journey_date="2027-01-01",
            base_stations=_base_52264_route(),
            loko_snapshot={
                "train_number": "52264",
                "journey_date": "2027-01-01",
                "observation_timestamp": "2027-01-01T14:15:00+05:30",
                "stations": [
                    {
                        "station_code": "MLN",
                        "station_name": "Mailani",
                        "actual_departure": {"time": "10:17", "date": "2027-01-01"},
                    },
                    {
                        "station_code": "GGH",
                        "station_name": "Gaighat Halt",
                        "actual_arrival": {"time": "14:13", "date": "2027-01-01"},
                        "actual_departure": {"time": "14:13", "date": "2027-01-01"},
                    },
                ],
            },
        )
        mln = res["stations"][0]
        ggh = res["stations"][3]
        self.assertEqual(mln["departure_source"], "LOCO")
        self.assertEqual(mln["freshness_status"], "COMPLETE")
        self.assertEqual(ggh["actual_arrival"]["time"], "14:13")
        self.assertEqual(ggh["actual_departure"]["time"], "14:13")
        self.assertEqual(ggh["arrival_source"], "LOCO")
        self.assertEqual(ggh["departure_source"], "LOCO")
        self.assertEqual(ggh["arrival_delay"], 27)
        self.assertEqual(ggh["departure_delay"], 26)
        self.assertEqual(ggh["freshness_status"], "COMPLETE")

    def test_02_loco_arrival_only_ntes_provides_departure(self):
        res = reconcile_station_timings(
            train_number="52264",
            journey_date="2027-01-01",
            base_stations=_base_52264_route(),
            loko_snapshot={
                "train_number": "52264",
                "journey_date": "2027-01-01",
                "observation_timestamp": "2027-01-01T13:50:00+05:30",
                "stations": [
                    {
                        "station_code": "KKRH",
                        "actual_arrival": {"time": "13:30", "date": "2027-01-01"},
                    }
                ],
            },
            ntes_snapshot={
                "train_number": "52264",
                "journey_date": "2027-01-01",
                "observation_timestamp": "2027-01-01T13:52:00+05:30",
                "stations": [
                    {
                        "station_code": "KKRH",
                        "actual_departure": {"time": "13:32", "date": "2027-01-01", "is_dynamic": False},
                    }
                ],
            },
        )
        kkrh = res["stations"][1]
        self.assertEqual(kkrh["actual_arrival"]["time"], "13:30")
        self.assertEqual(kkrh["arrival_source"], "LOCO")
        self.assertEqual(kkrh["arrival_delay"], 10)
        self.assertEqual(kkrh["actual_departure"]["time"], "13:32")
        self.assertEqual(kkrh["departure_source"], "NTES")
        self.assertEqual(kkrh["departure_delay"], 11)
        self.assertEqual(kkrh["freshness_status"], "COMPLETE")
        self.assertIn({"station_code": "KKRH", "event": "departure"}, res["diagnostics"]["ntes_supplied"])

    def test_03_loco_departure_only_ntes_provides_arrival(self):
        res = reconcile_station_timings(
            train_number="52264",
            journey_date="2027-01-01",
            base_stations=_base_52264_route(),
            loko_snapshot={
                "train_number": "52264",
                "journey_date": "2027-01-01",
                "stations": [
                    {
                        "station_code": "MIW",
                        "actual_departure": {"time": "13:45", "date": "2027-01-01"},
                    }
                ],
            },
            ntes_snapshot={
                "train_number": "52264",
                "journey_date": "2027-01-01",
                "stations": [
                    {
                        "station_code": "MIW",
                        "actual_arrival": {"time": "13:43", "date": "2027-01-01", "is_dynamic": False},
                    }
                ],
            },
        )
        miw = res["stations"][2]
        self.assertEqual(miw["actual_arrival"]["time"], "13:43")
        self.assertEqual(miw["arrival_source"], "NTES")
        self.assertEqual(miw["actual_departure"]["time"], "13:45")
        self.assertEqual(miw["departure_source"], "LOCO")
        self.assertEqual(miw["freshness_status"], "COMPLETE")

    def test_04_loco_neither_ntes_provides_both(self):
        res = reconcile_station_timings(
            train_number="52264",
            journey_date="2027-01-01",
            base_stations=_base_52264_route(),
            loko_snapshot={"train_number": "52264", "journey_date": "2027-01-01", "stations": []},
            ntes_snapshot={
                "train_number": "52264",
                "journey_date": "2027-01-01",
                "stations": [
                    {
                        "station_code": "KKRH",
                        "actual_arrival": {"time": "13:29", "date": "01-Jan", "is_dynamic": False},
                        "actual_departure": {"time": "13:30", "date": "01-Jan", "is_dynamic": False},
                    }
                ],
            },
        )
        kkrh = res["stations"][1]
        self.assertEqual(kkrh["arrival_source"], "NTES")
        self.assertEqual(kkrh["departure_source"], "NTES")
        self.assertEqual(kkrh["arrival_delay"], 9)
        self.assertEqual(kkrh["departure_delay"], 9)
        self.assertTrue(res["diagnostics"]["ntes_fallback_attempted"])

    def test_05_neither_source_provides_actuals(self):
        res = reconcile_station_timings(
            train_number="52264",
            journey_date="2027-01-01",
            base_stations=_base_52264_route(),
            loko_snapshot={"train_number": "52264", "journey_date": "2027-01-01", "stations": []},
            ntes_snapshot={
                "train_number": "52264",
                "journey_date": "2027-01-01",
                "stations": [
                    {
                        "station_code": "KKRH",
                        "actual_arrival": {"time": "13:35", "date": "01-Jan", "is_dynamic": True},
                    }
                ],
            },
        )
        kkrh = res["stations"][1]
        self.assertIsNone(kkrh["actual_arrival"])
        self.assertIsNone(kkrh["actual_departure"])
        self.assertIsNone(kkrh["arrival_source"])
        self.assertIsNone(kkrh["departure_source"])
        self.assertEqual(kkrh["freshness_status"], "UNAVAILABLE")

    def test_06_disagreement_loco_wins_and_logged(self):
        res = reconcile_station_timings(
            train_number="52264",
            journey_date="2027-01-01",
            base_stations=_base_52264_route(),
            loko_snapshot={
                "train_number": "52264",
                "journey_date": "2027-01-01",
                "stations": [
                    {
                        "station_code": "GGH",
                        "actual_arrival": {"time": "14:13", "date": "2027-01-01"},
                        "actual_departure": {"time": "14:13", "date": "2027-01-01"},
                    }
                ],
            },
            ntes_snapshot={
                "train_number": "52264",
                "journey_date": "2027-01-01",
                "stations": [
                    {
                        "station_code": "GGH",
                        "actual_arrival": {"time": "14:18", "date": "2027-01-01", "is_dynamic": False},
                        "actual_departure": {"time": "14:19", "date": "2027-01-01", "is_dynamic": False},
                    }
                ],
            },
        )
        ggh = res["stations"][3]
        self.assertEqual(ggh["actual_arrival"]["time"], "14:13")
        self.assertEqual(ggh["arrival_source"], "LOCO")
        self.assertEqual(len(res["diagnostics"]["disagreements"]), 2)
        self.assertEqual(res["diagnostics"]["disagreements"][0]["chosen_source"], "LOCO")

    def test_07_later_response_omits_previous_actuals_preserved_and_source_kept(self):
        previous = [
            {
                "station_code": "KKRH",
                "actual_arrival": {"time": "13:29", "date": "2027-01-01", "source": "NTES"},
                "actual_departure": {"time": "13:30", "date": "2027-01-01", "source": "LOCO"},
                "arrival_source": "NTES",
                "departure_source": "LOCO",
                "observation_timestamp": "2027-01-01T13:35:00+05:30",
            }
        ]
        res = reconcile_station_timings(
            train_number="52264",
            journey_date="2027-01-01",
            base_stations=_base_52264_route(),
            previous_stations=previous,
            loko_snapshot={
                "train_number": "52264",
                "journey_date": "2027-01-01",
                "observation_timestamp": "2027-01-01T14:00:00+05:30",
                "stations": [{"station_code": "KKRH"}],
            },
        )
        kkrh = res["stations"][1]
        self.assertEqual(kkrh["actual_arrival"]["time"], "13:29")
        self.assertEqual(kkrh["arrival_source"], "NTES")
        self.assertTrue(kkrh["arrival_retained_unconfirmed"])
        self.assertEqual(kkrh["actual_departure"]["time"], "13:30")
        self.assertEqual(kkrh["departure_source"], "LOCO")
        self.assertTrue(kkrh["departure_retained_unconfirmed"])
        self.assertEqual(kkrh["freshness_status"], "RETAINED")

    def test_08_older_response_after_newer_is_rejected(self):
        previous = [
            {
                "station_code": "GGH",
                "actual_arrival": {"time": "14:13", "date": "2027-01-01", "source": "LOCO"},
                "observation_timestamp": "2027-01-01T14:20:00+05:30",
            }
        ]
        res = reconcile_station_timings(
            train_number="52264",
            journey_date="2027-01-01",
            base_stations=_base_52264_route(),
            previous_stations=previous,
            loko_snapshot={
                "train_number": "52264",
                "journey_date": "2027-01-01",
                "observation_timestamp": "2027-01-01T14:10:00+05:30",
                "stations": [
                    {
                        "station_code": "GGH",
                        "actual_arrival": {"time": "14:01", "date": "2027-01-01"},
                    }
                ],
            },
        )
        ggh = res["stations"][3]
        self.assertEqual(ggh["actual_arrival"]["time"], "14:13")
        self.assertTrue(ggh["arrival_retained_unconfirmed"])

    def test_09_multiple_journey_dates_strictly_isolated(self):
        res = reconcile_station_timings(
            train_number="52264",
            journey_date="2027-01-01",
            base_stations=_base_52264_route(),
            loko_snapshot={
                "train_number": "52264",
                "journey_date": "2026-12-31",  # wrong run date!
                "stations": [
                    {
                        "station_code": "GGH",
                        "actual_arrival": {"time": "13:50", "date": "2026-12-31"},
                    }
                ],
            },
            ntes_snapshot={
                "train_number": "52265",  # wrong train number!
                "journey_date": "2027-01-01",
                "stations": [
                    {
                        "station_code": "GGH",
                        "actual_departure": {"time": "13:55", "date": "2027-01-01"},
                    }
                ],
            },
        )
        ggh = res["stations"][3]
        self.assertIsNone(ggh["actual_arrival"])
        self.assertIsNone(ggh["actual_departure"])
        self.assertFalse(res["diagnostics"]["loko_instance_matched"])
        self.assertFalse(res["diagnostics"]["ntes_instance_matched"])

    def test_10_midnight_crossing_delay_calculation(self):
        base = [
            {
                "station_code": "A",
                "station_name": "Origin A",
                "is_origin": True,
                "scheduled_departure": {"time": "23:50", "date": "2027-01-01"},
            },
            {
                "station_code": "B",
                "station_name": "Mid B",
                "scheduled_arrival": {"time": "23:55", "date": "2027-01-01"},
                "scheduled_departure": {"time": "23:58", "date": "2027-01-01"},
            },
            {
                "station_code": "C",
                "station_name": "Dest C",
                "is_destination": True,
                "scheduled_arrival": {"time": "00:10", "date": "2027-01-02"},
            },
        ]
        res = reconcile_station_timings(
            train_number="12533",
            journey_date="2027-01-01",
            base_stations=base,
            loko_snapshot={
                "train_number": "12533",
                "journey_date": "2027-01-01",
                "stations": [
                    {
                        "station_code": "B",
                        "actual_arrival": {"time": "00:05", "date": "2027-01-02"},
                        "actual_departure": {"time": "00:10", "date": "2027-01-02"},
                    },
                    {
                        "station_code": "C",
                        "actual_arrival": {"time": "00:25", "date": "2027-01-02"},
                    },
                ],
            },
        )
        self.assertEqual(res["stations"][1]["arrival_delay"], 10)
        self.assertEqual(res["stations"][1]["departure_delay"], 12)
        self.assertEqual(res["stations"][2]["arrival_delay"], 15)
        self.assertEqual(res["stations"][2]["freshness_status"], "COMPLETE")

    def test_11_arrived_not_departed_does_not_infer_departure(self):
        res = reconcile_station_timings(
            train_number="52264",
            journey_date="2027-01-01",
            base_stations=_base_52264_route(),
            loko_snapshot={
                "train_number": "52264",
                "journey_date": "2027-01-01",
                "stations": [
                    {
                        "station_code": "GGH",
                        "actual_arrival": {"time": "14:13", "date": "2027-01-01"},
                    }
                ],
            },
        )
        ggh = res["stations"][3]
        self.assertEqual(ggh["actual_arrival"]["time"], "14:13")
        self.assertIsNone(ggh["actual_departure"])
        self.assertEqual(ggh["freshness_status"], "PARTIAL")

    def test_12_departed_missing_arrival_does_not_infer_arrival(self):
        res = reconcile_station_timings(
            train_number="52264",
            journey_date="2027-01-01",
            base_stations=_base_52264_route(),
            loko_snapshot={
                "train_number": "52264",
                "journey_date": "2027-01-01",
                "stations": [
                    {
                        "station_code": "GGH",
                        "actual_departure": {"time": "14:13", "date": "2027-01-01"},
                    }
                ],
            },
        )
        ggh = res["stations"][3]
        self.assertIsNone(ggh["actual_arrival"])
        self.assertEqual(ggh["actual_departure"]["time"], "14:13")
        self.assertEqual(ggh["freshness_status"], "PARTIAL")

    def test_13_future_journey_never_gets_actual_timings(self):
        res = reconcile_station_timings(
            train_number="52264",
            journey_date="2027-01-02",
            base_stations=_base_52264_route(),
            is_future=True,
            loko_snapshot={
                "train_number": "52264",
                "journey_date": "2027-01-02",
                "stations": [
                    {
                        "station_code": "GGH",
                        "actual_arrival": {"time": "14:13", "date": "2027-01-02"},
                        "actual_departure": {"time": "14:13", "date": "2027-01-02"},
                    }
                ],
            },
        )
        for st in res["stations"]:
            self.assertIsNone(st["actual_arrival"])
            self.assertIsNone(st["actual_departure"])
            self.assertEqual(st["freshness_status"], "FUTURE")

    def test_14_early_and_exact_delay_calculations(self):
        res = reconcile_station_timings(
            train_number="52264",
            journey_date="2027-01-01",
            base_stations=_base_52264_route(),
            loko_snapshot={
                "train_number": "52264",
                "journey_date": "2027-01-01",
                "stations": [
                    {
                        "station_code": "KKRH",
                        "actual_arrival": {"time": "13:18", "date": "2027-01-01"},
                        "actual_departure": {"time": "13:21", "date": "2027-01-01"},
                    }
                ],
            },
        )
        kkrh = res["stations"][1]
        self.assertEqual(kkrh["arrival_delay"], -2)
        self.assertEqual(kkrh["departure_delay"], 0)

    def test_15_alias_and_repeated_stop_name_matching(self):
        base = [
            {
                "station_code": "JHS",
                "station_name": "Jhansi",
                "is_origin": True,
                "scheduled_departure": {"time": "08:00", "date": "2027-01-01"},
            },
            {
                "station_code": "LKO",
                "station_name": "Lucknow Charbagh",
                "scheduled_arrival": {"time": "12:00", "date": "2027-01-01"},
                "scheduled_departure": {"time": "12:10", "date": "2027-01-01"},
            },
            {
                "station_code": "JHS",
                "station_name": "Jhansi",
                "is_destination": True,
                "scheduled_arrival": {"time": "17:00", "date": "2027-01-01"},
            },
        ]
        res = reconcile_station_timings(
            train_number="12345",
            journey_date="2027-01-01",
            base_stations=base,
            loko_snapshot={
                "train_number": "12345",
                "journey_date": "2027-01-01",
                "stations": [
                    {
                        "station_code": "VGLJ",  # alias for JHS (first visit)
                        "station_name": "Virangana Lakshmibai Jhansi",
                        "actual_departure": {"time": "08:05", "date": "2027-01-01"},
                    },
                    {
                        "station_code": "LJN",  # distinct station code -> MUST NOT match LKO!
                        "station_name": "Lucknow Charbagh",
                        "actual_arrival": {"time": "12:22", "date": "2027-01-01"},
                    },
                    {
                        "station_code": "VGLJ",  # second visit
                        "station_name": "Virangana Lakshmibai Jhansi",
                        "actual_arrival": {"time": "17:10", "date": "2027-01-01"},
                    },
                ],
            },
        )
        self.assertEqual(res["stations"][0]["actual_departure"]["time"], "08:05")
        self.assertIsNone(res["stations"][1]["actual_arrival"])  # LJN != LKO
        self.assertEqual(res["stations"][2]["actual_arrival"]["time"], "17:10")

    def test_16_missing_station_records_do_not_break_timeline(self):
        res = reconcile_station_timings(
            train_number="52264",
            journey_date="2027-01-01",
            base_stations=_base_52264_route(),
            loko_snapshot={"train_number": "52264", "journey_date": "2027-01-01", "stations": [None, {}]},
            ntes_snapshot=None,
        )
        self.assertEqual(len(res["stations"]), 5)
        self.assertEqual(res["diagnostics"]["source_counts"]["MISSING"], 8)  # 4 arr + 4 dep

    def test_17_api_endpoint_reconcile_route(self):
        from fastapi.testclient import TestClient
        from app.main import app

        client = TestClient(app)
        resp = client.post(
            "/api/v1/trains/timings/reconcile",
            json={
                "train_number": "52264",
                "journey_date": "2027-01-01",
                "base_stations": _base_52264_route(),
                "loko_snapshot": {
                    "train_number": "52264",
                    "journey_date": "2027-01-01",
                    "stations": [
                        {
                            "station_code": "GGH",
                            "actual_arrival": {"time": "14:13", "date": "2027-01-01"},
                            "actual_departure": {"time": "14:13", "date": "2027-01-01"},
                        }
                    ],
                },
                "ntes_snapshot": {
                    "train_number": "52264",
                    "journey_date": "2027-01-01",
                    "stations": [
                        {
                            "station_code": "KKRH",
                            "actual_arrival": {"time": "13:28", "date": "01-Jan", "is_dynamic": False},
                        }
                    ],
                },
            },
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["success"])
        data = body["data"]
        self.assertEqual(data["stations"][1]["arrival_source"], "NTES")
        self.assertIsNone(data["stations"][1]["actual_departure"])
        self.assertEqual(data["stations"][3]["arrival_source"], "LOCO")
        self.assertEqual(data["stations"][3]["arrival_delay"], 27)
        self.assertEqual(data["stations"][3]["departure_delay"], 26)

        bad = client.post(
            "/api/v1/trains/timings/reconcile",
            json={"train_number": "ABCD", "journey_date": "2027-01-01", "base_stations": []},
        )
        self.assertEqual(bad.status_code, 422)


if __name__ == "__main__":
    unittest.main()
