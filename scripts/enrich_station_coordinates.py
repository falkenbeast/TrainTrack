"""
Audit and enrich missing Indian Railway station coordinates in PostgreSQL
using verified cross-table matching (no fabricated coordinates).

Usage:
    python scripts/enrich_station_coordinates.py --dry-run
    python scripts/enrich_station_coordinates.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal  # noqa: E402
from app.services.station_geolocation_service import (  # noqa: E402
    audit_station_coordinates,
    enrich_missing_station_coordinates,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Audit and enrich missing station coordinates in TrainTrack."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run resolution inside a rolled-back savepoint without committing changes.",
    )
    args = parser.parse_args()

    with SessionLocal() as db:
        pre_audit = audit_station_coordinates(db)
        enrichment = enrich_missing_station_coordinates(
            db,
            dry_run=args.dry_run,
            commit=not args.dry_run,
        )
        post_audit = audit_station_coordinates(db)

    output = {
        "dry_run": args.dry_run,
        "pre_audit": {
            "total_stations": pre_audit["total_stations"],
            "valid_coordinates_count": pre_audit["valid_coordinates_count"],
            "missing_coordinates_count": pre_audit["missing_coordinates_count"],
            "invalid_coordinates_count": pre_audit["invalid_coordinates_count"],
            "duplicate_station_codes": pre_audit["duplicate_station_codes"],
        },
        "enrichment": {
            "total_missing_checked": enrichment["total_missing_checked"],
            "resolved_count": enrichment["resolved_count"],
            "ambiguous_count": enrichment["ambiguous_count"],
            "unresolved_count": enrichment["unresolved_count"],
            "linked_infra_count": enrichment["linked_infra_count"],
            "by_source": enrichment["by_source"],
            "resolved_stations": enrichment["resolved_stations"],
            "ambiguous_stations": enrichment["ambiguous_stations"],
            "unresolved_stations": enrichment["unresolved_stations"],
        },
        "post_audit": {
            "total_stations": post_audit["total_stations"],
            "valid_coordinates_count": post_audit["valid_coordinates_count"],
            "missing_coordinates_count": post_audit["missing_coordinates_count"],
            "invalid_coordinates_count": post_audit["invalid_coordinates_count"],
            "duplicate_station_codes": post_audit["duplicate_station_codes"],
        },
    }
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
