"""Stage 22.2.2 — Vande Bharat Timetable Enrichment & Tracking Readiness tests."""
from __future__ import annotations

from datetime import datetime, timezone
import unittest

from sqlalchemy import func, select

from app.config import settings
from app.core.database import SessionLocal
from app.models.journey import Journey, JourneyStop
from app.models.station import Station
from app.models.train import Train
from app.models.train_catalogue import TrainCatalogue, TrainCatalogueStop
from app.models.train_position import TrainPosition
from app.services.vande_bharat_service import (
    CONFLICT_RESOLUTION_NOTES,
    enrich_vande_bharat_timetables,
    inspect_ntes_readiness,
)
from app.tracking.position_estimator import estimate_journey_position


class Stage2222VandeBharatEnrichmentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = SessionLocal()

    def tearDown(self) -> None:
        self.db.rollback()
        self.db.close()

    def test_enrichment_is_idempotent_and_preserves_conflicts(self) -> None:
        res = enrich_vande_bharat_timetables(self.db)
        self.assertEqual(res["enriched_trains_count"], 26)
        self.assertEqual(res["stops_inserted"], 0)
        self.assertEqual(res["missing_coord_stations_count"], 0)

        # No duplicate (train_number, sequence) rows
        dups = self.db.execute(
            select(TrainCatalogueStop.train_number, TrainCatalogueStop.sequence)
            .group_by(TrainCatalogueStop.train_number, TrainCatalogueStop.sequence)
            .having(func.count(TrainCatalogueStop.id) > 1)
        ).all()
        self.assertEqual(dups, [])

        # All 4 conflicts preserved untouched with indian_railway_data_mit
        for cnum in ("22447", "12461", "12462", "22926"):
            self.assertIn(cnum, CONFLICT_RESOLUTION_NOTES)
            cat = self.db.execute(
                select(TrainCatalogue).where(TrainCatalogue.train_number == cnum)
            ).scalar_one()
            self.assertEqual(cat.source_name, "indian_railway_data_mit")

    def test_readiness_and_governance_guards(self) -> None:
        readiness = inspect_ntes_readiness(self.db)
        self.assertEqual(readiness["individual_ntes_interval_seconds"], 480)
        self.assertFalse(readiness["bulk_fleet_ingestion_enabled"])
        self.assertFalse(readiness["bulk_ntes_authorized"])

        vb = readiness["vande_bharat_readiness"]
        self.assertEqual(vb["official_services_total"], 164)
        self.assertEqual(vb["catalogue_ready_count"], 164)
        self.assertEqual(vb["verified_timetable_ready_count"], 26)
        self.assertEqual(vb["full_station_coord_ready_count"], 24)
        self.assertEqual(vb["conflicts_flagged_count"], 4)
        self.assertEqual(vb["active_vande_bharat_cohorts"], 0)

    def _build_synthetic_journey(
        self,
        train_number: str,
        train_name: str,
        stops_spec: list[tuple[int, str, str, datetime | None, datetime | None, bool]],
        *,
        last_scraped_at: datetime,
    ) -> Journey:
        train = Train(
            train_number=train_number,
            train_name=train_name,
            train_type="VB",
            is_active=True,
        )
        self.db.add(train)
        self.db.flush()

        journey = Journey(
            train_id=train.id,
            journey_date=datetime(2026, 12, 24, tzinfo=timezone.utc).date(),
            journey_status="RUNNING",
            overall_delay_minutes=0,
            last_scraped_at=last_scraped_at,
        )
        self.db.add(journey)
        self.db.flush()

        dep_stn_id = None
        dep_at = None
        up_stn_id = None
        for seq, code, name, arr_dt, dep_dt, has_departed in stops_spec:
            stn = self.db.execute(
                select(Station).where(Station.station_code == code)
            ).scalar_one_or_none()
            stn_id = stn.id if stn else None
            if has_departed:
                dep_stn_id = stn_id
                dep_at = dep_dt or arr_dt
            elif up_stn_id is None:
                up_stn_id = stn_id
            self.db.add(
                JourneyStop(
                    journey_id=journey.id,
                    station_id=stn_id,
                    stop_sequence=seq,
                    raw_station_code=code,
                    raw_station_name=name,
                    scheduled_arrival_at=arr_dt,
                    scheduled_departure_at=dep_dt,
                    actual_arrival_at=arr_dt if has_departed and arr_dt else None,
                    actual_departure_at=dep_dt if has_departed and dep_dt else None,
                )
            )
        self.db.add(
            TrainPosition(
                journey_id=journey.id,
                position_status="ESTIMATED_IN_TRANSIT",
                last_departed_station_id=dep_stn_id,
                upcoming_station_id=up_stn_id,
                last_departed_at=dep_at,
                source_updated_at=last_scraped_at,
                estimated_at=last_scraped_at,
                is_current=True,
            )
        )
        self.db.flush()
        return journey

    def test_position_estimator_chair_car_in_transit(self) -> None:
        # Train 22435 Varanasi (BSB) -> Prayagraj (PRYJ) -> Kanpur (CNB) -> New Delhi (NDLS)
        now = datetime(2026, 12, 24, 12, 1, tzinfo=timezone.utc)
        j = self._build_synthetic_journey(
            "99435",
            "TEST VANDE BHARAT CHAIR CAR",
            [
                (1, "BSB", "VARANASI", None, datetime(2026, 12, 24, 9, 30, tzinfo=timezone.utc), True),
                (2, "PRYJ", "PRAYAGRAJ JN", datetime(2026, 12, 24, 11, 0, tzinfo=timezone.utc), datetime(2026, 12, 24, 11, 2, tzinfo=timezone.utc), True),
                (3, "CNB", "KANPUR CENTRAL", datetime(2026, 12, 24, 13, 0, tzinfo=timezone.utc), datetime(2026, 12, 24, 13, 2, tzinfo=timezone.utc), False),
                (4, "NDLS", "NEW DELHI", datetime(2026, 12, 24, 17, 30, tzinfo=timezone.utc), None, False),
            ],
            last_scraped_at=now,
        )
        res = estimate_journey_position(self.db, j, now_utc=now)
        self.assertEqual(res["position_status"], "ESTIMATED_IN_TRANSIT")
        self.assertIsNotNone(res["latitude"])
        self.assertIsNotNone(res["longitude"])
        self.assertEqual(res["last_departed_station"]["station_code"], "PRYJ")
        self.assertEqual(res["upcoming_station"]["station_code"], "CNB")

    def test_position_estimator_overnight_sleeper_27575(self) -> None:
        # Overnight Day 1 -> Day 2 crossing midnight: MLDT (23:00 IST) -> AUB (00:58 IST)
        now = datetime(2026, 12, 24, 18, 30, tzinfo=timezone.utc)
        j = self._build_synthetic_journey(
            "99575",
            "TEST HOWRAH KAMAKHYA VB SLEEPER",
            [
                (1, "HWH", "HOWRAH JN", None, datetime(2026, 12, 24, 12, 50, tzinfo=timezone.utc), True),
                (7, "MLDT", "MALDA TOWN", datetime(2026, 12, 24, 17, 20, tzinfo=timezone.utc), datetime(2026, 12, 24, 17, 30, tzinfo=timezone.utc), True),
                (8, "AUB", "ALUABARI ROAD", datetime(2026, 12, 24, 19, 28, tzinfo=timezone.utc), datetime(2026, 12, 24, 19, 30, tzinfo=timezone.utc), False),
                (15, "KYQ", "KAMAKHYA", datetime(2026, 12, 25, 2, 50, tzinfo=timezone.utc), None, False),
            ],
            last_scraped_at=now,
        )
        res = estimate_journey_position(self.db, j, now_utc=now)
        self.assertEqual(res["position_status"], "ESTIMATED_IN_TRANSIT")
        self.assertIsNotNone(res["latitude"])
        self.assertIsNotNone(res["longitude"])
        self.assertEqual(res["last_departed_station"]["station_code"], "MLDT")
        self.assertEqual(res["upcoming_station"]["station_code"], "AUB")

    def test_position_estimator_incomplete_station_coords_graceful(self) -> None:
        # Next station has no Station record/coordinates -> never fabricate coords
        now = datetime(2026, 12, 24, 4, 0, tzinfo=timezone.utc)
        j = self._build_synthetic_journey(
            "99309",
            "TEST INCOMPLETE STATION COORDS",
            [
                (1, "HWH", "HOWRAH JN", None, datetime(2026, 12, 24, 2, 15, tzinfo=timezone.utc), True),
                (2, "UNM_5", "Nonihat Bhaturia", datetime(2026, 12, 24, 5, 55, tzinfo=timezone.utc), datetime(2026, 12, 24, 5, 57, tzinfo=timezone.utc), False),
            ],
            last_scraped_at=now,
        )
        res = estimate_journey_position(self.db, j, now_utc=now)
        self.assertEqual(res["position_status"], "POSITION_UNAVAILABLE")
        self.assertIsNone(res["latitude"])
        self.assertIsNone(res["longitude"])

    def test_position_estimator_repeated_station_visit(self) -> None:
        # Journey visits PRYJ at seq 2 (departed) and later at seq 4 (upcoming)
        now = datetime(2026, 12, 24, 8, 30, tzinfo=timezone.utc)
        j = self._build_synthetic_journey(
            "99001",
            "TEST REPEATED STATION VISIT",
            [
                (1, "BSB", "VARANASI", None, datetime(2026, 12, 24, 6, 0, tzinfo=timezone.utc), True),
                (2, "PRYJ", "PRAYAGRAJ JN", datetime(2026, 12, 24, 7, 30, tzinfo=timezone.utc), datetime(2026, 12, 24, 7, 35, tzinfo=timezone.utc), True),
                (3, "CNB", "KANPUR CENTRAL", datetime(2026, 12, 24, 9, 30, tzinfo=timezone.utc), datetime(2026, 12, 24, 9, 35, tzinfo=timezone.utc), False),
                (4, "PRYJ", "PRAYAGRAJ JN", datetime(2026, 12, 24, 11, 30, tzinfo=timezone.utc), None, False),
            ],
            last_scraped_at=now,
        )
        res = estimate_journey_position(self.db, j, now_utc=now)
        self.assertEqual(res["position_status"], "ESTIMATED_IN_TRANSIT")
        self.assertEqual(res["last_departed_station"]["station_code"], "PRYJ")
        self.assertEqual(res["upcoming_station"]["station_code"], "CNB")


if __name__ == "__main__":
    unittest.main()
