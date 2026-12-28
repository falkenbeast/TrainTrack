from pathlib import Path
import sys
import unittest

from geoalchemy2 import Geography
from sqlalchemy import BigInteger, DateTime, UniqueConstraint, inspect
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateTable


BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import Base, engine  # noqa: E402
from app.models import (  # noqa: E402
    Journey,
    JourneyStop,
    Route,
    RouteStop,
    Station,
    Train,
    TrainPosition,
)


class TestORMModels(unittest.TestCase):
    """Tests for SQLAlchemy ORM model definitions, metadata, and constraints."""

    EXPECTED_TABLES = {
        "trains",
        "train_catalogue",
        "train_catalogue_stops",
        "stations",
        "routes",
        "route_stops",
        "journeys",
        "journey_stops",
        "train_positions",
        "railway_tracks",
        "railway_infrastructure_features",
        "scrape_execution_logs",
        "railway_network_analysis_runs",
        "railway_network_components",
        "railway_network_nodes",
        "railway_network_edges",
        "station_track_connectivity",
        "live_train_positions",
        "live_position_observations",
        "train_cohort_registry",
        "fleet_ingestion_state",
    }

    def test_all_seven_tables_registered_in_single_base(self):
        self.assertEqual(set(Base.metadata.tables.keys()), self.EXPECTED_TABLES)
        for model in (
            Train,
            Station,
            Route,
            RouteStop,
            Journey,
            JourneyStop,
            TrainPosition,
        ):
            self.assertIs(model.metadata, Base.metadata)

    def test_mappers_and_relationships_configure_cleanly(self):
        configure_mappers()

        self.assertIn("routes", inspect(Train).relationships)
        self.assertIn("journeys", inspect(Train).relationships)

        station_rels = inspect(Station).relationships
        for rel_name in (
            "route_stops",
            "journey_stops",
            "origin_routes",
            "destination_routes",
            "last_known_positions",
            "last_departed_positions",
            "upcoming_positions",
        ):
            self.assertIn(rel_name, station_rels)

        route_rels = inspect(Route).relationships
        for rel_name in (
            "train",
            "origin_station",
            "destination_station",
            "route_stops",
            "journeys",
        ):
            self.assertIn(rel_name, route_rels)

        journey_rels = inspect(Journey).relationships
        for rel_name in ("train", "route", "journey_stops", "train_positions"):
            self.assertIn(rel_name, journey_rels)

    def test_primary_keys_are_bigint_identity(self):
        for table_name in self.EXPECTED_TABLES:
            table = Base.metadata.tables[table_name]
            pk_cols = list(table.primary_key.columns)
            self.assertEqual(len(pk_cols), 1, msg=table_name)
            self.assertEqual(pk_cols[0].name, "id")
            self.assertIsInstance(pk_cols[0].type, BigInteger)
            self.assertIsNotNone(pk_cols[0].identity, msg=table_name)

    def test_foreign_keys(self):
        tables = Base.metadata.tables
        self.assertEqual(
            {fk.target_fullname for fk in tables["routes"].foreign_keys},
            {"trains.id", "stations.id"},
        )
        self.assertEqual(
            {fk.target_fullname for fk in tables["route_stops"].foreign_keys},
            {"routes.id", "stations.id"},
        )
        self.assertEqual(
            {fk.target_fullname for fk in tables["journeys"].foreign_keys},
            {"trains.id", "routes.id"},
        )
        self.assertEqual(
            {fk.target_fullname for fk in tables["journey_stops"].foreign_keys},
            {"journeys.id", "stations.id"},
        )
        self.assertEqual(
            {fk.target_fullname for fk in tables["train_positions"].foreign_keys},
            {"journeys.id", "stations.id"},
        )

    def test_unique_constraints(self):
        tables = Base.metadata.tables
        self.assertTrue(tables["trains"].c.train_number.unique)
        self.assertTrue(tables["stations"].c.station_code.unique)

        route_stop_uqs = {
            c.name
            for c in tables["route_stops"].constraints
            if isinstance(c, UniqueConstraint)
        }
        self.assertIn("uq_route_stops_route_sequence", route_stop_uqs)

        journey_uqs = {
            c.name
            for c in tables["journeys"].constraints
            if isinstance(c, UniqueConstraint)
        }
        self.assertIn("uq_journeys_train_date", journey_uqs)

        journey_stop_uqs = {
            c.name
            for c in tables["journey_stops"].constraints
            if isinstance(c, UniqueConstraint)
        }
        self.assertIn("uq_journey_stops_journey_sequence", journey_stop_uqs)

    def test_spatial_columns_and_gist_indexes(self):
        tables = Base.metadata.tables

        station_loc = tables["stations"].c.location.type
        self.assertIsInstance(station_loc, Geography)
        self.assertEqual(station_loc.geometry_type, "POINT")
        self.assertEqual(station_loc.srid, 4326)

        route_geom = tables["routes"].c.route_geometry.type
        self.assertIsInstance(route_geom, Geography)
        self.assertEqual(route_geom.geometry_type, "LINESTRING")
        self.assertEqual(route_geom.srid, 4326)

        pos_loc = tables["train_positions"].c.location.type
        self.assertIsInstance(pos_loc, Geography)
        self.assertEqual(pos_loc.geometry_type, "POINT")
        self.assertEqual(pos_loc.srid, 4326)

        for table_name, index_name in (
            ("stations", "ix_stations_location"),
            ("routes", "ix_routes_route_geometry"),
            ("train_positions", "ix_train_positions_location"),
        ):
            idx = next(
                (i for i in tables[table_name].indexes if i.name == index_name),
                None,
            )
            self.assertIsNotNone(idx, msg=f"Missing {index_name}")
            self.assertEqual(idx.dialect_options["postgresql"]["using"], "gist")

    def test_partial_unique_index_on_train_positions(self):
        indexes = {
            idx.name: idx
            for idx in Base.metadata.tables["train_positions"].indexes
        }
        self.assertIn("uq_train_positions_current_per_journey", indexes)
        idx = indexes["uq_train_positions_current_per_journey"]
        self.assertTrue(idx.unique)
        self.assertIsNotNone(idx.dialect_options["postgresql"]["where"])

    def test_nullable_fields_and_timezone_aware_timestamps(self):
        tables = Base.metadata.tables

        self.assertTrue(tables["stations"].c.latitude.nullable)
        self.assertTrue(tables["stations"].c.longitude.nullable)
        self.assertTrue(tables["stations"].c.location.nullable)
        self.assertTrue(tables["journey_stops"].c.station_id.nullable)
        self.assertFalse(tables["journey_stops"].c.raw_station_name.nullable)
        self.assertTrue(tables["train_positions"].c.estimated_latitude.nullable)
        self.assertTrue(tables["train_positions"].c.estimated_longitude.nullable)
        self.assertTrue(tables["train_positions"].c.location.nullable)

        for table_name in self.EXPECTED_TABLES:
            for col in tables[table_name].columns:
                if isinstance(col.type, DateTime):
                    self.assertTrue(
                        col.type.timezone,
                        msg=f"{table_name}.{col.name} must be timezone-aware",
                    )

    def test_postgresql_ddl_compiles_without_executing(self):
        for table_name in self.EXPECTED_TABLES:
            ddl = str(CreateTable(Base.metadata.tables[table_name]).compile(engine))
            self.assertIn(f"CREATE TABLE {table_name}", ddl)


if __name__ == "__main__":
    unittest.main()
