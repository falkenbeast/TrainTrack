"""
Audit all active (RUNNING and YET_TO_START) TrainTrack journeys for
JourneyStop integrity, sequence validity, station foreign keys,
next-stop relationships, and station coordinate availability.

Usage:
    python scripts/audit_active_journeys.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal  # noqa: E402
from app.services.journey_stop_service import audit_active_journeys  # noqa: E402


def main() -> int:
    with SessionLocal() as db:
        report = audit_active_journeys(db)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
