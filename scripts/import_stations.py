import argparse
import csv
import json
from pathlib import Path
import sys
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal, dispose_engine  # noqa: E402
from app.services.station_geolocation_service import (  # noqa: E402
    bulk_import_station_coordinates,
)


def load_station_records_from_csv(file_path: Path) -> list[dict[str, Any]]:
    """Parse station coordinate records from a CSV file."""
    with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        records: list[dict[str, Any]] = []
        for row in reader:
            records.append(
                {
                    "station_code": row.get("station_code") or row.get("code"),
                    "station_name": row.get("station_name") or row.get("name"),
                    "latitude": row.get("latitude") or row.get("lat"),
                    "longitude": row.get("longitude") or row.get("lon") or row.get("lng"),
                    "zone": row.get("zone"),
                    "state": row.get("state"),
                    "source": row.get("source"),
                }
            )
        return records


def load_station_records_from_geojson(file_path: Path) -> list[dict[str, Any]]:
    """Parse station coordinate records from a GeoJSON FeatureCollection."""
    data = json.loads(file_path.read_text(encoding="utf-8"))
    if data.get("type") != "FeatureCollection":
        raise ValueError("GeoJSON root must be a FeatureCollection.")

    records: list[dict[str, Any]] = []
    for feature in data.get("features") or []:
        props = feature.get("properties") or {}
        geom = feature.get("geometry") or {}
        coords = geom.get("coordinates") if geom.get("type") == "Point" else None
        lon = coords[0] if isinstance(coords, list) and len(coords) >= 2 else None
        lat = coords[1] if isinstance(coords, list) and len(coords) >= 2 else None

        records.append(
            {
                "station_code": props.get("station_code") or props.get("code"),
                "station_name": props.get("station_name") or props.get("name"),
                "latitude": lat,
                "longitude": lon,
                "zone": props.get("zone"),
                "state": props.get("state"),
                "source": props.get("source"),
            }
        )
    return records


def load_station_records(file_path: Path) -> list[dict[str, Any]]:
    suffix = file_path.suffix.lower()
    if suffix == ".csv":
        return load_station_records_from_csv(file_path)
    if suffix in {".geojson", ".json"}:
        return load_station_records_from_geojson(file_path)
    raise ValueError(f"Unsupported file extension '{suffix}'. Use .csv or .geojson.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Import verified Indian railway station coordinates into TrainTrack.",
    )
    parser.add_argument("--file", required=True, help="Path to CSV or GeoJSON file.")
    parser.add_argument("--dry-run", action="store_true", help="Validate without committing.")
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing verified station coordinates.",
    )
    parser.add_argument(
        "--create-missing",
        action="store_true",
        help="Create station rows for codes not yet in the database.",
    )
    parser.add_argument("--source", default=None, help="Coordinate source label.")
    args = parser.parse_args()

    file_path = Path(args.file)
    if not file_path.exists():
        print(f"Error: file not found: {file_path}", file=sys.stderr)
        return 2

    records = load_station_records(file_path)
    db = SessionLocal()
    try:
        summary = bulk_import_station_coordinates(
            db,
            records,
            dry_run=args.dry_run,
            overwrite_existing=args.overwrite,
            create_if_missing=args.create_missing,
            default_source=args.source,
            commit=True,
        )
    finally:
        db.close()
        dispose_engine()

    print("=== Station Coordinate Import Summary ===")
    for key in (
        "dry_run",
        "total_rows",
        "created",
        "updated",
        "skipped_existing",
        "skipped_missing",
        "skipped_duplicate",
        "conflicting",
        "invalid",
    ):
        print(f"{key}: {summary[key]}")
    if summary.get("suspicious"):
        print(f"suspicious_outside_india: {len(summary['suspicious'])}")
    if summary.get("conflicts"):
        print(f"conflicts_sample: {summary['conflicts'][:10]}")
    if summary["errors"]:
        print("Errors:")
        for err in summary["errors"][:20]:
            print(f"  - {err}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
