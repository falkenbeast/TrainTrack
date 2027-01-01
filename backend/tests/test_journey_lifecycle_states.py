"""
Comprehensive deterministic regression tests for the 8-state Journey Lifecycle
& Operational Status machine, including Train 18233 (Narmada Express) on
1 January 2027 at 15:30 IST (scheduled departure 16:10 IST).

All tests use mocked provider inputs and fixed Asia/Kolkata clocks.
"""
from __future__ import annotations

import os
import sys
import unittest
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.services.journey_lifecycle_service import IST, resolve_journey_lifecycle


class TestJourneyLifecycleStates(unittest.TestCase):
    def test_01_18233_before_departure_with_parked_coords_is_yet_to_start(self):
        # Train 18233 — Narmada Express, Indore Jn (INDB), 2027-01-01, sched dep 16:10 IST, now 15:30 IST
        now = datetime(2027, 1, 1, 15, 30, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            origin_station={"station_code": "INDB", "station_name": "Indore Jn"},
            destination_station={"station_code": "BSP", "station_name": "Bilaspur Jn"},
            scheduled_departure_str="16:10",
            scheduled_arrival_str="16:50",
            destination_journey_day=2,
            running_days="Daily",
            provider_status="RUNNING",
            loco_status="RUNNING",
            has_live_position=True,  # parked at INDB with GPS coords
            actual_departure_at=None,
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "UPCOMING")
        self.assertEqual(res["operational_status"], "YET_TO_START")
        self.assertEqual(res["display_status"], "YET TO START")
        self.assertEqual(res["progress_percent"], 0.0)
        self.assertFalse(res["show_estimated_marker"])
        self.assertEqual(res["status_message"], "Scheduled departure at 16:10 IST")

    def test_02_after_scheduled_departure_no_confirmation_is_scheduled(self):
        now = datetime(2027, 1, 1, 16, 15, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            running_days="Daily",
            actual_departure_at=None,
            reference_now=now,
        )
        self.assertEqual(res["operational_status"], "SCHEDULED")
        self.assertEqual(res["data_availability"], "PARTIAL")
        self.assertFalse(res["show_estimated_marker"])
        self.assertIn("16:10 IST", res["status_message"])

    def test_03_verified_early_actual_departure_at_1605_is_running(self):
        now = datetime(2027, 1, 1, 16, 6, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            actual_departure_at="2027-01-01T16:05:00+05:30",
            has_live_position=True,
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "RUNNING")
        self.assertEqual(res["operational_status"], "RUNNING")
        self.assertTrue(res["show_estimated_marker"])
        self.assertEqual(res["evidence_source"], "ACTUAL_DEPARTURE")

    def test_04_explicit_provider_confirmed_delay(self):
        now = datetime(2027, 1, 1, 15, 50, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            loco_status="DELAYED",
            delay_minutes=25,
            reference_now=now,
        )
        self.assertEqual(res["operational_status"], "DELAYED")
        self.assertEqual(res["status_message"], "Departure delayed by 25 minutes")
        self.assertEqual(res["progress_percent"], 0.0)
        self.assertFalse(res["show_estimated_marker"])

    def test_05_loco_confirms_cancellation(self):
        now = datetime(2027, 1, 1, 15, 30, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            loco_status="CANCELLED",
            loco_cancelled=True,
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "CANCELLED")
        self.assertEqual(res["operational_status"], "CANCELLED")
        self.assertEqual(res["status_message"], "This train has been cancelled for 1 Jan 2027.")
        self.assertEqual(res["progress_percent"], 0.0)
        self.assertFalse(res["show_estimated_marker"])
        self.assertEqual(res["evidence_source"], "LOCO_CANCELLATION")

    def test_06_ntes_confirms_cancellation_when_loco_lacks_info(self):
        now = datetime(2027, 1, 1, 15, 30, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            loco_status=None,
            ntes_status="CANCELLED",
            ntes_cancelled=True,
            reference_now=now,
        )
        self.assertEqual(res["operational_status"], "CANCELLED")
        self.assertEqual(res["evidence_source"], "NTES_CANCELLATION")

    def test_07_both_providers_unavailable_is_status_unavailable_not_cancelled(self):
        now = datetime(2027, 1, 1, 16, 40, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            provider_error=True,
            reference_now=now,
        )
        self.assertEqual(res["operational_status"], "STATUS_UNAVAILABLE")
        self.assertEqual(res["data_availability"], "UNAVAILABLE")
        self.assertNotEqual(res["operational_status"], "CANCELLED")
        self.assertIn("does not confirm cancellation", res["status_message"])

    def test_08_empty_provider_response_not_automatically_cancelled(self):
        now = datetime(2027, 1, 1, 17, 0, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            provider_empty=True,
            reference_now=now,
        )
        self.assertEqual(res["operational_status"], "STATUS_UNAVAILABLE")
        self.assertNotEqual(res["lifecycle_state"], "CANCELLED")

    def test_09_loco_and_ntes_disagree_about_cancellation_conflict_handling(self):
        now = datetime(2027, 1, 1, 16, 30, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            loco_status="RUNNING",
            ntes_status="CANCELLED",
            ntes_cancelled=True,
            reference_now=now,
        )
        self.assertEqual(res["operational_status"], "STATUS_UNAVAILABLE")
        self.assertEqual(res["data_availability"], "CONFLICT")
        self.assertIsNotNone(res["provider_conflict"])
        self.assertEqual(res["provider_conflict"]["reason"], "CANCELLATION_DISAGREEMENT")
        self.assertNotEqual(res["lifecycle_state"], "CANCELLED")

    def test_10_same_train_different_originating_date_isolated(self):
        now = datetime(2027, 1, 1, 15, 30, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            provider_service_date=date(2026, 12, 31),  # yesterday's run!
            scheduled_departure_str="16:10",
            loco_status="RUNNING",
            actual_departure_at="2026-12-31T16:12:00+05:30",
            has_live_position=True,
            reference_now=now,
        )
        self.assertTrue(res["instance_mismatch"])
        self.assertEqual(res["operational_status"], "YET_TO_START")
        self.assertFalse(res["show_estimated_marker"])

    def test_11_overnight_journey_remains_running(self):
        now = datetime(2027, 1, 2, 3, 15, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            scheduled_arrival_str="16:50",
            destination_journey_day=2,
            actual_departure_at="2027-01-01T16:14:00+05:30",
            has_live_position=True,
            reference_now=now,
        )
        self.assertEqual(res["operational_status"], "RUNNING")
        self.assertEqual(res["service_date"], "2027-01-01")
        self.assertTrue(res["show_estimated_marker"])

    def test_12_impossible_early_departure_ignored(self):
        # Departure 4h early (>2h guard) rejected as bogus/wrong instance
        now = datetime(2027, 1, 1, 15, 30, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            actual_departure_at="2027-01-01T12:00:00+05:30",
            reference_now=now,
        )
        self.assertEqual(res["operational_status"], "YET_TO_START")
        self.assertIsNone(res["actual_departure"])

    def test_13_stale_loco_response_does_not_override_lifecycle(self):
        now = datetime(2027, 1, 1, 16, 40, tzinfo=IST)
        stale_ts = (now - timedelta(hours=3)).isoformat()
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            loco_status="RUNNING",
            has_live_position=True,
            observation_timestamp=stale_ts,
            reference_now=now,
        )
        self.assertTrue(res["observation_stale"])
        self.assertEqual(res["operational_status"], "STATUS_UNAVAILABLE")
        self.assertFalse(res["show_estimated_marker"])

    def test_14_confirmed_non_operation(self):
        now = datetime(2027, 1, 1, 18, 0, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            not_operated=True,
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "NOT_OPERATED")
        self.assertEqual(res["operational_status"], "NOT_OPERATED")
        self.assertEqual(res["status_message"], "This service did not operate on 1 Jan 2027.")
        self.assertFalse(res["show_estimated_marker"])

    def test_15_completed_journey(self):
        now = datetime(2027, 1, 2, 17, 30, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            scheduled_arrival_str="16:50",
            destination_journey_day=2,
            actual_departure_at="2027-01-01T16:12:00+05:30",
            actual_final_arrival_at="2027-01-02T16:55:00+05:30",
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "RECENTLY_COMPLETED")
        self.assertEqual(res["operational_status"], "COMPLETED")
        self.assertEqual(res["status_message"], "Journey completed.")
        self.assertEqual(res["progress_percent"], 100.0)
        self.assertFalse(res["show_estimated_marker"])

    def test_16_cancellation_transition_after_scheduled(self):
        # First call at 16:15 -> SCHEDULED
        t1 = datetime(2027, 1, 1, 16, 15, tzinfo=IST)
        r1 = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            reference_now=t1,
        )
        self.assertEqual(r1["operational_status"], "SCHEDULED")
        # Second call at 16:25 with NTES cancellation -> CANCELLED
        t2 = datetime(2027, 1, 1, 16, 25, tzinfo=IST)
        r2 = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            ntes_status="CANCELLED",
            ntes_cancelled=True,
            reference_now=t2,
        )
        self.assertEqual(r2["operational_status"], "CANCELLED")

    def test_17_missing_station_timing_is_not_cancellation(self):
        now = datetime(2027, 1, 1, 17, 30, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="18233",
            service_date=date(2027, 1, 1),
            scheduled_departure_str="16:10",
            loco_status="RUNNING",
            has_live_position=True,
            actual_departure_at=None,  # origin timing missing from provider
            reference_now=now,
        )
        self.assertEqual(res["operational_status"], "RUNNING")
        self.assertNotEqual(res["lifecycle_state"], "CANCELLED")


if __name__ == "__main__":
    unittest.main()
