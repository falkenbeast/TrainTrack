from datetime import date, datetime, timedelta
import unittest

from fastapi.testclient import TestClient

from app.main import app
from app.services.journey_lifecycle_service import (
    IST,
    RECENTLY_COMPLETED_GRACE_HOURS,
    find_next_scheduled_service_date,
    resolve_journey_lifecycle,
)


class TestJourneyLifecycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_1_train_scheduled_in_future(self) -> None:
        now = datetime(2026, 12, 27, 10, 0, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="12301",
            service_date=date(2026, 12, 29),
            scheduled_departure_str="16:50",
            scheduled_arrival_str="10:05",
            destination_journey_day=2,
            running_days="Daily",
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "UPCOMING")
        self.assertEqual(res["display_status"], "YET TO START")
        self.assertEqual(res["route_presentation_mode"], "PLANNED_WHITE")
        self.assertFalse(res["show_estimated_marker"])

    def test_2_train_scheduled_today_not_yet_departed(self) -> None:
        now = datetime(2026, 12, 27, 10, 0, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="12002",
            service_date=date(2026, 12, 27),
            scheduled_departure_str="14:40",
            scheduled_arrival_str="22:30",
            running_days="Daily",
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "UPCOMING")
        self.assertEqual(res["display_status"], "YET TO START")
        self.assertEqual(res["route_presentation_mode"], "PLANNED_WHITE")

    def test_3_train_currently_running(self) -> None:
        now = datetime(2026, 12, 27, 15, 0, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="12555",
            service_date=date(2026, 12, 27),
            scheduled_departure_str="12:00",
            provider_status="RUNNING",
            has_live_position=True,
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "RUNNING")
        self.assertEqual(res["display_status"], "RUNNING")
        self.assertEqual(res["route_presentation_mode"], "PROGRESS_SPLIT")
        self.assertTrue(res["show_estimated_marker"])

    def test_4_overnight_running_train(self) -> None:
        # Started Dec 26 at 22:45, now Dec 27 at 03:15 IST
        now = datetime(2026, 12, 27, 3, 15, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="15654",
            service_date=date(2026, 12, 26),
            scheduled_departure_str="22:45",
            scheduled_arrival_str="18:15",
            destination_journey_day=2,
            provider_status="RUNNING",
            has_live_position=True,
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "RUNNING")
        self.assertEqual(res["service_date"], "2026-12-26")

    def test_5_completed_two_hours_ago(self) -> None:
        now = datetime(2026, 12, 27, 12, 0, tzinfo=IST)
        arr = now - timedelta(hours=2)
        res = resolve_journey_lifecycle(
            train_number="12004",
            service_date=date(2026, 12, 27),
            scheduled_departure_str="06:00",
            scheduled_arrival_str="09:50",
            actual_final_arrival_at=arr,
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "RECENTLY_COMPLETED")
        self.assertEqual(res["display_status"], "COMPLETED")
        self.assertEqual(res["route_presentation_mode"], "COMPLETED_GREEN")
        self.assertEqual(res["progress_percent"], 100.0)
        self.assertTrue(res["grace_period_active"])
        self.assertFalse(res["show_estimated_marker"])

    def test_6_completed_four_hours_ago(self) -> None:
        now = datetime(2026, 12, 27, 14, 0, tzinfo=IST)
        arr = now - timedelta(hours=4)
        res = resolve_journey_lifecycle(
            train_number="12004",
            service_date=date(2026, 12, 27),
            actual_final_arrival_at=arr,
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "RECENTLY_COMPLETED")
        self.assertTrue(res["grace_period_active"])

    def test_7_completed_just_under_five_hours_ago(self) -> None:
        now = datetime(2026, 12, 27, 15, 0, tzinfo=IST)
        arr = now - timedelta(hours=RECENTLY_COMPLETED_GRACE_HOURS) + timedelta(minutes=1)
        res = resolve_journey_lifecycle(
            train_number="12004",
            service_date=date(2026, 12, 27),
            actual_final_arrival_at=arr,
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "RECENTLY_COMPLETED")
        self.assertTrue(res["grace_period_active"])
        self.assertGreater(res["grace_remaining_seconds"], 0)

    def test_8_completed_more_than_five_hours_ago(self) -> None:
        now = datetime(2026, 12, 27, 18, 0, tzinfo=IST)
        arr = now - timedelta(hours=5, minutes=10)
        res = resolve_journey_lifecycle(
            train_number="12004",
            service_date=date(2026, 12, 27),
            scheduled_departure_str="06:00",
            actual_final_arrival_at=arr,
            running_days="Daily",
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "COMPLETED_EXPIRED")
        self.assertEqual(res["display_status"], "YET TO START")
        self.assertEqual(res["route_presentation_mode"], "PLANNED_WHITE")
        self.assertFalse(res["grace_period_active"])
        self.assertEqual(res["next_service_date"], "2026-12-28")

    def test_9_actual_final_arrival_unavailable_with_provider_completion(self) -> None:
        now = datetime(2026, 12, 27, 13, 0, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="12302",
            service_date=date(2026, 12, 27),
            scheduled_departure_str="06:00",
            scheduled_arrival_str="11:00",
            provider_reported_completed=True,
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "RECENTLY_COMPLETED")
        self.assertFalse(res["actual_arrival_available"])
        self.assertIsNone(res["actual_final_arrival"])
        self.assertEqual(res["completion_evidence_source"], "SCHEDULED_WITH_COMPLETION_EVIDENCE")

    def test_10_scheduled_arrival_without_completion_evidence_is_unknown(self) -> None:
        now = datetime(2026, 12, 27, 13, 0, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="12302",
            service_date=date(2026, 12, 27),
            scheduled_departure_str="06:00",
            scheduled_arrival_str="11:00",
            provider_reported_completed=False,
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "UNKNOWN")
        self.assertEqual(res["passenger_status"], "YET TO START")
        self.assertEqual(res["display_status"], "YET TO START")

    def test_11_non_daily_operating_days(self) -> None:
        # 2026-12-27 is Sunday; train runs Mon/Wed/Fri
        next_d = find_next_scheduled_service_date(date(2026, 12, 27), "Mon,Wed,Fri")
        self.assertEqual(next_d, date(2026, 12, 28))

    def test_12_next_service_date_not_tomorrow(self) -> None:
        # 2026-12-28 is Monday; train runs Mon/Thu -> next after Monday is Thursday Dec 31
        now = datetime(2026, 12, 28, 23, 0, tzinfo=IST)
        arr = datetime(2026, 12, 28, 16, 0, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="22436",
            service_date=date(2026, 12, 28),
            scheduled_departure_str="06:00",
            actual_final_arrival_at=arr,
            running_days="Mon,Thu",
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "COMPLETED_EXPIRED")
        self.assertEqual(res["next_service_date"], "2026-12-31")

    def test_13_missing_live_position_for_confirmed_running_train(self) -> None:
        now = datetime(2026, 12, 27, 15, 0, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="12555",
            service_date=date(2026, 12, 27),
            scheduled_departure_str="10:00",
            provider_status="RUNNING",
            has_live_position=False,
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "RUNNING")
        self.assertEqual(res["display_status"], "RUNNING")
        self.assertFalse(res["show_estimated_marker"])
        self.assertIsNone(res["status_note"])

    def test_14_cancelled_journey(self) -> None:
        res = resolve_journey_lifecycle(
            train_number="12555",
            service_date=date(2026, 12, 27),
            cancelled=True,
        )
        self.assertEqual(res["lifecycle_state"], "CANCELLED")
        self.assertEqual(res["passenger_status"], "YET TO START")
        self.assertEqual(res["display_status"], "YET TO START")
        self.assertEqual(res["route_presentation_mode"], "PLANNED_WHITE")

    def test_15_unknown_lifecycle_state_and_api_endpoint(self) -> None:
        res = resolve_journey_lifecycle(
            train_number="99999",
            service_date=date(2026, 12, 27),
        )
        self.assertEqual(res["lifecycle_state"], "UNKNOWN")
        resp = self.client.get("/api/v1/trains/13009/lifecycle")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("lifecycle_state", resp.json()["data"])

    def test_16_jammu_mail_24033_before_departure_not_running(self) -> None:
        # 24033 departs DLI at 20:20 IST; at 14:15 IST with incomplete/stale RUNNING status & no coords/dep,
        # it must resolve to UPCOMING (Yet to start), NOT RUNNING.
        now = datetime(2026, 12, 27, 14, 15, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="24033",
            service_date=date(2026, 12, 27),
            scheduled_departure_str="20:20",
            scheduled_arrival_str="06:25",
            destination_journey_day=2,
            running_days="Daily",
            provider_status="RUNNING",
            has_live_position=False,
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "UPCOMING")
        self.assertEqual(res["display_status"], "YET TO START")
        self.assertEqual(res["route_presentation_mode"], "PLANNED_WHITE")
        self.assertFalse(res["show_estimated_marker"])

        resp = self.client.get("/api/v1/trains/24033/lifecycle")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["data"]
        self.assertEqual(data["train_number"], "24033")
        self.assertIn(data["passenger_status"], ("YET TO START", "RUNNING", "COMPLETED"))

        resp_13007 = self.client.get("/api/v1/trains/13007/lifecycle")
        self.assertEqual(resp_13007.status_code, 200)
        d_13007 = resp_13007.json()["data"]
        self.assertEqual(d_13007["train_number"], "13007")
        self.assertIn(d_13007["passenger_status"], ("YET TO START", "RUNNING", "COMPLETED"))
        self.assertNotEqual(d_13007["lifecycle_state"], "UNKNOWN")

    def test_17_non_daily_train_on_non_operating_date_resolves_next_upcoming(self) -> None:
        # 2026-12-29 is Tuesday; train runs Mon,Wed,Fri -> next operating date is Wed Dec 30
        now = datetime(2026, 12, 29, 10, 0, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="22436",
            service_date=date(2026, 12, 29),
            scheduled_departure_str="06:00",
            running_days="Mon,Wed,Fri",
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "UPCOMING")
        self.assertEqual(res["display_status"], "YET TO START")
        self.assertEqual(res["next_service_date"], "2026-12-30")
        self.assertEqual(res["route_presentation_mode"], "PLANNED_WHITE")

    def test_18_exact_five_hour_grace_boundary(self) -> None:
        now = datetime(2026, 12, 27, 15, 0, tzinfo=IST)
        exact_arr = datetime(2026, 12, 27, 10, 0, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="12004",
            service_date=date(2026, 12, 27),
            scheduled_departure_str="06:00",
            scheduled_arrival_str="09:50",
            actual_final_arrival_at=exact_arr,
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "RECENTLY_COMPLETED")
        self.assertTrue(res["grace_period_active"])
        self.assertEqual(res["grace_remaining_seconds"], 0)

    def test_19_past_date_without_evidence_does_not_become_upcoming(self) -> None:
        now = datetime(2027, 1, 1, 10, 0, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="12301",
            service_date=date(2026, 12, 30),
            scheduled_departure_str="16:50",
            scheduled_arrival_str="10:05",
            destination_journey_day=2,
            running_days="Mon,Wed,Fri",
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "UNKNOWN")
        self.assertIsNone(res["next_service_date"])
        self.assertFalse(res["show_estimated_marker"])

    def test_20_future_date_is_upcoming_without_marker(self) -> None:
        now = datetime(2027, 1, 1, 10, 0, tzinfo=IST)
        res = resolve_journey_lifecycle(
            train_number="12301",
            service_date=date(2027, 1, 4),
            scheduled_departure_str="16:50",
            scheduled_arrival_str="10:05",
            destination_journey_day=2,
            running_days="Mon,Wed,Fri",
            reference_now=now,
        )
        self.assertEqual(res["lifecycle_state"], "UPCOMING")
        self.assertEqual(res["passenger_status"], "YET TO START")
        self.assertEqual(res["route_presentation_mode"], "PLANNED_WHITE")
        self.assertFalse(res["show_estimated_marker"])


if __name__ == "__main__":
    unittest.main()
