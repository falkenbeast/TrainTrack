from datetime import datetime, timedelta, timezone
import unittest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.config import settings
from app.core.database import SessionLocal
from app.main import app
from app.models.live_map import FleetIngestionState, TrainCohortRegistry
from app.services.fleet_scheduler_service import (
    acquire_fleet_lock,
    compute_backoff_seconds,
    release_fleet_lock,
    run_fleet_cycle,
    select_due_cohort_trains,
)
from app.services.fleet_source_adapters import check_request_governance


class TestStage222FleetScheduler(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def tearDown(self) -> None:
        with SessionLocal() as db:
            db.execute(
                delete(FleetIngestionState).where(
                    FleetIngestionState.source_identifier.like("TEST_%")
                )
            )
            db.execute(
                delete(FleetIngestionState).where(
                    FleetIngestionState.source_identifier == "DRY_RUN_SIMULATOR"
                )
            )
            # Reset any test-touched Rajdhani rows back to inactive clean state
            db.query(TrainCohortRegistry).filter(
                TrainCohortRegistry.cohort_group == "RAJDHANI_EXPRESS"
            ).update(
                {
                    "is_active": False,
                    "next_due_at": None,
                    "last_attempted_at": None,
                    "last_succeeded_at": None,
                    "retry_count": 0,
                    "last_status": None,
                    "last_error": None,
                }
            )
            db.commit()

    def test_defaults_and_existing_8_min_scheduler_unchanged(self) -> None:
        self.assertFalse(settings.FLEET_INGESTION_ENABLED)
        self.assertTrue(settings.FLEET_DRY_RUN)
        self.assertEqual(settings.FLEET_REFRESH_INTERVAL_MINUTES, 15)
        self.assertEqual(settings.NTES_REFRESH_INTERVAL_SECONDS, 480)

    def test_disabled_scheduler_blocks_execution(self) -> None:
        with SessionLocal() as db:
            res = run_fleet_cycle(
                db,
                source_identifier="LOKO_API",
                access_method="BULK_LIVE_MAP",
                dry_run=False,
                fleet_enabled=False,
            )
        self.assertFalse(res["executed"])
        self.assertEqual(res["reason"], "FLEET_INGESTION_DISABLED")

    def test_governance_blocks_unauthorized_and_ntes_bulk(self) -> None:
        # Loko without authorization
        d_loko = check_request_governance(
            source_identifier="LOKO_API",
            access_method="BULK_LIVE_MAP",
            dry_run=False,
            fleet_enabled=True,
        )
        self.assertFalse(d_loko.allowed)
        self.assertEqual(d_loko.reason, "SOURCE_NOT_AUTHORIZED")

        # Bengawalk without authorization
        d_benga = check_request_governance(
            source_identifier="BENGAWALK_GTFS_RT",
            access_method="GTFS_RT_FEED",
            dry_run=False,
            fleet_enabled=True,
        )
        self.assertFalse(d_benga.allowed)
        self.assertEqual(d_benga.reason, "SOURCE_NOT_AUTHORIZED")

        # NTES individual adapter blocks bulk
        d_ntes = check_request_governance(
            source_identifier="NTES_INDIVIDUAL",
            access_method="BULK_LIVE_MAP",
            dry_run=False,
            fleet_enabled=True,
        )
        self.assertFalse(d_ntes.allowed)
        self.assertEqual(d_ntes.reason, "UNSUPPORTED_ACCESS_METHOD")

    def test_quota_and_overlap_lock_and_stale_recovery(self) -> None:
        now = datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc)
        state_quota = FleetIngestionState(
            source_identifier="TEST_QUOTA",
            minute_window_start=now - timedelta(seconds=10),
            minute_requests=settings.FLEET_MAX_REQUESTS_PER_MINUTE,
            hour_window_start=now - timedelta(seconds=10),
            hour_requests=10,
        )
        d_min = check_request_governance(
            source_identifier="DRY_RUN_SIMULATOR",
            access_method="DRY_RUN",
            state=state_quota,
            dry_run=True,
            fleet_enabled=False,
            now_utc=now,
        )
        self.assertFalse(d_min.allowed)
        self.assertEqual(d_min.reason, "MINUTE_QUOTA_EXCEEDED")

        with SessionLocal() as db:
            st = FleetIngestionState(source_identifier="TEST_LOCK")
            db.add(st)
            db.flush()
            self.assertTrue(acquire_fleet_lock(db, st, now_utc=now))
            # Concurrent lock immediately fails
            self.assertFalse(
                acquire_fleet_lock(db, st, now_utc=now + timedelta(minutes=1))
            )
            # Stale lock (>10m) recovers after restart
            self.assertTrue(
                acquire_fleet_lock(db, st, now_utc=now + timedelta(minutes=12))
            )
            release_fleet_lock(db, st, now_utc=now + timedelta(minutes=12))
            db.commit()

    def test_dry_run_cycle_15_min_interval_and_retry_backoff(self) -> None:
        now = datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc)
        self.assertEqual(compute_backoff_seconds(1), 60)
        self.assertEqual(compute_backoff_seconds(2), 120)
        self.assertEqual(compute_backoff_seconds(3), 240)

        with SessionLocal() as db:
            # Pick 3 Rajdhani trains for dry-run cycle (using only_active=False in test)
            due = select_due_cohort_trains(
                db,
                cohort_groups=["RAJDHANI_EXPRESS"],
                only_active=False,
                limit=3,
                now_utc=now,
            )
            self.assertEqual(len(due), 3)
            fail_train = due[2].train_number

            res = run_fleet_cycle(
                db,
                source_identifier="DRY_RUN_SIMULATOR",
                access_method="DRY_RUN",
                dry_run=True,
                fleet_enabled=False,
                simulate_failure_trains={fail_train},
                cohort_groups=["RAJDHANI_EXPRESS"],
                only_active=False,
                limit=3,
                now_utc=now,
            )
            self.assertTrue(res["executed"])
            self.assertEqual(res["succeeded"], 2)
            self.assertEqual(res["failed"], 1)

            # Immediate second cycle 10s later must NOT re-select the 2 succeeded trains
            # or the backed-off failed train
            due_again = select_due_cohort_trains(
                db,
                cohort_groups=["RAJDHANI_EXPRESS"],
                only_active=False,
                limit=3,
                now_utc=now + timedelta(seconds=10),
            )
            reselected_nums = {r.train_number for r in due_again}
            for orig in due:
                self.assertNotIn(orig.train_number, reselected_nums)

    def test_fleet_summary_and_dry_run_apis(self) -> None:
        s_resp = self.client.get("/api/v1/network/fleet/summary")
        self.assertEqual(s_resp.status_code, 200)
        sdata = s_resp.json()["data"]
        self.assertFalse(sdata["fleet_ingestion_enabled"])
        self.assertTrue(sdata["dry_run"])
        self.assertEqual(sdata["cohorts"]["RAJDHANI_EXPRESS"], 48)
        self.assertEqual(sdata["active_cohort_trains"], 0)
        self.assertNotIn("LOKO_API_KEY", str(sdata))

        d_resp = self.client.post("/api/v1/network/fleet/dry-run")
        self.assertEqual(d_resp.status_code, 200)
        ddata = d_resp.json()["data"]
        self.assertTrue(ddata["dry_run"])
        self.assertEqual(ddata["external_requests_made"], 0)
        self.assertEqual(ddata["rajdhani_real_cohort"]["count"], 48)
        self.assertEqual(len(ddata["simulated_future_cohorts"]), 2)


if __name__ == "__main__":
    unittest.main()
