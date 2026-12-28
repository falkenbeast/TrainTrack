import json
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.models.infrastructure import RailwayInfrastructureFeature, RailwayTrack
from app.services.infrastructure_service import (
    classify_osm_feature,
    classify_osm_track,
    find_infrastructure_in_bounds,
    find_tracks_in_bounds,
    get_infrastructure_coverage,
    validate_and_normalize_geometry,
)
from scripts.import_railway_infrastructure import run_infrastructure_import


class InfrastructurePipelineTests(unittest.TestCase):
    def test_01_classify_osm_track_and_feature(self):
        self.assertEqual(classify_osm_track({"railway": "rail", "usage": "main"}), "mainline")
        self.assertEqual(classify_osm_track({"railway": "rail", "service": "siding"}), "siding")
        self.assertEqual(classify_osm_track({"railway": "rail", "service": "spur"}), "spur")
        self.assertEqual(classify_osm_track({"railway": "narrow_gauge"}), "narrow_gauge")
        self.assertEqual(classify_osm_track({"railway": "rail"}), "rail")
        self.assertIsNone(classify_osm_track({"railway": "station"}))

        self.assertEqual(classify_osm_feature({"railway": "station"}), "station")
        self.assertEqual(classify_osm_feature({"railway": "junction"}), "junction")
        self.assertEqual(classify_osm_feature({"railway": "yard"}), "yard")
        self.assertEqual(classify_osm_feature({"railway": "depot"}), "depot")
        self.assertEqual(classify_osm_feature({"railway": "platform"}), "platform")
        self.assertIsNone(classify_osm_feature({"railway": "rail"}))

    def test_02_geometry_and_coordinate_validation(self):
        geom, err = validate_and_normalize_geometry(
            {"type": "LineString", "coordinates": [[80.9, 26.8], [80.95, 26.85]]},
            allowed_types={"LineString", "MultiLineString"},
        )
        self.assertIsNone(err)
        self.assertIsNotNone(geom)

        bad_geom, bad_err = validate_and_normalize_geometry(
            {"type": "Point", "coordinates": [200.0, 26.8]},
            allowed_types={"Point"},
        )
        self.assertIsNone(bad_geom)
        self.assertIn("WGS 84", bad_err)

        empty_geom, empty_err = validate_and_normalize_geometry(None)
        self.assertIsNone(empty_geom)
        self.assertIsNotNone(empty_err)

    def test_03_dry_run_duplicate_detection_and_idempotent_import(self):
        sample_geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "id": "test-way-1",
                    "properties": {"railway": "rail", "usage": "main", "name": "Test Lucknow Line"},
                    "geometry": {"type": "LineString", "coordinates": [[80.91, 26.83], [80.93, 26.84]]},
                },
                {
                    "type": "Feature",
                    "id": "test-way-1",
                    "properties": {"railway": "rail", "usage": "main", "name": "Duplicate Way"},
                    "geometry": {"type": "LineString", "coordinates": [[80.91, 26.83], [80.93, 26.84]]},
                },
                {
                    "type": "Feature",
                    "id": "test-junc-1",
                    "properties": {"railway": "junction", "name": "Test Junction", "ref": "LKO"},
                    "geometry": {"type": "Point", "coordinates": [80.92, 26.832]},
                },
                {
                    "type": "Feature",
                    "id": "test-bad-1",
                    "properties": {"railway": "rail"},
                    "geometry": {"type": "LineString", "coordinates": [[999.0, 26.8], [80.9, 26.8]]},
                },
            ],
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "sample.geojson"
            path.write_text(json.dumps(sample_geojson), encoding="utf-8")

            dry = run_infrastructure_import(
                path,
                source_name="test_infra_unit",
                datameet_stations_path=None,
                dry_run=True,
            )
            self.assertTrue(dry["dry_run"])
            self.assertEqual(dry["tracks_processed"], 1)
            self.assertEqual(dry["features_processed"], 1)
            self.assertEqual(dry["duplicates_skipped"], 1)
            self.assertEqual(dry["invalid_geometries"], 1)

            db = SessionLocal()
            try:
                count_before = (
                    db.query(RailwayTrack)
                    .filter(RailwayTrack.source_name == "test_infra_unit")
                    .count()
                )
                self.assertEqual(count_before, 0)
            finally:
                db.close()

            # Real import + idempotent repeat
            try:
                run1 = run_infrastructure_import(
                    path,
                    source_name="test_infra_unit",
                    datameet_stations_path=None,
                    dry_run=False,
                )
                run2 = run_infrastructure_import(
                    path,
                    source_name="test_infra_unit",
                    datameet_stations_path=None,
                    dry_run=False,
                )
                self.assertEqual(run1["tracks_processed"], 1)
                self.assertEqual(run2["tracks_processed"], 1)

                db = SessionLocal()
                try:
                    t_count = (
                        db.query(RailwayTrack)
                        .filter(RailwayTrack.source_name == "test_infra_unit")
                        .count()
                    )
                    f_count = (
                        db.query(RailwayInfrastructureFeature)
                        .filter(RailwayInfrastructureFeature.source_name == "test_infra_unit")
                        .count()
                    )
                    self.assertEqual(t_count, 1)
                    self.assertEqual(f_count, 1)

                    tracks_fc = find_tracks_in_bounds(db, 80.8, 26.7, 81.0, 26.9, zoom=12.0)
                    self.assertGreaterEqual(tracks_fc["count"], 1)

                    infra_fc = find_infrastructure_in_bounds(
                        db, 80.8, 26.7, 81.0, 26.9, feature_types=["junction"]
                    )
                    self.assertGreaterEqual(infra_fc["count"], 1)

                    cov = get_infrastructure_coverage(db)
                    self.assertIn("tracks", cov)
                    self.assertIn("stations", cov)
                finally:
                    db.close()
            finally:
                db = SessionLocal()
                try:
                    db.query(RailwayTrack).filter(
                        RailwayTrack.source_name == "test_infra_unit"
                    ).delete()
                    db.query(RailwayInfrastructureFeature).filter(
                        RailwayInfrastructureFeature.source_name == "test_infra_unit"
                    ).delete()
                    db.commit()
                finally:
                    db.close()

    def test_04_infrastructure_api_endpoints(self):
        client = TestClient(app)

        r_tracks = client.get(
            "/api/v1/infrastructure/railway-tracks/bounds",
            params={"min_lon": 80.8, "min_lat": 26.7, "max_lon": 81.1, "max_lat": 26.95, "zoom": 10},
        )
        self.assertEqual(r_tracks.status_code, 200)
        self.assertEqual(r_tracks.json()["data"]["type"], "FeatureCollection")

        r_junc = client.get(
            "/api/v1/infrastructure/junctions/bounds",
            params={"min_lon": 80.8, "min_lat": 26.7, "max_lon": 81.1, "max_lat": 26.95},
        )
        self.assertEqual(r_junc.status_code, 200)

        r_yards = client.get(
            "/api/v1/infrastructure/yards/bounds",
            params={"min_lon": 80.8, "min_lat": 26.7, "max_lon": 81.1, "max_lat": 26.95},
        )
        self.assertEqual(r_yards.status_code, 200)

        r_cov = client.get("/api/v1/infrastructure/coverage")
        self.assertEqual(r_cov.status_code, 200)
        self.assertTrue(r_cov.json()["success"])

        r_bad = client.get(
            "/api/v1/infrastructure/railway-tracks/bounds",
            params={"min_lon": 85.0, "min_lat": 26.7, "max_lon": 80.0, "max_lat": 26.95},
        )
        self.assertEqual(r_bad.status_code, 422)

    def test_05_connected_track_route_matching_excludes_noida_branch(self):
        client = TestClient(app)
        resp = client.get("/api/v1/trains/82501/route-geometry?journey_date=2026-12-23")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["data"]
        self.assertTrue(data["geometry_available"])
        self.assertEqual(data["geometry_source"], "OSM_CONNECTED_TRACK_GRAPH")
        self.assertGreater(data["matched_segments"], 50)
        self.assertEqual(data["covered_hops"], data["total_hops"])

        # Verify no coordinates from the Noida Blue Line spur (lat < 28.60, lon 77.28..77.42)
        coords = data["geometry"]["coordinates"]
        lines = coords if data["geometry"]["type"] == "MultiLineString" else [coords]
        noida_pts = [
            pt
            for line in lines
            for pt in line
            if 77.28 <= pt[0] <= 77.42 and pt[1] < 28.60
        ]
        self.assertEqual(noida_pts, [])
