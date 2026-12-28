"""
Development diagnostic utility for TrainTrack's centralized name-based
train classification algorithm.

Usage:
    python -m scripts.diagnose_name_classification
"""
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.database import SessionLocal
from app.services.train_classification_service import generate_name_classification_diagnostics


def main() -> None:
    with SessionLocal() as db:
        report = generate_name_classification_diagnostics(db)
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
