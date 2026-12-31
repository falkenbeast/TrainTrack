"""Focused unit tests verifying catalogue -> journey fallback and no zero-stop stub poisoning."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import unittest

from app.services.catalogue_route_geometry_service import (
    compute_and_persist_catalogue_route_geometry,
)
from app.services.geospatial_service import get_train_matched_route_geometry


class TestRouteGeometryFallback(unittest.TestCase):
    def test_valid_persisted_catalogue_geometry_returns_immediately(self):
        good = {
            "train_number": "12301",
            "journey_date": None,
            "geometry_quality": "COMPLETE",
            "geometry_available": True,
            "geometry_source": "OSM_CONNECTED_TRACK_GRAPH",
            "geometry": {"type": "LineString", "coordinates": [[88.3, 22.5], [77.2, 28.6]]},
        }
        db = MagicMock()
        with (
            patch(
                "app.services.catalogue_route_geometry_service.get_persisted_catalogue_route_geometry",
                return_value=dict(good),
            ) as mock_persisted,
            patch(
                "app.services.catalogue_route_geometry_service.compute_and_persist_catalogue_route_geometry"
            ) as mock_compute,
        ):
            res = get_train_matched_route_geometry(db, "12301", "2026-12-29")

        mock_persisted.assert_called_once()
        mock_compute.assert_not_called()
        db.execute.assert_not_called()
        self.assertTrue(res["geometry_available"])
        self.assertEqual(res["journey_date"], "2026-12-29")
        self.assertEqual(res["geometry_quality"], "COMPLETE")

    def test_unavailable_persisted_catalogue_falls_back_to_journey_and_preserves_diagnostics(self):
        bad = {
            "train_number": "82501",
            "journey_date": None,
            "total_stops": 0,
            "located_stops": 0,
            "matched_segments": 0,
            "geometry_quality": "UNAVAILABLE",
            "geometry_available": False,
            "geometry_source": "UNAVAILABLE",
            "failure_reason": "INSUFFICIENT_LOCATED_STOPS",
            "geometry": None,
        }
        db = MagicMock()
        # No matching journey -> fallback yields nothing, so original catalogue diagnostic dict is preserved.
        exec_result = MagicMock()
        exec_result.scalar_one_or_none.return_value = None
        db.execute.return_value = exec_result

        with patch(
            "app.services.catalogue_route_geometry_service.get_persisted_catalogue_route_geometry",
            return_value=dict(bad),
        ):
            res = get_train_matched_route_geometry(db, "82501", "2026-12-23")

        db.execute.assert_called_once()
        self.assertFalse(res["geometry_available"])
        self.assertEqual(res["failure_reason"], "INSUFFICIENT_LOCATED_STOPS")
        self.assertEqual(res["geometry_quality"], "UNAVAILABLE")
        self.assertEqual(res["journey_date"], "2026-12-23")

    def test_zero_stop_catalogue_stub_does_not_persist_unavailable_record(self):
        db = MagicMock()
        cat_res = MagicMock()
        cat_res.scalar_one_or_none.return_value = SimpleNamespace(id=5860, train_number="82501")
        stops_res = MagicMock()
        stops_res.all.return_value = []
        existing_complete_res = MagicMock()
        existing_complete_res.scalar_one_or_none.return_value = None
        db.execute.side_effect = [cat_res, stops_res, existing_complete_res]

        with patch(
            "app.services.catalogue_route_geometry_service.ensure_catalogue_route_geometry_table"
        ):
            res = compute_and_persist_catalogue_route_geometry(db, "82501", commit=True)

        self.assertFalse(res["geometry_available"])
        self.assertEqual(res["total_stops"], 0)
        self.assertEqual(res["failure_reason"], "INSUFFICIENT_LOCATED_STOPS")
        db.add.assert_not_called()
        db.flush.assert_not_called()
        db.commit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
