from datetime import date, datetime, timedelta, timezone
import unittest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core.database import SessionLocal
from app.main import app
from app.models.live_map import (
    LivePositionObservation,
    LiveTrainPosition,
    TrainCohortRegistry,
)
from app.models.train_catalogue import TrainCatalogue
from app.services.live_map_service import upsert_live_position_observation
from app.services.vande_bharat_service import (
    load_official_vande_bharat_master,
    reconcile_vande_bharat_catalogue_and_cohorts,
)


class TestStage2221VandeBharat(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def tearDown(self) -> None:
        with SessionLocal() as db:
            db.execute(
                delete(LiveTrainPosition).where(
                    LiveTrainPosition.train_number == "992436"
                )
            )
            db.execute(
                delete(LivePositionObservation).where(
                    LivePositionObservation.train_number == "992436"
                )
            )
            db.commit()

    def test_official_master_list_counts_and_uniqueness(self) -> None:
        master = load_official_vande_bharat_master()
        self.assertEqual(
            master["source_url"],
            "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2288381",
        )
        services = master["services"]
        self.assertEqual(len(services), 164)
        nums = [s["train_number"] for s in services]
        self.assertEqual(len(set(nums)), 164)
        cc = [s for s in services if s["variant"] == "CHAIR_CAR"]
        sl = [s for s in services if s["variant"] == "SLEEPER"]
        self.assertEqual(len(cc), 162)
        self.assertEqual(len(sl), 2)
        self.assertEqual({s["train_number"] for s in sl}, {"27575", "27576"})

    def test_catalogue_and_cohort_reconciliation_idempotent(self) -> None:
        with SessionLocal() as db:
            rec = reconcile_vande_bharat_catalogue_and_cohorts(db)
            self.assertEqual(rec["total_official_services"], 164)
            self.assertEqual(len(rec["conflicting_legacy_entries"]), 4)
            self.assertFalse(rec["bulk_polling_active"])

            vb_cat_count = (
                db.query(TrainCatalogue)
                .filter(
                    TrainCatalogue.source_name == "PIB_RAILWAY_MINISTRY_PRID_2288381"
                )
                .count()
            )
            self.assertEqual(vb_cat_count, 160)

            vb_cohort_rows = (
                db.query(TrainCohortRegistry)
                .filter(TrainCohortRegistry.cohort_group == "VANDE_BHARAT")
                .all()
            )
            self.assertEqual(len(vb_cohort_rows), 160)
            self.assertTrue(all(r.is_active is False for r in vb_cohort_rows))

    def test_ntes_readiness_and_dry_run_queue_apis(self) -> None:
        r_ready = self.client.get("/api/v1/network/fleet/vande-bharat/readiness")
        self.assertEqual(r_ready.status_code, 200)
        rdata = r_ready.json()["data"]
        self.assertTrue(rdata["individual_ntes_scheduler_enabled"])
        self.assertEqual(rdata["individual_ntes_interval_seconds"], 480)
        self.assertFalse(rdata["bulk_fleet_ingestion_enabled"])
        self.assertFalse(rdata["bulk_ntes_authorized"])

        r_queue = self.client.post(
            "/api/v1/network/fleet/vande-bharat/dry-run-queue",
            params={"limit": 15, "interval_seconds": 5},
        )
        self.assertEqual(r_queue.status_code, 200)
        qdata = r_queue.json()["data"]
        self.assertEqual(qdata["queue_state"], "DRY_RUN_READY")
        self.assertEqual(qdata["external_requests_made"], 0)
        self.assertFalse(qdata["live_ntes_worker_enabled"])
        self.assertEqual(qdata["processed"], 15)
        self.assertEqual(qdata["total_vande_bharat_cohort"], 160)

        r_paused = self.client.post(
            "/api/v1/network/fleet/vande-bharat/dry-run-queue",
            params={"pause": True},
        )
        self.assertEqual(r_paused.status_code, 200)
        self.assertEqual(r_paused.json()["data"]["queue_state"], "PAUSED")

    def test_live_map_compatibility_for_eligible_vande_bharat(self) -> None:
        now = datetime.now(timezone.utc)
        with SessionLocal() as db:
            upsert_live_position_observation(
                db,
                train_number="992436",
                journey_date=date(2026, 12, 24),
                latitude=25.3176,
                longitude=82.9739,
                observation_timestamp=now - timedelta(minutes=4),
                source_identifier="TEST_VB",
                calculation_method="TEST_M",
                train_name="Varanasi - New Delhi Vande Bharat Express",
                train_category="VB",
                matched_to_catalogue=True,
                is_estimated=True,
                is_eligible=True,
                now_utc=now,
            )
            db.commit()

        resp = self.client.get("/api/v1/network/live-trains", params={"category": "VB"})
        self.assertEqual(resp.status_code, 200)
        items = resp.json()["data"]["items"]
        matched = [x for x in items if x["train_number"] == "992436"]
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0]["freshness_status"], "FRESH")
        self.assertTrue(matched[0]["is_estimated"])


if __name__ == "__main__":
    unittest.main()
