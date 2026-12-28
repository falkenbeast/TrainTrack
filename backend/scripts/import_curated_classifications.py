"""
Idempotent CLI workflow to import/re-verify curated_train_classification
and print a reconciliation report against TrainCatalogue.

Usage:
    python -m scripts.import_curated_classifications
"""
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.database import SessionLocal
from app.services.curated_classification_service import (
    load_and_import_default_dataset,
    reconcile_curated_with_catalogue,
)


def main() -> None:
    with SessionLocal() as db:
        import_summary = load_and_import_default_dataset(db)
        reconciliation = reconcile_curated_with_catalogue(db)
        print(json.dumps({"import": import_summary, "reconciliation": reconciliation}, indent=2))


if __name__ == "__main__":
    main()
