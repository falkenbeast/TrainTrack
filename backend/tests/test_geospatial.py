from pathlib import Path
import sys
import unittest

from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session


BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import engine, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import RailwayInfrastructureFeature, Route, RouteStop, Station, Train  # noqa: E402
from app.services.geospatial_service import (  # noqa: E402
    calculate_station_distance_km,
    find_routes_in_bounds,
    find_stations_in_bounds,
    find_stations_nearby,
    get_route_geometry,
    validate_spatial_data,
)
from app.services.route_geometry_service import build_route_geometry_from_stops  # noqa: E402
from app.services.station_geolocation_service import (  # noqa: E402
    audit_station_coordinates,
    bulk_import_station_coordinates,
    resolve_station_coordinates,
    update_station_coordinates,
    validate_coordinates,
)


class TestGeospatialNetwork(unittest.TestCase):
    """Transaction-isolated PostgreSQL + PostGIS geospatial tests."""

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

    def test_valid_coordinate_insertion_and_geography_sync(self):
        res = update_station_coordinates(
            self.db,
            "NDLSG",
            28.6419,
            77.2194,
            station_name="NEW DELHI",
            source="test_verified",
        )
        self.assertEqual(res["status"], "CREATED")
        self.assertTrue(res["within_india_bounds"])

        row = self.db.execute(
            text(
                "SELECT ST_Y(location::geometry), ST_X(location::geometry), "
                "ST_SRID(location::geometry) FROM stations WHERE station_code = 'NDLSG'"
            )
        ).one()
        self.assertAlmostEqual(row[0], 28.6419, places=4)
        self.assertAlmostEqual(row[1], 77.2194, places=4)
        self.assertEqual(row[2], 4326)

    def test_invalid_coordinates_rejected(self):
        for bad_lat, bad_lon in (
            (95.0, 77.0),
            (-91.0, 77.0),
            (28.0, 181.0),
            (28.0, -181.0),
            (float("nan"), 77.0),
            (28.0, float("inf")),
            (True, 77.0),
            ("abc", 77.0),
        ):
            with self.assertRaises(ValueError):
                validate_coordinates(bad_lat, bad_lon)

    def test_route_geometry_creation_repeated_visits_and_insufficient_coords(self):
        train = Train(train_number="99501", train_name="GEO TEST")
        s1 = Station(station_code="GEOA", station_name="STATION A")
        s2 = Station(station_code="GEOB", station_name="STATION B")
        s_nocoord = Station(station_code="GEOC", station_name="STATION C")
        self.db.add_all([train, s1, s2, s_nocoord])
        self.db.flush()

        # Route with insufficient coordinates
        route_empty = Route(train_id=train.id, route_name="GEO_A - GEO_C")
        self.db.add(route_empty)
        self.db.flush()
        self.db.add(
            RouteStop(route_id=route_empty.id, station_id=s_nocoord.id, stop_sequence=1)
        )
        self.db.flush()

        insufficient = build_route_geometry_from_stops(self.db, route_empty.id)
        self.assertEqual(insufficient["status"], "INSUFFICIENT_COORDINATES")
        self.assertEqual(insufficient["geometry_source"], "UNAVAILABLE")

        # Populate coordinates for A and B
        update_station_coordinates(self.db, "GEOA", 22.5839, 88.3426, overwrite_existing=True)
        update_station_coordinates(self.db, "GEOB", 28.6419, 77.2194, overwrite_existing=True)

        # Route with repeated visit A -> B -> A
        route_ok = Route(train_id=train.id, route_name="GEO_A - GEO_B - GEO_A")
        self.db.add(route_ok)
        self.db.flush()
        self.db.add_all([
            RouteStop(route_id=route_ok.id, station_id=s1.id, stop_sequence=1),
            RouteStop(route_id=route_ok.id, station_id=s2.id, stop_sequence=2),
            RouteStop(route_id=route_ok.id, station_id=s1.id, stop_sequence=3),
        ])
        self.db.flush()

        built = build_route_geometry_from_stops(self.db, route_ok.id)
        self.assertEqual(built["status"], "PERSISTED")
        self.assertEqual(built["geometry_source"], "STATION_SEQUENCE_APPROXIMATION")
        self.assertEqual(built["located_stop_count"], 3)

        geom_info = get_route_geometry(self.db, route_ok.id)
        self.assertTrue(geom_info["geometry_available"])
        self.assertEqual(geom_info["geometry"]["type"], "LineString")
        self.assertEqual(len(geom_info["geometry"]["coordinates"]), 3)

    def test_nearby_bounds_distance_and_api_endpoints(self):
        update_station_coordinates(self.db, "DEL1", 28.6419, 77.2194, station_name="NEW DELHI")
        update_station_coordinates(self.db, "DEL2", 28.6619, 77.2280, station_name="OLD DELHI")
        update_station_coordinates(self.db, "HWH1", 22.5839, 88.3426, station_name="HOWRAH")

        train = Train(train_number="99502", train_name="DEL-HWH")
        self.db.add(train)
        self.db.flush()
        s_del = self.db.execute(select(Station).where(Station.station_code == "DEL1")).scalar_one()
        s_hwh = self.db.execute(select(Station).where(Station.station_code == "HWH1")).scalar_one()
        route = Route(train_id=train.id, route_name="DEL1 - HWH1")
        self.db.add(route)
        self.db.flush()
        self.db.add_all([
            RouteStop(route_id=route.id, station_id=s_del.id, stop_sequence=1),
            RouteStop(route_id=route.id, station_id=s_hwh.id, stop_sequence=2),
        ])
        self.db.flush()
        build_route_geometry_from_stops(self.db, route.id)

        nearby = find_stations_nearby(self.db, 28.6419, 77.2194, radius_km=10.0)
        nearby_codes = [s["station_code"] for s in nearby]
        self.assertIn("DEL1", nearby_codes)
        self.assertIn("DEL2", nearby_codes)
        self.assertNotIn("HWH1", nearby_codes)

        in_box = find_stations_in_bounds(self.db, 77.0, 28.5, 77.5, 28.8)
        self.assertTrue({"DEL1", "DEL2"}.issubset({s["station_code"] for s in in_box}))

        routes_box = find_routes_in_bounds(self.db, 77.0, 28.5, 77.5, 28.8)
        self.assertTrue(any(r["route_id"] == route.id for r in routes_box))

        dist_km = calculate_station_distance_km(self.db, "DEL1", "HWH1")
        self.assertIsNotNone(dist_km)
        self.assertGreater(dist_km, 1200.0)
        self.assertIsNone(calculate_station_distance_km(self.db, "DEL1", "MISSING"))

        # API endpoints
        r_nearby = self.client.get("/api/v1/stations/nearby?lat=28.6419&lon=77.2194&radius_km=10")
        self.assertEqual(r_nearby.status_code, 200)
        self.assertTrue(r_nearby.json()["success"])
        self.assertGreaterEqual(r_nearby.json()["count"], 2)

        r_bounds = self.client.get("/api/v1/stations/bounds?min_lon=77.0&min_lat=28.5&max_lon=77.5&max_lat=28.8")
        self.assertEqual(r_bounds.status_code, 200)
        self.assertGreaterEqual(r_bounds.json()["count"], 2)

        r_rb = self.client.get("/api/v1/routes/bounds?min_lon=77.0&min_lat=28.5&max_lon=77.5&max_lat=28.8")
        self.assertEqual(r_rb.status_code, 200)
        self.assertGreaterEqual(r_rb.json()["count"], 1)

        r_geom = self.client.get(f"/api/v1/routes/{route.id}/geometry")
        self.assertEqual(r_geom.status_code, 200)
        self.assertTrue(r_geom.json()["data"]["geometry_available"])

        r_404 = self.client.get("/api/v1/routes/999999999/geometry")
        self.assertEqual(r_404.status_code, 404)

        spatial_audit = validate_spatial_data(self.db)
        self.assertEqual(spatial_audit["stations_invalid"], 0)
        self.assertEqual(spatial_audit["routes_invalid"], 0)

    def test_bulk_import_duplicates_and_dry_run(self):
        records = [
            {"station_code": "IMP1", "station_name": "IMPORT ONE", "latitude": 19.0760, "longitude": 72.8777},
            {"station_code": "IMP1", "station_name": "DUP IN FILE", "latitude": 19.0760, "longitude": 72.8777},
            {"station_code": None, "station_name": "NO CODE", "latitude": 19.0, "longitude": 72.0},
            {"station_code": "IMPBAD", "station_name": "BAD COORD", "latitude": 999.0, "longitude": 72.0},
        ]

        dry = bulk_import_station_coordinates(self.db, records, dry_run=True)
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["created"], 1)
        self.assertEqual(dry["skipped_duplicate"], 1)
        self.assertEqual(dry["invalid"], 2)
        self.assertIsNone(
            self.db.execute(select(Station).where(Station.station_code == "IMP1")).scalar_one_or_none()
        )

        real = bulk_import_station_coordinates(self.db, records, dry_run=False, commit=False)
        self.assertEqual(real["created"], 1)
        self.assertIsNotNone(
            self.db.execute(select(Station).where(Station.station_code == "IMP1")).scalar_one_or_none()
        )

        # Second import preserves existing coordinates when overwrite_existing=False
        second = bulk_import_station_coordinates(
            self.db,
            [{"station_code": "IMP1", "latitude": 20.0, "longitude": 73.0}],
            overwrite_existing=False,
            commit=False,
        )
        self.assertEqual(second["skipped_existing"], 1)

    def test_bulk_import_conflicts_suspicious_and_skip_missing(self):
        records = [
            {"station_code": "CONF1", "latitude": 28.6419, "longitude": 77.2194},
            {"station_code": "CONF1", "latitude": 29.5000, "longitude": 77.2194},  # conflict
            {"station_code": "OUT1", "latitude": 51.5074, "longitude": -0.1278},  # outside India
        ]
        summary = bulk_import_station_coordinates(
            self.db,
            records,
            dry_run=True,
            create_if_missing=False,
        )
        self.assertEqual(summary["conflicting"], 1)
        self.assertEqual(len(summary["conflicts"]), 1)
        self.assertEqual(len(summary["suspicious"]), 1)
        self.assertEqual(summary["skipped_missing"], 2)

    def test_audit_and_resolve_station_coordinates_tiers_and_ambiguity(self):
        audit = audit_station_coordinates(self.db)
        self.assertIn("total_stations", audit)
        self.assertIn("valid_coordinates_count", audit)
        self.assertIn("missing_coordinates_count", audit)
        self.assertEqual(audit["invalid_coordinates_count"], 0)

        # Tier 4: OSM_INFRA_CODE resolution
        st_code = Station(station_code="TSTINF1", station_name="TEST INFRA ONE")
        self.db.add(st_code)
        self.db.flush()
        infra_code = RailwayInfrastructureFeature(
            source_name="test_osm",
            source_feature_id="node/990001",
            feature_type="station",
            name="Test Infra One",
            station_code="TSTINF1",
            geometry="SRID=4326;POINT(81.8977 26.0551)",
            centroid_lat=26.0551,
            centroid_lon=81.8977,
        )
        self.db.add(infra_code)
        self.db.flush()

        res_code = resolve_station_coordinates(self.db, st_code)
        self.assertEqual(res_code["status"], "RESOLVED")
        self.assertEqual(res_code["source"], "OSM_INFRA_CODE")
        self.assertAlmostEqual(res_code["latitude"], 26.0551, places=4)

        # Ambiguity detection when two OSM features share the same name > 2 km apart
        st_amb = Station(station_code="TSTAMB9", station_name="UNIQUE AMBIGUOUS TEST STN")
        self.db.add(st_amb)
        self.db.flush()
        self.db.add_all(
            [
                RailwayInfrastructureFeature(
                    source_name="test_osm",
                    source_feature_id="node/990002",
                    feature_type="station",
                    name="UNIQUE AMBIGUOUS TEST STN",
                    geometry="SRID=4326;POINT(77.2000 28.6000)",
                    centroid_lat=28.6000,
                    centroid_lon=77.2000,
                ),
                RailwayInfrastructureFeature(
                    source_name="test_osm",
                    source_feature_id="node/990003",
                    feature_type="station",
                    name="UNIQUE AMBIGUOUS TEST STN",
                    geometry="SRID=4326;POINT(78.2000 28.6000)",
                    centroid_lat=28.6000,
                    centroid_lon=78.2000,
                ),
            ]
        )
        self.db.flush()
        res_amb = resolve_station_coordinates(self.db, st_amb)
        self.assertEqual(res_amb["status"], "AMBIGUOUS")
        self.assertEqual(res_amb["candidates_count"], 2)


if __name__ == "__main__":
    unittest.main()
