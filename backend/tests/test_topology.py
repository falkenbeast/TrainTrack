from pathlib import Path
import sys
import unittest

from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import engine, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    RailwayNetworkComponent,
    RailwayNetworkEdge,
    RailwayNetworkNode,
    RailwayTrack,
    Station,
    StationTrackConnectivity,
)
from app.services.topology_service import (  # noqa: E402
    _UnionFind,
    _classify_component,
    _junction_class_for_degree,
    get_station_topology,
    get_topology_quality,
    get_topology_summary,
    query_topology_components,
    query_topology_edges,
    query_topology_nodes,
    run_topology_analysis,
)


class TestRailwayNetworkTopology(unittest.TestCase):
    """Tests for Stage 21.1 Railway Network Topology Intelligence."""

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

    def test_01_union_find_and_junction_degree_and_component_classification(self):
        uf = _UnionFind(5)
        uf.union(0, 1)
        uf.union(1, 2)
        self.assertEqual(uf.find(0), uf.find(2))
        self.assertNotEqual(uf.find(0), uf.find(3))

        self.assertEqual(_junction_class_for_degree(0), "UNRESOLVED")
        self.assertEqual(_junction_class_for_degree(1), "DEGREE_1")
        self.assertEqual(_junction_class_for_degree(2), "DEGREE_2")
        self.assertEqual(_junction_class_for_degree(3), "DEGREE_3")
        self.assertEqual(_junction_class_for_degree(4), "DEGREE_4_PLUS")

        self.assertEqual(_classify_component(1500, 10, "mainline"), "MAIN_CORRIDOR")
        self.assertEqual(_classify_component(100, 3, "branch"), "REGIONAL_SUBNETWORK")
        self.assertEqual(_classify_component(20, 0, "subway"), "TRANSIT_SYSTEM")
        self.assertEqual(_classify_component(10, 0, "yard"), "YARD_OR_INDUSTRIAL")
        self.assertEqual(_classify_component(5, 0, "mainline"), "ISOLATED_BRANCH")
        self.assertEqual(_classify_component(1, 0, "mainline"), "ISOLATED_SEGMENT")

    def test_02_synthetic_parallel_grade_separated_and_duplicate_tracks(self):
        # Test synthetic topology rules in an isolated dry-run/verify check:
        # Parallel tracks ~4m apart (0.00004 deg) & grade-separated crossing do not merge endpoints
        t_main1 = RailwayTrack(
            source_name="test_synth",
            source_feature_id="synth/m1",
            track_type="mainline",
            length_km=1.0,
            geometry="SRID=4326;LINESTRING(77.10000 28.60000, 77.11000 28.60000)",
        )
        t_main2 = RailwayTrack(
            source_name="test_synth",
            source_feature_id="synth/m2",
            track_type="mainline",
            length_km=1.0,
            geometry="SRID=4326;LINESTRING(77.11000 28.60000, 77.12000 28.60000)",
        )
        # Parallel track 4m north (~0.00004 deg)
        t_para = RailwayTrack(
            source_name="test_synth",
            source_feature_id="synth/p1",
            track_type="mainline",
            length_km=1.0,
            geometry="SRID=4326;LINESTRING(77.10000 28.60004, 77.12000 28.60004)",
        )
        # Grade-separated crossing (intersects in 2D at 77.11000, 28.60000, no shared endpoint)
        t_cross = RailwayTrack(
            source_name="test_synth",
            source_feature_id="synth/c1",
            track_type="mainline",
            length_km=1.0,
            geometry="SRID=4326;LINESTRING(77.10500 28.59500, 77.10500 28.60500)",
        )
        # Duplicate geometry of t_main1
        t_dup = RailwayTrack(
            source_name="test_synth",
            source_feature_id="synth/m1_dup",
            track_type="mainline",
            length_km=1.0,
            geometry="SRID=4326;LINESTRING(77.10000 28.60000, 77.11000 28.60000)",
        )
        self.db.add_all([t_main1, t_main2, t_para, t_cross, t_dup])
        self.db.flush()

        # Dry-run must NOT alter stored topology counts
        before_edges = self.db.execute(select(func.count(RailwayNetworkEdge.id))).scalar_one()
        dry = run_topology_analysis(self.db, mode="dry-run")
        after_edges = self.db.execute(select(func.count(RailwayNetworkEdge.id))).scalar_one()
        self.assertEqual(before_edges, after_edges)
        self.assertEqual(dry["edges_count"], before_edges + 5)
        self.assertGreaterEqual(dry["duplicate_geometry_edges"], 58 + 2)

    def test_03_stored_topology_and_api_endpoints_and_bounds(self):
        # Verify stored topology summary, nodes, edges, components, quality, and stations
        r_sum = self.client.get("/api/v1/network/topology/summary")
        self.assertEqual(r_sum.status_code, 200)
        summary = r_sum.json()["data"]
        self.assertGreater(summary["edge_count"], 100000)
        self.assertGreater(summary["node_count"], 100000)
        self.assertGreater(summary["connected_component_count"], 0)
        self.assertIsNotNone(summary["last_analysis_at"])

        # Bounds-filtered nodes around Delhi
        r_nodes = self.client.get(
            "/api/v1/network/topology/nodes?min_lon=77.15&min_lat=28.55&max_lon=77.30&max_lat=28.70&page=1&page_size=20"
        )
        self.assertEqual(r_nodes.status_code, 200)
        self.assertGreater(r_nodes.json()["data"]["total"], 0)
        self.assertLessEqual(len(r_nodes.json()["data"]["items"]), 20)

        # Bounds-filtered edges around Delhi
        r_edges = self.client.get(
            "/api/v1/network/topology/edges?min_lon=77.15&min_lat=28.55&max_lon=77.30&max_lat=28.70&page=1&page_size=20"
        )
        self.assertEqual(r_edges.status_code, 200)
        self.assertGreater(r_edges.json()["data"]["total"], 0)

        # Station connectivity for major junction NDLS and terminal YNRK
        r_ndls = self.client.get("/api/v1/network/topology/stations/NDLS")
        self.assertEqual(r_ndls.status_code, 200)
        self.assertIn(
            r_ndls.json()["data"]["connectivity_status"],
            ("VERIFIED_CONNECTED", "MULTIPLE_POSSIBLE_CONNECTIONS"),
        )
        self.assertGreater(r_ndls.json()["data"]["candidate_track_count"], 0)

        r_ynrk = self.client.get("/api/v1/network/topology/stations/YNRK")
        self.assertEqual(r_ynrk.status_code, 200)

        r_missing = self.client.get("/api/v1/network/topology/stations/NOPE99")
        self.assertEqual(r_missing.status_code, 404)

        r_comp = self.client.get("/api/v1/network/topology/components?page=1&page_size=10")
        self.assertEqual(r_comp.status_code, 200)
        self.assertGreater(r_comp.json()["data"]["total"], 0)

        r_qual = self.client.get("/api/v1/network/topology/quality")
        self.assertEqual(r_qual.status_code, 200)
        self.assertIn("edge_confidence_breakdown", r_qual.json()["data"])
        self.assertIn("station_connectivity_breakdown", r_qual.json()["data"])


if __name__ == "__main__":
    unittest.main()
