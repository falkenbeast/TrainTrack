from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from geoalchemy2.elements import WKTElement
from sqlalchemy import select
from sqlalchemy.orm import Session


BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import engine, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Journey, JourneyStop, Route, RouteStop, Station, Train, TrainPosition  # noqa: E402
from app.services.position_service import persist_estimated_position  # noqa: E402
from app.services.station_service import sync_station_location  # noqa: E402
from app.tracking.position_estimator import estimate_journey_position  # noqa: E402
from app.workers.train_updater import refresh_single_journey  # noqa: E402


class TestPositionEstimator(unittest.TestCase):
    """20-case test suite for estimated train position calculation."""

    def setUp(self):
        self.connection = engine.connect()
        self.outer_tx = self.connection.begin()
        self.db = Session(
            bind=self.connection,
            join_transaction_mode="create_savepoint",
        )

        def _override_get_db():
            yield self.db

        app.dependency_overrides[get_db] = _override_get_db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.db.close()
        self.outer_tx.rollback()
        self.connection.close()

    def _create_base_journey(
        self,
        train_num: str,
        *,
        journey_status: str = "RUNNING",
        with_coords: bool = True,
        with_route_geom: bool = False,
        repeated_visit: bool = False,
    ) -> tuple[Train, Journey, Station, Station]:
        train = Train(train_number=train_num, train_name=f"EXP {train_num}")
        s1 = Station(station_code=f"{train_num}A", station_name="ORIGIN")
        s2 = Station(station_code=f"{train_num}B", station_name="DEST")
        if with_coords:
            sync_station_location(s1, 22.0, 88.0)
            sync_station_location(s2, 24.0, 86.0)

        self.db.add_all([train, s1, s2])
        self.db.flush()

        route = Route(train_id=train.id, route_name="A - B")
        if with_route_geom and with_coords:
            # Curved intermediate waypoint (23.5, 87.5)
            route.route_geometry = WKTElement(
                "LINESTRING(88.0 22.0, 87.5 23.5, 86.0 24.0)",
                srid=4326,
            )
        self.db.add(route)
        self.db.flush()

        journey = Journey(
            train_id=train.id,
            route_id=route.id,
            journey_date=date(2026, 12, 23),
            journey_status=journey_status,
            current_distance_km=50,
            last_scraped_at=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc),
        )
        self.db.add(journey)
        self.db.flush()

        dep_at = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
        arr_at = datetime(2026, 12, 23, 13, 0, tzinfo=timezone.utc)

        stops = [
            JourneyStop(
                journey_id=journey.id,
                station_id=s1.id,
                raw_station_name="ORIGIN",
                raw_station_code=s1.station_code,
                stop_sequence=1,
                distance_km=0,
                actual_departure_at=dep_at,
                scheduled_departure_at=dep_at,
            ),
            JourneyStop(
                journey_id=journey.id,
                station_id=s2.id,
                raw_station_name="DEST",
                raw_station_code=s2.station_code,
                stop_sequence=2,
                distance_km=100,
                actual_arrival_at=arr_at,
                scheduled_arrival_at=arr_at,
            ),
        ]
        if repeated_visit:
            stops.append(
                JourneyStop(
                    journey_id=journey.id,
                    station_id=s1.id,
                    raw_station_name="ORIGIN",
                    raw_station_code=s1.station_code,
                    stop_sequence=3,
                    distance_km=200,
                    actual_arrival_at=datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc),
                )
            )
        self.db.add_all(stops)
        self.db.flush()
        return train, journey, s1, s2

    def _add_position(
        self,
        journey: Journey,
        *,
        status: str = "ESTIMATED_IN_TRANSIT",
        last_known_id: int | None = None,
        last_departed_id: int | None = None,
        upcoming_id: int | None = None,
        last_departed_at: datetime | None = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
        source_updated_at: datetime | None = datetime(2026, 12, 23, 12, 25, tzinfo=timezone.utc),
        lat: float | None = None,
        lon: float | None = None,
    ) -> TrainPosition:
        pos = TrainPosition(
            journey_id=journey.id,
            position_status=status,
            last_known_station_id=last_known_id,
            last_departed_station_id=last_departed_id,
            upcoming_station_id=upcoming_id,
            last_departed_at=last_departed_at,
            source_updated_at=source_updated_at,
            estimated_latitude=lat,
            estimated_longitude=lon,
            is_current=True,
        )
        self.db.add(pos)
        self.db.flush()
        return pos

    def test_01_valid_interpolation_and_api_endpoint(self):
        train, journey, s1, s2 = self._create_base_journey("99601")
        self._add_position(journey, last_departed_id=s1.id, upcoming_id=s2.id)
        now = datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc)

        est = estimate_journey_position(self.db, journey, now_utc=now)
        self.assertEqual(est["position_status"], "ESTIMATED_IN_TRANSIT")
        self.assertAlmostEqual(est["latitude"], 23.0, places=3)
        self.assertAlmostEqual(est["longitude"], 87.0, places=3)
        self.assertEqual(est["approximation_method"], "STATION_TO_STATION_APPROXIMATION")

        resp = self.client.get(f"/api/v1/trains/{train.train_number}/position")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["data"]["train_number"], "99601")

    def test_02_missing_station_coordinates(self):
        _, journey, s1, s2 = self._create_base_journey("99602", with_coords=False)
        self._add_position(journey, last_departed_id=s1.id, upcoming_id=s2.id)
        est = estimate_journey_position(
            self.db, journey, now_utc=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc)
        )
        self.assertEqual(est["position_status"], "POSITION_UNAVAILABLE")
        self.assertIsNone(est["latitude"])

    def test_03_missing_departure_timestamp(self):
        _, journey, s1, s2 = self._create_base_journey("99603")
        stop1 = self.db.execute(
            select(JourneyStop).where(JourneyStop.journey_id == journey.id, JourneyStop.stop_sequence == 1)
        ).scalar_one()
        stop1.actual_departure_at = None
        stop1.scheduled_departure_at = None
        self._add_position(journey, last_departed_id=s1.id, upcoming_id=s2.id, last_departed_at=None)
        est = estimate_journey_position(
            self.db, journey, now_utc=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc)
        )
        self.assertEqual(est["position_status"], "POSITION_UNAVAILABLE")
        self.assertEqual(est["approximation_method"], "MISSING_DEPARTURE_TIMESTAMP")

    def test_04_missing_upcoming_station(self):
        _, journey, _, s2 = self._create_base_journey("99604")
        # Departed from final stop with no subsequent stop in journey_stops
        self._add_position(journey, last_departed_id=s2.id, upcoming_id=None)
        est = estimate_journey_position(
            self.db, journey, now_utc=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc)
        )
        self.assertEqual(est["position_status"], "POSITION_UNAVAILABLE")
        self.assertEqual(est["approximation_method"], "MISSING_SEGMENT_STATIONS")

    def test_05_missing_distance_and_timing(self):
        _, journey, s1, s2 = self._create_base_journey("99605")
        stop2 = self.db.execute(
            select(JourneyStop).where(JourneyStop.journey_id == journey.id, JourneyStop.stop_sequence == 2)
        ).scalar_one()
        stop2.actual_arrival_at = None
        stop2.scheduled_arrival_at = None
        stop2.distance_km = None
        self._add_position(journey, last_departed_id=s1.id, upcoming_id=s2.id)
        est = estimate_journey_position(
            self.db, journey, now_utc=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc)
        )
        self.assertEqual(est["position_status"], "POSITION_UNAVAILABLE")

    def test_06_invalid_geographic_coordinates_rejected(self):
        from app.services.station_geolocation_service import validate_coordinates

        with self.assertRaises(ValueError):
            validate_coordinates(99.0, 200.0)

    def test_07_confirmed_station_position(self):
        _, journey, s1, _ = self._create_base_journey("99607")
        self._add_position(
            journey,
            status="CONFIRMED_AT_STATION",
            last_known_id=s1.id,
            last_departed_at=None,
        )
        est = estimate_journey_position(
            self.db, journey, now_utc=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc)
        )
        self.assertEqual(est["position_status"], "CONFIRMED_AT_STATION")
        self.assertEqual(est["latitude"], 22.0)

    def test_08_estimated_transit_confidence(self):
        _, journey, s1, s2 = self._create_base_journey("99608")
        self._add_position(journey, last_departed_id=s1.id, upcoming_id=s2.id)
        est = estimate_journey_position(
            self.db, journey, now_utc=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc)
        )
        self.assertEqual(est["position_status"], "ESTIMATED_IN_TRANSIT")
        self.assertGreaterEqual(est["confidence_score"], 0.75)
        self.assertEqual(est["confidence_level"], "HIGH")

    def test_09_stale_source_data(self):
        _, journey, s1, s2 = self._create_base_journey("99609")
        self._add_position(
            journey,
            last_departed_id=s1.id,
            upcoming_id=s2.id,
            source_updated_at=datetime(2026, 12, 23, 11, 0, tzinfo=timezone.utc),
        )
        est = estimate_journey_position(
            self.db, journey, now_utc=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc)
        )
        self.assertTrue(est["is_stale"])
        self.assertEqual(est["position_status"], "POSITION_STALE")
        self.assertLessEqual(est["confidence_score"], 0.35)

    def test_10_future_timestamps_handled_as_stale(self):
        _, journey, s1, s2 = self._create_base_journey("99610")
        self._add_position(
            journey,
            last_departed_id=s1.id,
            upcoming_id=s2.id,
            source_updated_at=datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc),
        )
        est = estimate_journey_position(
            self.db, journey, now_utc=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc)
        )
        self.assertEqual(est["position_status"], "POSITION_STALE")
        self.assertEqual(est["approximation_method"], "INVALID_FUTURE_TIMESTAMP")

    def test_11_completed_journey(self):
        _, journey, _, _ = self._create_base_journey("99611", journey_status="COMPLETED")
        est = estimate_journey_position(self.db, journey)
        self.assertEqual(est["position_status"], "CONFIRMED_AT_STATION")
        self.assertEqual(est["latitude"], 24.0)
        self.assertEqual(est["approximation_method"], "COMPLETED_AT_DESTINATION")

    def test_12_cancelled_journey(self):
        _, journey, _, _ = self._create_base_journey("99612", journey_status="CANCELLED")
        est = estimate_journey_position(self.db, journey)
        self.assertEqual(est["position_status"], "POSITION_UNAVAILABLE")
        self.assertEqual(est["approximation_method"], "CANCELLED")

    def test_13_train_not_yet_started(self):
        _, journey, _, _ = self._create_base_journey("99613", journey_status="YET_TO_START")
        est = estimate_journey_position(self.db, journey)
        self.assertEqual(est["position_status"], "POSITION_UNAVAILABLE")
        self.assertEqual(est["approximation_method"], "NOT_STARTED")

    def test_14_multi_day_journey_segment(self):
        _, journey, s1, s2 = self._create_base_journey("99614")
        stop2 = self.db.execute(
            select(JourneyStop).where(JourneyStop.journey_id == journey.id, JourneyStop.stop_sequence == 2)
        ).scalar_one()
        stop2.actual_arrival_at = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
        self._add_position(
            journey,
            last_departed_id=s1.id,
            upcoming_id=s2.id,
            source_updated_at=datetime(2026, 12, 24, 0, 0, tzinfo=timezone.utc),
        )
        est = estimate_journey_position(
            self.db, journey, now_utc=datetime(2026, 12, 24, 0, 0, tzinfo=timezone.utc)
        )
        self.assertEqual(est["position_status"], "ESTIMATED_IN_TRANSIT")
        self.assertAlmostEqual(est["segment_progress"], 0.5, places=2)

    def test_15_repeated_station_visits(self):
        _, journey, s1, s2 = self._create_base_journey("99615", repeated_visit=True)
        journey.current_distance_km = 150
        self._add_position(
            journey,
            last_departed_id=s1.id,
            upcoming_id=s2.id,
            source_updated_at=datetime(2026, 12, 23, 12, 25, tzinfo=timezone.utc),
        )
        # Disambiguates stop 1 vs stop 3 without failing
        est = estimate_journey_position(
            self.db, journey, now_utc=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc)
        )
        self.assertIsNotNone(est)

    def test_16_missing_route_geometry_uses_station_approximation(self):
        _, journey, s1, s2 = self._create_base_journey("99616", with_route_geom=False)
        self._add_position(journey, last_departed_id=s1.id, upcoming_id=s2.id)
        est = estimate_journey_position(
            self.db, journey, now_utc=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc)
        )
        self.assertEqual(est["approximation_method"], "STATION_TO_STATION_APPROXIMATION")

    def test_17_verified_route_geometry_usage(self):
        _, journey, s1, s2 = self._create_base_journey("99617", with_route_geom=True)
        self._add_position(journey, last_departed_id=s1.id, upcoming_id=s2.id)
        est = estimate_journey_position(
            self.db, journey, now_utc=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc)
        )
        self.assertEqual(est["approximation_method"], "ROUTE_GEOMETRY_INTERPOLATION")

    def test_18_duplicate_snapshot_prevention(self):
        _, journey, s1, s2 = self._create_base_journey("99618")
        self._add_position(journey, last_departed_id=s1.id, upcoming_id=s2.id)
        now = datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc)
        est = estimate_journey_position(self.db, journey, now_utc=now)
        p1 = persist_estimated_position(self.db, journey, est)
        p2 = persist_estimated_position(self.db, journey, est)
        self.assertEqual(p1.id, p2.id)

    def test_19_preservation_of_previous_valid_coordinates(self):
        _, journey, s1, s2 = self._create_base_journey("99619")
        self._add_position(
            journey,
            last_departed_id=s1.id,
            upcoming_id=s2.id,
            lat=23.1,
            lon=87.1,
        )
        # Simulated unavailable estimate (None coordinates) must not erase 23.1, 87.1
        est_missing = {
            "db_position_status": "STALE",
            "latitude": None,
            "longitude": None,
            "last_known_station_id": None,
            "last_departed_station_id": s1.id,
            "upcoming_station_id": s2.id,
            "last_departed_at": None,
            "source_updated_at": None,
            "confidence_score": 0.1,
            "calculated_at": datetime(2026, 12, 23, 12, 35, tzinfo=timezone.utc),
        }
        persisted = persist_estimated_position(self.db, journey, est_missing)
        self.assertEqual(persisted.estimated_latitude, 23.1)
        self.assertEqual(persisted.estimated_longitude, 87.1)

    def test_20_scheduler_integration_and_failure_isolation(self):
        from tests.test_scheduler import _mock_ntes_payload

        payload = _mock_ntes_payload(train_number="99620", journey_date="2026-12-23")
        with patch(
            "app.workers.train_updater.estimate_journey_position",
            side_effect=RuntimeError("estimator boom"),
        ):
            res = refresh_single_journey(
                "99620",
                date(2026, 12, 23),
                session_factory=lambda: Session(
                    bind=self.connection,
                    join_transaction_mode="create_savepoint",
                ),
                scraper_fn=lambda tn, jd: payload,
            )
        self.assertEqual(res["outcome"], "SUCCESS")

    def test_21_segment_distance_fallback_when_timing_inconsistent(self):
        _, journey, s1, s2 = self._create_base_journey("99621")
        stop2 = self.db.execute(
            select(JourneyStop).where(
                JourneyStop.journey_id == journey.id,
                JourneyStop.stop_sequence == 2,
            )
        ).scalar_one()
        # Upcoming actual_arrival_at earlier than departed_at (11:55 < 12:00)
        stop2.actual_arrival_at = datetime(2026, 12, 23, 11, 55, tzinfo=timezone.utc)
        stop2.scheduled_arrival_at = datetime(2026, 12, 23, 11, 50, tzinfo=timezone.utc)
        journey.current_distance_km = 50
        self._add_position(journey, last_departed_id=s1.id, upcoming_id=s2.id)

        est = estimate_journey_position(
            self.db,
            journey,
            now_utc=datetime(2026, 12, 23, 12, 25, tzinfo=timezone.utc),
        )
        self.assertEqual(est["position_status"], "ESTIMATED_IN_TRANSIT")
        self.assertEqual(est["approximation_method"], "SEGMENT_DISTANCE_APPROXIMATION")
        self.assertAlmostEqual(est["segment_progress"], 0.5, places=3)
        self.assertAlmostEqual(est["latitude"], 23.0, places=3)
        self.assertAlmostEqual(est["longitude"], 87.0, places=3)

    def test_22_13009_bqt_rng_regression(self):
        # Exact reproduction of 13009 BQT (189km, 18:20Z) -> RNG (194km, actual_arr 18:15Z)
        _, journey, s1, s2 = self._create_base_journey("99622")
        stop1 = self.db.execute(
            select(JourneyStop).where(
                JourneyStop.journey_id == journey.id,
                JourneyStop.stop_sequence == 1,
            )
        ).scalar_one()
        stop2 = self.db.execute(
            select(JourneyStop).where(
                JourneyStop.journey_id == journey.id,
                JourneyStop.stop_sequence == 2,
            )
        ).scalar_one()
        stop1.distance_km = 189
        stop1.actual_departure_at = None
        stop1.scheduled_departure_at = None
        stop2.distance_km = 194
        stop2.scheduled_arrival_at = datetime(2026, 12, 23, 18, 2, tzinfo=timezone.utc)
        stop2.actual_arrival_at = datetime(2026, 12, 23, 18, 15, tzinfo=timezone.utc)
        journey.current_distance_km = 189
        self._add_position(
            journey,
            last_departed_id=s1.id,
            upcoming_id=s2.id,
            last_departed_at=datetime(2026, 12, 23, 18, 20, tzinfo=timezone.utc),
            source_updated_at=datetime(2026, 12, 23, 18, 20, tzinfo=timezone.utc),
        )
        est = estimate_journey_position(
            self.db,
            journey,
            now_utc=datetime(2026, 12, 23, 18, 25, tzinfo=timezone.utc),
        )
        self.assertEqual(est["position_status"], "ESTIMATED_IN_TRANSIT")
        self.assertEqual(est["approximation_method"], "SEGMENT_DISTANCE_APPROXIMATION")
        self.assertAlmostEqual(est["segment_progress"], 0.0, places=3)
        self.assertIsNotNone(est["latitude"])
        self.assertIsNotNone(est["longitude"])

    def test_23_coordinate_resolution_fallback_and_missing_station_record(self):
        from app.models import RailwayInfrastructureFeature

        _, journey, s1, s2 = self._create_base_journey("99623")
        # Simulate missing coordinates on s1 (like MCDA before enrichment)
        s1.latitude = None
        s1.longitude = None
        s1.location = None
        s1.station_code = "TSTMCDA"
        s1.station_name = "TEST MCDA ANTU"
        self.db.add(
            RailwayInfrastructureFeature(
                source_name="test_osm",
                source_feature_id="node/9962301",
                feature_type="station",
                name="Antu",
                station_code="TSTMCDA",
                geometry="SRID=4326;POINT(81.897788 26.055162)",
                centroid_lat=26.055162,
                centroid_lon=81.897788,
            )
        )
        self.db.flush()
        self._add_position(journey, last_departed_id=s1.id, upcoming_id=s2.id)

        est = estimate_journey_position(
            self.db,
            journey,
            now_utc=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc),
        )
        self.assertEqual(est["position_status"], "ESTIMATED_IN_TRANSIT")
        self.assertEqual(
            est.get("coordinate_resolution_source", {}).get("departed"),
            "OSM_INFRA_CODE",
        )

        # Missing station record (unlinked upcoming stop)
        pos_row = self.db.execute(
            select(TrainPosition).where(
                TrainPosition.journey_id == journey.id,
                TrainPosition.is_current.is_(True),
            )
        ).scalar_one()
        pos_row.upcoming_station_id = None
        stop2 = self.db.execute(
            select(JourneyStop).where(
                JourneyStop.journey_id == journey.id,
                JourneyStop.stop_sequence == 2,
            )
        ).scalar_one()
        stop2.station = None
        stop2.station_id = None
        self.db.flush()
        est_missing = estimate_journey_position(
            self.db,
            journey,
            now_utc=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc),
        )
        self.assertEqual(est_missing["approximation_method"], "MISSING_STATION_RECORD")

    def test_24_13009_mrq_halt_ribp_gmo_and_distance_evidence_distinction(self):
        from app.services.journey_stop_service import audit_active_journeys

        _, journey, s_mrq, s_gmo = self._create_base_journey("99624")
        s_ribp = Station(station_code="TSTRIBP", station_name="RAMAKUNDA IBP (HALT)")
        s_halt = Station(station_code="TSTHALT", station_name="RAMAKUNDA IBP")
        self.db.add_all([s_ribp, s_halt])
        self.db.flush()

        # Re-sequence: 1=MRQ (289km), 2=RIBP (294km, non-stopping, no coords), 3=GMO (299km, stopping, with coords)
        stop1 = self.db.execute(
            select(JourneyStop).where(JourneyStop.journey_id == journey.id, JourneyStop.stop_sequence == 1)
        ).scalar_one()
        stop1.distance_km = 289
        stop1.is_stopping = False

        stop2_orig = self.db.execute(
            select(JourneyStop).where(JourneyStop.journey_id == journey.id, JourneyStop.stop_sequence == 2)
        ).scalar_one()
        stop2_orig.stop_sequence = 3
        stop2_orig.distance_km = 299
        stop2_orig.is_stopping = True

        stop_ribp = JourneyStop(
            journey_id=journey.id,
            station_id=s_ribp.id,
            raw_station_name="RAMAKUNDA IBP (HALT)",
            raw_station_code="TSTRIBP",
            stop_sequence=2,
            distance_km=294,
            is_stopping=False,
        )
        self.db.add(stop_ribp)
        journey.current_distance_km = 289
        self.db.flush()

        # TrainPosition has upcoming_station_id pointing to s_halt (not in JourneyStop)
        self._add_position(
            journey,
            last_departed_id=s_mrq.id,
            upcoming_id=s_halt.id,
            last_departed_at=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
            source_updated_at=datetime(2026, 12, 23, 12, 25, tzinfo=timezone.utc),
        )
        est = estimate_journey_position(
            self.db,
            journey,
            now_utc=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc),
        )
        self.assertEqual(est["position_status"], "ESTIMATED_IN_TRANSIT")
        self.assertEqual(est["upcoming_station_id"], s_gmo.id)
        self.assertEqual(
            est.get("segment_resolution", {}).get("upcoming_resolution_source"),
            "NAME_RECONCILED_FALLBACK",
        )
        self.assertEqual(
            len(est.get("segment_resolution", {}).get("skipped_unmapped_passing_stops", [])),
            1,
        )

        # Distinguish INSUFFICIENT_DISTANCE_EVIDENCE when timing and segment distance are missing
        stop2_orig.actual_arrival_at = None
        stop2_orig.scheduled_arrival_at = None
        stop2_orig.distance_km = None
        self.db.flush()
        est_dist = estimate_journey_position(
            self.db,
            journey,
            now_utc=datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc),
        )
        self.assertEqual(est_dist["position_status"], "POSITION_UNAVAILABLE")
        self.assertEqual(est_dist["approximation_method"], "INSUFFICIENT_DISTANCE_EVIDENCE")

        audit = audit_active_journeys(self.db)
        self.assertIn("active_journeys_checked", audit)
        self.assertIn("missing_next_stop_relationships_count", audit)

    def test_25_incomplete_older_scrape_protection_recovery_and_arrived_at_parsing(self):
        from bs4 import BeautifulSoup
        from app.scrapers.ntes_scraper import extract_current_position, get_date_panel_id
        from app.services.position_service import record_ntes_position

        # 1. Verify NTES HTML parser extracts "Arrived at <NAME>(<CODE>) at HH:MM DD-Mon"
        panel_id = get_date_panel_id("2026-12-23")
        sample_html = f"""
        <div id="{panel_id}">
          <div>Last Updates On 24-Dec-2026 02:11</div>
          <div><b>Arrived at AISHBAGH(ASH) at 02:06 24-Dec (On Time)</b></div>
          <div>53%</div>
        </div>
        """
        cur_pos = extract_current_position(BeautifulSoup(sample_html, "html.parser"), "2026-12-23")
        self.assertIsNotNone(cur_pos)
        self.assertEqual(cur_pos["station_code"], "ASH")
        self.assertEqual(cur_pos["position_type"], "ARRIVED_AT_STATION")
        self.assertEqual(cur_pos["updated_at"], "24-Dec-2026 02:11")

        # 2. Verify record_ntes_position protects against older & incomplete scrapes
        _, journey, s1, s2 = self._create_base_journey("99625")
        st_map = {s1.station_code: s1, s2.station_code: s2}

        newer_dt = datetime(2026, 12, 23, 12, 30, tzinfo=timezone.utc)
        older_dt = datetime(2026, 12, 23, 12, 10, tzinfo=timezone.utc)

        p1 = record_ntes_position(
            self.db,
            journey,
            {
                "journey_status": "RUNNING",
                "retrieved_at": newer_dt,
                "current_position": {
                    "station_code": s1.station_code,
                    "station_name": s1.station_name,
                    "position_type": "ARRIVED_AT_STATION",
                    "last_departed_at": newer_dt,
                    "source_updated_at": newer_dt,
                },
                "upcoming_station": {"station_code": s2.station_code, "station_name": s2.station_name},
                "stations": [],
            },
            st_map,
        )
        self.assertIsNotNone(p1)
        self.assertEqual(p1.position_status, "CONFIRMED_AT_STATION")

        # Older observation must NOT replace newer observation
        p_older = record_ntes_position(
            self.db,
            journey,
            {
                "journey_status": "RUNNING",
                "retrieved_at": newer_dt,
                "current_position": {
                    "station_code": s2.station_code,
                    "station_name": s2.station_name,
                    "position_type": "DEPARTED_FROM_STATION",
                    "last_departed_at": older_dt,
                    "source_updated_at": older_dt,
                },
                "upcoming_station": None,
                "stations": [],
            },
            st_map,
        )
        self.assertEqual(p_older.id, p1.id)

        # Incomplete RUNNING scrape (current_position=None) must NOT erase existing valid position
        p_incomplete = record_ntes_position(
            self.db,
            journey,
            {
                "journey_status": "RUNNING",
                "retrieved_at": newer_dt,
                "current_position": None,
                "upcoming_station": None,
                "stations": [],
            },
            st_map,
        )
        self.assertIsNone(p_incomplete)

        # Position estimator recovers from earlier valid position as POSITION_STALE if current row is incomplete
        p_bad = TrainPosition(
            journey_id=journey.id,
            position_status="ESTIMATED_IN_TRANSIT",
            is_current=True,
            source_updated_at=newer_dt,
            estimated_at=newer_dt,
        )
        p1.is_current = False
        self.db.add(p_bad)
        self.db.flush()

        est_rec = estimate_journey_position(
            self.db,
            journey,
            now_utc=datetime(2026, 12, 23, 12, 35, tzinfo=timezone.utc),
        )
        self.assertEqual(est_rec["position_status"], "POSITION_STALE")
        self.assertTrue(est_rec["is_stale"])
        self.assertLessEqual(est_rec["confidence_score"], 0.35)

        # 3. RUNNING journey with progress_percentage and zero TrainPosition rows -> SOURCE_DATA_INCOMPLETE
        _, j_empty, _, _ = self._create_base_journey("99626")
        j_empty.progress_percentage = 53
        self.db.flush()
        est_empty = estimate_journey_position(self.db, j_empty)
        self.assertEqual(est_empty["position_status"], "POSITION_UNAVAILABLE")
        self.assertEqual(est_empty["approximation_method"], "SOURCE_DATA_INCOMPLETE")


if __name__ == "__main__":
    unittest.main()
