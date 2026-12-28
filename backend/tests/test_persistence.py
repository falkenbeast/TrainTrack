from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session


BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import engine  # noqa: E402
from app.models import (  # noqa: E402
    Journey,
    JourneyStop,
    Route,
    RouteStop,
    Station,
    Train,
    TrainPosition,
)
from app.services.ntes_ingestion_service import ingest_ntes_payload  # noqa: E402
from app.services.station_service import resolve_or_upsert_station  # noqa: E402
from app.services.train_service import upsert_train  # noqa: E402


def _sample_ntes_payload(
    *,
    train_number: str = "99101",
    train_name: str = "TEST EXPRESS",
    journey_date: str = "2026-12-31",
    journey_status: str = "RUNNING",
    progress_percentage: int | None = 50,
    delay_str: str | None = "15 Min",
    delay_minutes: int | None = 15,
    include_missing_code_stop: bool = True,
    repeat_station: bool = False,
) -> dict:
    stations = [
        {
            "station_name": "HOWRAH JN",
            "station_code": "HWH_T",
            "platform": "9",
            "distance_km": 0,
            "is_stopping": True,
            "is_non_stopping": False,
            "arrival": None,
            "departure": {
                "scheduled": {"time": "22:00", "date": "31-Dec", "is_dynamic": False},
                "actual": {"time": "22:00", "date": "31-Dec", "is_dynamic": False},
                "delay": "On Time",
                "delay_minutes": 0,
            },
        },
    ]
    if include_missing_code_stop:
        stations.append(
            {
                "station_name": "UNMAPPED HALT",
                "station_code": None,
                "platform": None,
                "distance_km": 50,
                "is_stopping": False,
                "is_non_stopping": True,
                "arrival": None,
                "departure": None,
            }
        )
    stations.append(
        {
            "station_name": "NEW DELHI",
            "station_code": "NDLS_T",
            "platform": "16",
            "distance_km": 1447,
            "is_stopping": True,
            "is_non_stopping": False,
            "arrival": {
                "scheduled": {"time": "10:00", "date": "01-Jan", "is_dynamic": False},
                "actual": (
                    {"time": "10:15", "date": "01-Jan", "is_dynamic": True}
                    if delay_minutes is not None
                    else None
                ),
                "delay": delay_str,
                "delay_minutes": delay_minutes,
            },
            "departure": None,
        }
    )
    if repeat_station:
        stations.append(
            {
                "station_name": "HOWRAH JN",
                "station_code": "HWH_T",
                "platform": "9",
                "distance_km": 2894,
                "is_stopping": True,
                "is_non_stopping": False,
                "arrival": None,
                "departure": None,
            }
        )

    return {
        "train_number": train_number,
        "train_name": train_name,
        "journey_date": journey_date,
        "journey_status": journey_status,
        "route": "HWH_T - NDLS_T",
        "progress_percentage": progress_percentage,
        "total_distance_km": 1447,
        "current_distance_km": 700,
        "source_website": "https://enquiry.indianrail.gov.in/mntes/",
        "retrieved_at": "2026-12-31T23:45:00+05:30",
        "current_position": {
            "station_name": "HOWRAH JN",
            "station_code": "HWH_T",
            "departure_time": "22:00",
            "departure_date": "31-Dec-2026",
            "updated_at": "31-Dec-2026 23:40",
        },
        "upcoming_station": {
            "station_name": "NEW DELHI",
            "station_code": "NDLS_T",
            "status": "UPCOMING",
            "distance_km": 1447,
        },
        "stations": stations,
    }


class TestPersistenceServices(unittest.TestCase):
    """Transaction-isolated PostgreSQL persistence tests (rolled back in tearDown)."""

    def setUp(self):
        self.connection = engine.connect()
        self.outer_tx = self.connection.begin()
        self.db = Session(
            bind=self.connection,
            join_transaction_mode="create_savepoint",
        )

    def tearDown(self):
        self.db.close()
        self.outer_tx.rollback()
        self.connection.close()

    def test_train_upsert_and_enrichment_preservation(self):
        t1 = upsert_train(self.db, "99102", "RAJDHANI EXP")
        t1.train_type = "Rajdhani"
        t1.operator_zone = "ER"
        self.db.flush()

        t2 = upsert_train(self.db, "99102", "HOWRAH RAJDHANI")
        self.assertEqual(t1.id, t2.id)
        self.assertEqual(t2.train_name, "HOWRAH RAJDHANI")
        self.assertEqual(t2.train_type, "Rajdhani")
        self.assertEqual(t2.operator_zone, "ER")

        count = self.db.execute(
            select(func.count(Train.id)).where(Train.train_number == "99102")
        ).scalar_one()
        self.assertEqual(count, 1)

    def test_station_resolution_missing_codes_and_postgis_sync(self):
        self.assertIsNone(
            resolve_or_upsert_station(self.db, None, "SOME HALT")
        )

        st = resolve_or_upsert_station(
            self.db,
            "NDLS_PG",
            "NEW DELHI",
            latitude=28.6419,
            longitude=77.2194,
        )
        self.assertIsNotNone(st)
        self.assertIsNotNone(st.location)

        coords = self.db.execute(
            text(
                "SELECT ST_Y(location::geometry), ST_X(location::geometry) "
                "FROM stations WHERE id = :sid"
            ),
            {"sid": st.id},
        ).one()
        self.assertAlmostEqual(coords[0], 28.6419, places=4)
        self.assertAlmostEqual(coords[1], 77.2194, places=4)

    def test_idempotent_ingestion_and_missing_value_preservation(self):
        first = ingest_ntes_payload(self.db, _sample_ntes_payload())
        self.assertEqual(first["stop_count"], 3)
        self.assertEqual(first["resolved_station_count"], 2)
        self.assertEqual(first["unresolved_station_count"], 1)
        self.assertIsNotNone(first["position_id"])

        # Second scrape with incomplete/missing delay & progress must not duplicate
        # journeys or erase previously stored valid timings/delays.
        second_payload = _sample_ntes_payload(
            journey_status="COMPLETED",
            progress_percentage=None,
            delay_str=None,
            delay_minutes=None,
        )
        second_payload["current_position"] = None
        second = ingest_ntes_payload(self.db, second_payload)

        self.assertEqual(first["journey_id"], second["journey_id"])
        self.assertEqual(first["route_id"], second["route_id"])

        journey = self.db.get(Journey, first["journey_id"])
        self.assertEqual(journey.journey_status, "COMPLETED")
        self.assertEqual(journey.progress_percentage, 50)
        self.assertEqual(journey.overall_delay_minutes, 15)
        self.assertIsNotNone(journey.completed_at)

        stops = self.db.execute(
            select(JourneyStop)
            .where(JourneyStop.journey_id == journey.id)
            .order_by(JourneyStop.stop_sequence)
        ).scalars().all()
        self.assertEqual(len(stops), 3)
        self.assertIsNone(stops[1].station_id)
        self.assertEqual(stops[1].raw_station_name, "UNMAPPED HALT")
        self.assertEqual(stops[2].arrival_delay_minutes, 15)
        self.assertIsNotNone(stops[2].actual_arrival_at)

    def test_route_versioning_and_repeated_station_visits(self):
        r1 = ingest_ntes_payload(
            self.db,
            _sample_ntes_payload(train_number="99103", repeat_station=False),
        )
        # Same route structure reuses route_id
        r2 = ingest_ntes_payload(
            self.db,
            _sample_ntes_payload(
                train_number="99103",
                journey_date="2027-01-01",
                repeat_station=False,
            ),
        )
        self.assertEqual(r1["route_id"], r2["route_id"])

        # Changed route structure (repeated station visit) creates a new active version
        r3 = ingest_ntes_payload(
            self.db,
            _sample_ntes_payload(
                train_number="99103",
                journey_date="2027-01-02",
                repeat_station=True,
            ),
        )
        self.assertNotEqual(r1["route_id"], r3["route_id"])

        old_route = self.db.get(Route, r1["route_id"])
        new_route = self.db.get(Route, r3["route_id"])
        self.assertFalse(old_route.is_active)
        self.assertTrue(new_route.is_active)

        new_stops = self.db.execute(
            select(RouteStop)
            .where(RouteStop.route_id == new_route.id)
            .order_by(RouteStop.stop_sequence)
        ).scalars().all()
        self.assertEqual(len(new_stops), 3)
        self.assertEqual(new_stops[0].station_id, new_stops[2].station_id)

    def test_position_is_current_uniqueness(self):
        res1 = ingest_ntes_payload(self.db, _sample_ntes_payload(train_number="99104"))
        res2 = ingest_ntes_payload(
            self.db,
            _sample_ntes_payload(train_number="99104", journey_status="COMPLETED"),
        )
        self.assertNotEqual(res1["position_id"], res2["position_id"])

        current_positions = self.db.execute(
            select(TrainPosition).where(
                TrainPosition.journey_id == res1["journey_id"],
                TrainPosition.is_current.is_(True),
            )
        ).scalars().all()
        self.assertEqual(len(current_positions), 1)
        self.assertEqual(current_positions[0].id, res2["position_id"])
        self.assertEqual(current_positions[0].position_status, "COMPLETED")

    def test_transaction_rollback_on_failure(self):
        with patch(
            "app.services.ntes_ingestion_service.upsert_journey_stops",
            side_effect=RuntimeError("simulated failure"),
        ):
            with self.assertRaises(RuntimeError):
                ingest_ntes_payload(
                    self.db,
                    _sample_ntes_payload(train_number="99199"),
                )

        train = self.db.execute(
            select(Train).where(Train.train_number == "99199")
        ).scalar_one_or_none()
        self.assertIsNone(train)


if __name__ == "__main__":
    unittest.main()
