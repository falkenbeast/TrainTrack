import argparse
import json
import math
from pathlib import Path
import sys
from typing import Any, Iterable

from geoalchemy2.elements import WKBElement
from shapely.geometry import LineString, MultiLineString, Point, Polygon
from shapely.wkb import dumps as wkb_dumps


PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal, dispose_engine  # noqa: E402
from app.services.infrastructure_service import (  # noqa: E402
    classify_osm_feature,
    classify_osm_track,
    link_infrastructure_to_stations,
    upsert_infrastructure_features_batch,
    upsert_railway_tracks_batch,
    validate_and_normalize_geometry,
)
from app.services.station_geolocation_service import (  # noqa: E402
    bulk_import_station_coordinates,
)
from app.utils.ntes_normalizer import normalize_station_code  # noqa: E402


TRACK_GEOM_TYPES = {"LineString", "MultiLineString"}
FEATURE_GEOM_TYPES = {"Point", "LineString", "Polygon", "MultiPolygon"}


def _haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6371.0088
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def compute_linestring_length_km(geom: LineString | MultiLineString) -> float:
    """Compute approximate geodesic length in km for LineString / MultiLineString."""
    if isinstance(geom, LineString):
        coords = list(geom.coords)
        return sum(
            _haversine_km(coords[i][0], coords[i][1], coords[i + 1][0], coords[i + 1][1])
            for i in range(len(coords) - 1)
        )
    if isinstance(geom, MultiLineString):
        return sum(compute_linestring_length_km(line) for line in geom.geoms)
    return 0.0


def _extract_station_code(tags: dict[str, Any]) -> str | None:
    for key in ("station_code", "railway:ref", "ref", "code"):
        val = tags.get(key)
        if val:
            norm = normalize_station_code(str(val))
            if norm and len(norm) <= 10 and norm.isalnum():
                return norm
    return None


def _build_metadata(tags: dict[str, Any], exclude: set[str]) -> dict[str, Any] | None:
    meta = {k: v for k, v in tags.items() if k not in exclude and v is not None}
    return meta or None


def _to_wkb_element(geom: Any) -> WKBElement:
    return WKBElement(wkb_dumps(geom), srid=4326)


def iter_geojson_features(file_path: Path) -> Iterable[tuple[str, dict[str, Any], dict[str, Any]]]:
    """Yield (source_feature_id, properties, geometry_dict) from a GeoJSON FeatureCollection."""
    data = json.loads(file_path.read_text(encoding="utf-8"))
    if data.get("type") != "FeatureCollection":
        raise ValueError("GeoJSON root must be a FeatureCollection.")

    for idx, feat in enumerate(data.get("features") or []):
        props = dict(feat.get("properties") or {})
        fid = str(
            feat.get("id")
            or props.get("source_feature_id")
            or props.get("@id")
            or props.get("osm_id")
            or f"feature/{idx}"
        )
        geom = feat.get("geometry")
        yield fid, props, geom


def iter_osm_pbf_features(
    file_path: Path,
) -> Iterable[tuple[str, dict[str, Any], dict[str, Any]]]:
    """
    Two-pass C++-filtered streaming extractor for railway=* nodes and ways from an .osm.pbf file.
    Uses osmium.FileProcessor with KeyFilter + IdFilter so non-railway objects are skipped in C++.
    """
    import osmium  # noqa: PLC0415

    way_records: list[tuple[str, dict[str, Any], list[int], bool]] = []
    needed_node_ids: set[int] = set()
    node_features: list[tuple[str, dict[str, Any], dict[str, Any]]] = []

    fp1 = osmium.FileProcessor(str(file_path)).with_filter(
        osmium.filter.KeyFilter("railway")
    )
    for obj in fp1:
        if obj.is_node():
            if not obj.location.valid():
                continue
            tags = {t.k: t.v for t in obj.tags}
            if not classify_osm_feature(tags):
                continue
            node_features.append(
                (
                    f"node/{obj.id}",
                    tags,
                    {
                        "type": "Point",
                        "coordinates": [float(obj.location.lon), float(obj.location.lat)],
                    },
                )
            )
        elif obj.is_way():
            tags = {t.k: t.v for t in obj.tags}
            if classify_osm_track(tags) is None and classify_osm_feature(tags) is None:
                continue
            refs = [int(nr.ref) for nr in obj.nodes]
            if len(refs) < 2:
                continue
            needed_node_ids.update(refs)
            way_records.append((f"way/{obj.id}", tags, refs, obj.is_closed()))

    node_coords: dict[int, list[float]] = {}
    if needed_node_ids:
        fp2 = (
            osmium.FileProcessor(str(file_path))
            .with_filter(osmium.filter.EntityFilter(osmium.osm.NODE))
            .with_filter(osmium.filter.IdFilter(needed_node_ids))
        )
        for obj in fp2:
            if obj.location.valid():
                node_coords[obj.id] = [float(obj.location.lon), float(obj.location.lat)]

    for item in node_features:
        yield item

    for fid, tags, refs, is_closed in way_records:
        coords = [node_coords[r] for r in refs if r in node_coords]
        if len(coords) < 2:
            continue
        is_track = classify_osm_track(tags) is not None
        is_feat = classify_osm_feature(tags) is not None
        if not is_track and is_feat and is_closed and len(coords) >= 4:
            if coords[0] != coords[-1]:
                coords.append(coords[0])
            geom: dict[str, Any] = {"type": "Polygon", "coordinates": [coords]}
        else:
            geom = {"type": "LineString", "coordinates": coords}
        yield fid, tags, geom


def iter_vector_features(
    file_path: Path,
) -> Iterable[tuple[str, dict[str, Any], dict[str, Any]]]:
    """Dispatch input file parsing by extension (.osm.pbf, .geojson, .json, .gpkg, .shp)."""
    suffix = file_path.suffix.lower()
    if file_path.name.lower().endswith(".osm.pbf"):
        return iter_osm_pbf_features(file_path)
    if suffix in {".geojson", ".json"}:
        return iter_geojson_features(file_path)
    if suffix in {".gpkg", ".shp"}:
        try:
            import pyogrio  # type: ignore  # noqa: PLC0415
        except ImportError as exc:
            raise RuntimeError(
                f"Reading {suffix} files requires 'pyogrio' to be installed."
            ) from exc
        df = pyogrio.read_dataframe(file_path)
        items: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
        for idx, row in df.iterrows():
            geom_obj = row.get("geometry")
            props = {k: v for k, v in row.items() if k != "geometry"}
            fid = str(props.get("source_feature_id") or props.get("id") or f"row/{idx}")
            items.append((fid, props, geom_obj.__geo_interface__ if geom_obj else None))
        return items
    raise ValueError(f"Unsupported input format: {file_path}")


def run_infrastructure_import(
    input_path: Path | None,
    *,
    source_name: str = "openstreetmap",
    datameet_stations_path: Path | None = None,
    dry_run: bool = False,
    batch_size: int = 1000,
    limit: int | None = None,
) -> dict[str, Any]:
    """
    Validate, classify, deduplicate, and import railway infrastructure into PostgreSQL.
    """
    summary: dict[str, Any] = {
        "dry_run": dry_run,
        "source_name": source_name,
        "datameet_stations": None,
        "tracks_processed": 0,
        "tracks_by_type": {},
        "features_processed": 0,
        "features_by_type": {},
        "duplicates_skipped": 0,
        "invalid_geometries": 0,
        "unclassified_skipped": 0,
        "station_linking": None,
    }

    db = SessionLocal()
    try:
        # 1. Optional DataMeet station enrichment (preserves existing verified coords)
        if datameet_stations_path and datameet_stations_path.exists():
            from scripts.import_stations import (  # noqa: PLC0415
                load_station_records_from_geojson,
            )

            records = load_station_records_from_geojson(datameet_stations_path)
            if not dry_run:
                dm_result = bulk_import_station_coordinates(
                    db,
                    records,
                    dry_run=False,
                    overwrite_existing=False,
                )
                # Also create missing DataMeet stations so national station coverage exists
                summary["datameet_stations"] = dm_result
                db.commit()
            else:
                summary["datameet_stations"] = bulk_import_station_coordinates(
                    db,
                    records,
                    dry_run=True,
                    overwrite_existing=False,
                )

        if input_path is None:
            return summary

        seen_tracks: set[str] = set()
        seen_features: set[str] = set()
        track_batch: list[dict[str, Any]] = []
        feature_batch: list[dict[str, Any]] = []

        total_seen = 0
        for fid, tags, geom_dict in iter_vector_features(input_path):
            if limit is not None and total_seen >= limit:
                break
            total_seen += 1

            track_type = classify_osm_track(tags)
            feature_type = classify_osm_feature(tags)

            if track_type:
                if fid in seen_tracks:
                    summary["duplicates_skipped"] += 1
                    continue
                geom, err = validate_and_normalize_geometry(
                    geom_dict, allowed_types=TRACK_GEOM_TYPES
                )
                if err or geom is None:
                    summary["invalid_geometries"] += 1
                    continue

                seen_tracks.add(fid)
                length_km = round(compute_linestring_length_km(geom), 4)
                track_batch.append(
                    {
                        "source_name": source_name,
                        "source_feature_id": fid[:100],
                        "track_type": track_type,
                        "usage": (str(tags.get("usage"))[:40] if tags.get("usage") else None),
                        "service": (
                            str(tags.get("service"))[:40] if tags.get("service") else None
                        ),
                        "gauge": (str(tags.get("gauge"))[:30] if tags.get("gauge") else None),
                        "electrified": (
                            str(tags.get("electrified"))[:30]
                            if tags.get("electrified")
                            else None
                        ),
                        "name": (str(tags.get("name"))[:200] if tags.get("name") else None),
                        "operator": (
                            str(tags.get("operator"))[:100]
                            if tags.get("operator")
                            else None
                        ),
                        "state": (
                            str(tags.get("addr:state") or tags.get("state"))[:80]
                            if (tags.get("addr:state") or tags.get("state"))
                            else None
                        ),
                        "length_km": length_km,
                        "geometry": _to_wkb_element(geom),
                        "metadata_json": _build_metadata(
                            tags,
                            {"railway", "usage", "service", "gauge", "electrified", "name", "operator"},
                        ),
                        "data_quality_status": "VERIFIED",
                    }
                )
                summary["tracks_processed"] += 1
                summary["tracks_by_type"][track_type] = (
                    summary["tracks_by_type"].get(track_type, 0) + 1
                )

                if not dry_run and len(track_batch) >= batch_size:
                    upsert_railway_tracks_batch(db, track_batch)
                    db.commit()
                    track_batch.clear()
                elif dry_run and len(track_batch) >= batch_size:
                    track_batch.clear()

            elif feature_type:
                if fid in seen_features:
                    summary["duplicates_skipped"] += 1
                    continue
                geom, err = validate_and_normalize_geometry(
                    geom_dict, allowed_types=FEATURE_GEOM_TYPES
                )
                if err or geom is None:
                    summary["invalid_geometries"] += 1
                    continue

                seen_features.add(fid)
                centroid = geom.centroid
                st_code = _extract_station_code(tags)
                feature_batch.append(
                    {
                        "source_name": source_name,
                        "source_feature_id": fid[:100],
                        "feature_type": feature_type,
                        "railway_classification": str(tags.get("railway"))[:50],
                        "name": (str(tags.get("name"))[:200] if tags.get("name") else None),
                        "station_code": st_code,
                        "station_id": None,
                        "state": (
                            str(tags.get("addr:state") or tags.get("state"))[:80]
                            if (tags.get("addr:state") or tags.get("state"))
                            else None
                        ),
                        "geometry": _to_wkb_element(geom),
                        "centroid_lat": round(float(centroid.y), 6),
                        "centroid_lon": round(float(centroid.x), 6),
                        "metadata_json": _build_metadata(tags, {"railway", "name"}),
                        "data_quality_status": "VERIFIED",
                    }
                )
                summary["features_processed"] += 1
                summary["features_by_type"][feature_type] = (
                    summary["features_by_type"].get(feature_type, 0) + 1
                )

                if not dry_run and len(feature_batch) >= batch_size:
                    upsert_infrastructure_features_batch(db, feature_batch)
                    db.commit()
                    feature_batch.clear()
                elif dry_run and len(feature_batch) >= batch_size:
                    feature_batch.clear()
            else:
                summary["unclassified_skipped"] += 1

        if not dry_run:
            if track_batch:
                upsert_railway_tracks_batch(db, track_batch)
            if feature_batch:
                upsert_infrastructure_features_batch(db, feature_batch)
            db.commit()

            summary["station_linking"] = link_infrastructure_to_stations(db)
            db.commit()
        else:
            db.rollback()

        return summary
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Import Indian Railway infrastructure into TrainTrack PostGIS."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Path to .osm.pbf, .geojson, .gpkg, or .shp file.",
    )
    parser.add_argument(
        "--source-name",
        default="openstreetmap",
        help="Source identifier stored in source_name (default: openstreetmap).",
    )
    parser.add_argument(
        "--datameet-stations",
        type=Path,
        default=BACKEND_DIR / "data" / "datameet_stations.geojson",
        help="Optional DataMeet stations GeoJSON path.",
    )
    parser.add_argument(
        "--skip-datameet-stations",
        action="store_true",
        help="Skip DataMeet station coordinate enrichment.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and classify without modifying PostgreSQL.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=1000,
        help="Database upsert batch size (default: 1000).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional limit on number of input features processed.",
    )
    args = parser.parse_args()

    try:
        dm_path = None if args.skip_datameet_stations else args.datameet_stations
        result = run_infrastructure_import(
            args.input,
            source_name=args.source_name,
            datameet_stations_path=dm_path,
            dry_run=args.dry_run,
            batch_size=args.batch_size,
            limit=args.limit,
        )
        print(json.dumps(result, indent=2))
        return 0
    finally:
        dispose_engine()


if __name__ == "__main__":
    raise SystemExit(main())
