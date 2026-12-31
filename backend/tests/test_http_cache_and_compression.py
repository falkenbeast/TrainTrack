"""Focused tests for HTTP compression, ETag/304 caching, and compact response modes."""

from unittest.mock import patch
import unittest

from fastapi.testclient import TestClient

from app.core.http_cache import build_cache_control, compute_etag, json_response_with_cache
from app.main import app


class TestHttpCacheAndCompression(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_gzip_compression_applies_to_large_json_responses(self):
        big_payload = {
            "success": True,
            "data": [
                {"id": i, "track_type": "mainline", "coords": [[77.1, 28.6], [77.2, 28.7]]}
                for i in range(120)
            ],
        }
        with patch("app.api.routes.infrastructure.get_infrastructure_coverage", return_value=big_payload):
            resp = self.client.get(
                "/api/v1/infrastructure/coverage",
                headers={"Accept-Encoding": "gzip"},
            )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("content-encoding"), "gzip")
        self.assertIn("public", resp.headers.get("cache-control", ""))
        self.assertTrue(resp.headers.get("etag", "").startswith('W/"'))

    def test_etag_returns_304_not_modified_for_matching_static_endpoint(self):
        payload = {"tracks": {"total_segments": 100}}
        with patch("app.api.routes.infrastructure.get_infrastructure_coverage", return_value=payload):
            first = self.client.get("/api/v1/infrastructure/coverage")
            self.assertEqual(first.status_code, 200)
            etag = first.headers.get("etag")
            self.assertTrue(etag)

            second = self.client.get(
                "/api/v1/infrastructure/coverage",
                headers={"If-None-Match": etag},
            )
        self.assertEqual(second.status_code, 304)
        self.assertEqual(second.content, b"")
        self.assertEqual(second.headers.get("etag"), etag)

    def test_dynamic_health_endpoint_is_not_publicly_cached(self):
        resp = self.client.get("/api/v1/system/health")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("public", resp.headers.get("cache-control", ""))
        self.assertIsNone(resp.headers.get("etag"))

    def test_tracks_bounds_passes_compact_flag_and_sets_cache_headers(self):
        mock_geojson = {
            "type": "FeatureCollection",
            "count": 1,
            "features": [
                {
                    "type": "Feature",
                    "id": 1,
                    "geometry": {"type": "LineString", "coordinates": [[77.1, 28.6], [77.2, 28.7]]},
                    "properties": {"track_type": "mainline"},
                }
            ],
        }
        with patch(
            "app.api.routes.infrastructure.find_tracks_in_bounds",
            return_value=mock_geojson,
        ) as mock_fn:
            resp = self.client.get(
                "/api/v1/infrastructure/railway-tracks/bounds",
                params={
                    "min_lon": 70,
                    "min_lat": 20,
                    "max_lon": 80,
                    "max_lat": 30,
                    "zoom": 4.05,
                    "compact": "true",
                },
            )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(mock_fn.call_args.kwargs.get("compact"))
        cc = resp.headers.get("cache-control", "")
        self.assertIn("public", cc)
        self.assertIn("s-maxage=86400", cc)
        self.assertTrue(resp.headers.get("etag"))

    def test_categories_map_passes_compact_flag_and_sets_cache_headers(self):
        mock_map = {
            "12301": {
                "category": "Rajdhani Express",
                "category_id": "rajdhani",
                "train_name": "Howrah Rajdhani Express",
                "source_station_name": "HOWRAH JN",
                "destination_station_name": "NEW DELHI",
            }
        }
        with patch(
            "app.api.routes.trains.get_verified_category_map",
            return_value=mock_map,
        ) as mock_fn:
            resp = self.client.get("/api/v1/trains/categories/map?compact=true")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(mock_fn.call_args.kwargs.get("compact"))
        self.assertIn("s-maxage=86400", resp.headers.get("cache-control", ""))
        self.assertEqual(resp.json()["data"]["12301"]["category"], "Rajdhani Express")

    def test_categories_map_defaults_to_non_compact_for_backwards_compatibility(self):
        with patch(
            "app.api.routes.trains.get_verified_category_map",
            return_value={},
        ) as mock_fn:
            resp = self.client.get("/api/v1/trains/categories/map")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(mock_fn.call_args.kwargs.get("compact"))

    def test_cache_helper_edge_cases(self):
        cc = build_cache_control(max_age=3600, s_maxage=86400, stale_while_revalidate=86400)
        self.assertEqual(cc, "public, max-age=3600, s-maxage=86400, stale-while-revalidate=86400")
        etag = compute_etag(b'{"a":1}')
        self.assertTrue(etag.startswith('W/"') and etag.endswith('"'))
        res = json_response_with_cache({"a": 1}, max_age=60)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.media_type, "application/json")


if __name__ == "__main__":
    unittest.main()
