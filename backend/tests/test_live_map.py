from datetime import date, datetime, timedelta, timezone
import unittest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.core.database import SessionLocal
from app.main import app
from app.models.live_map import (
    LivePositionObservation,
    LiveTrainPosition,
    TrainCohortRegistry,
)
from app.services.live_map_service import (
    VALID_COHORT_GROUPS,
    classify_catalogue_cohort,
    classify_freshness,
    evaluate_journey_eligibility,
    is_valid_india_coordinate,
    upsert_live_position_observation,
)


class TestStage221LiveMapFoundation(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def tearDown(self) -> None:
        with SessionLocal() as db:
            db.execute(
                delete(LiveTrainPosition).where(
                    LiveTrainPosition.train_number.like("99%")
                )
            )
            db.execute(
                delete(LivePositionObservation).where(
                    LivePositionObservation.train_number.like("99%")
                )
            )
            db.commit()

    def test_freshness_classification_and_unknown(self) -> None:
        now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(classify_freshness(None, now_utc=now), "UNKNOWN")
        self.assertEqual(
            classify_freshness(now - timedelta(minutes=5), now_utc=now), "FRESH"
        )
        self.assertEqual(
            classify_freshness(now - timedelta(minutes=15), now_utc=now), "FRESH"
        )
        self.assertEqual(
            classify_freshness(now - timedelta(minutes=20), now_utc=now), "AGING"
        )
        self.assertEqual(
            classify_freshness(now - timedelta(minutes=30), now_utc=now), "AGING"
        )
        self.assertEqual(
            classify_freshness(now - timedelta(minutes=45), now_utc=now), "STALE"
        )

    def test_coordinate_validation(self) -> None:
        self.assertTrue(is_valid_india_coordinate(28.64, 77.22))
        self.assertFalse(is_valid_india_coordinate(0.0, 0.0))
        self.assertFalse(is_valid_india_coordinate(None, 77.22))
        self.assertFalse(is_valid_india_coordinate(float("nan"), 77.22))
        self.assertFalse(is_valid_india_coordinate(51.5, -0.12))  # Outside India

    def test_upsert_dedup_and_stale_preservation(self) -> None:
        now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
        t_obs = now - timedelta(minutes=10)
        t_older = now - timedelta(minutes=40)
        jd = date(2026, 12, 24)

        with SessionLocal() as db:
            with self.assertRaises(ValueError):
                upsert_live_position_observation(
                    db,
                    train_number="99881",
                    journey_date=jd,
                    latitude=0.0,
                    longitude=0.0,
                    source_identifier="TEST",
                    calculation_method="TEST",
                )

            r1 = upsert_live_position_observation(
                db,
                train_number="99881",
                journey_date=jd,
                latitude=28.6423,
                longitude=77.2200,
                observation_timestamp=t_obs,
                source_identifier="TEST_SRC",
                calculation_method="TEST_M",
                train_name="Test Express",
                train_category="Raj",
                now_utc=now,
            )
            self.assertEqual(r1["action"], "inserted")
            self.assertTrue(r1["observation_appended"])
            self.assertEqual(r1["live_position"].freshness_status, "FRESH")

            # Duplicate observation (same ts, coords, source) -> no duplicate observation row
            r2 = upsert_live_position_observation(
                db,
                train_number="99881",
                journey_date=jd,
                latitude=28.6423,
                longitude=77.2200,
                observation_timestamp=t_obs,
                source_identifier="TEST_SRC",
                calculation_method="TEST_M",
                now_utc=now,
            )
            self.assertFalse(r2["observation_appended"])

            # Older observation must NOT overwrite newer observation
            r3 = upsert_live_position_observation(
                db,
                train_number="99881",
                journey_date=jd,
                latitude=25.0,
                longitude=80.0,
                observation_timestamp=t_older,
                source_identifier="TEST_SRC",
                calculation_method="TEST_M",
                now_utc=now,
            )
            self.assertEqual(r3["action"], "preserved_newer")
            self.assertAlmostEqual(r3["live_position"].latitude, 28.6423, places=4)
            db.commit()

    def test_live_trains_api_bbox_category_and_summary(self) -> None:
        resp = self.client.get("/api/v1/network/live-trains")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["success"])
        data = body["data"]
        self.assertGreaterEqual(data["total"], 1)
        self.assertIn("summary", data)

        # Bbox filter covering Delhi area
        bbox_resp = self.client.get(
            "/api/v1/network/live-trains",
            params={"min_lon": 68.0, "min_lat": 6.0, "max_lon": 97.0, "max_lat": 37.0},
        )
        self.assertEqual(bbox_resp.status_code, 200)

        # Invalid bbox -> 422
        bad_bbox = self.client.get(
            "/api/v1/network/live-trains",
            params={"min_lon": 90.0, "min_lat": 20.0, "max_lon": 80.0, "max_lat": 25.0},
        )
        self.assertEqual(bad_bbox.status_code, 422)

        # Category filter
        cat_resp = self.client.get(
            "/api/v1/network/live-trains", params={"category": "Exp"}
        )
        self.assertEqual(cat_resp.status_code, 200)
        for item in cat_resp.json()["data"]["items"]:
            self.assertEqual(item["train_category"].lower(), "exp")

        # Summary endpoint
        sum_resp = self.client.get("/api/v1/network/live-trains/summary")
        self.assertEqual(sum_resp.status_code, 200)
        sdata = sum_resp.json()["data"]
        self.assertEqual(
            sdata["fresh"] + sdata["aging"] + sdata["stale"] + sdata["unknown"],
            sdata["eligible_running_positions"],
        )
        self.assertIn("ineligible_journey_positions", sdata)
        self.assertIn("unavailable_positions", sdata)

    def test_running_eligibility_and_completed_excluded(self) -> None:
        self.assertEqual(
            evaluate_journey_eligibility("COMPLETED", "COMPLETED"),
            (False, "INELIGIBLE_COMPLETED"),
        )
        self.assertEqual(
            evaluate_journey_eligibility("YET_TO_START", "YET_TO_START"),
            (False, "INELIGIBLE_YET_TO_START"),
        )
        self.assertEqual(
            evaluate_journey_eligibility("RUNNING", "ESTIMATED_IN_TRANSIT"),
            (True, "ELIGIBLE_RUNNING"),
        )
        self.assertEqual(
            evaluate_journey_eligibility("RUNNING", "CONFIRMED_AT_STATION"),
            (True, "ELIGIBLE_RUNNING"),
        )
        self.assertEqual(
            evaluate_journey_eligibility("RUNNING", "POSITION_UNAVAILABLE"),
            (False, "UNAVAILABLE_NO_COORDS"),
        )

        # Ineligible rows must not be returned by /api/v1/network/live-trains
        with SessionLocal() as db:
            upsert_live_position_observation(
                db,
                train_number="99882",
                journey_date=date(2026, 12, 24),
                latitude=28.64,
                longitude=77.22,
                observation_timestamp=datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc),
                source_identifier="TEST_SRC",
                calculation_method="TEST_M",
                is_eligible=False,
                eligibility_reason="INELIGIBLE_COMPLETED",
            )
            db.commit()
        resp = self.client.get("/api/v1/network/live-trains")
        returned_nums = [x["train_number"] for x in resp.json()["data"]["items"]]
        self.assertNotIn("99882", returned_nums)

    def test_cohort_registry_inactive_and_classification(self) -> None:
        self.assertEqual(
            classify_catalogue_cohort("Raj"),
            ("RAJDHANI_EXPRESS", ["RAJDHANI_EXPRESS"], 10),
        )
        self.assertEqual(
            classify_catalogue_cohort("VB"),
            ("VANDE_BHARAT", ["VANDE_BHARAT", "VANDE_BHARAT_EXPRESS"], 20),
        )
        self.assertIn("TOP_100", VALID_COHORT_GROUPS)
        self.assertIn("TOP_500", VALID_COHORT_GROUPS)

        with SessionLocal() as db:
            total = db.query(TrainCohortRegistry).count()
            active = (
                db.query(TrainCohortRegistry)
                .filter(TrainCohortRegistry.is_active.is_(True))
                .count()
            )
            raj_count = (
                db.query(TrainCohortRegistry)
                .filter(TrainCohortRegistry.cohort_group == "RAJDHANI_EXPRESS")
                .count()
            )
        self.assertGreater(total, 0)
        self.assertEqual(active, 0)
        self.assertEqual(raj_count, 48)


if __name__ == "__main__":
    unittest.main()
