"""
Controlled CLI for building, analyzing, and verifying TrainTrack's
PostgreSQL/PostGIS railway network topology.

Usage:
    python scripts/build_railway_topology.py --mode dry-run
    python scripts/build_railway_topology.py --mode analyze
    python scripts/build_railway_topology.py --mode build
    python scripts/build_railway_topology.py --mode verify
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
from app.services.topology_service import run_topology_analysis  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build or analyze TrainTrack railway network topology."
    )
    parser.add_argument(
        "--mode",
        choices=("dry-run", "analyze", "build", "verify"),
        default="dry-run",
        help="Execution mode (default: dry-run).",
    )
    args = parser.parse_args()

    with SessionLocal() as db:
        result = run_topology_analysis(db, mode=args.mode)

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
