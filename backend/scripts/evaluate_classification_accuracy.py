"""
Independent accuracy evaluation for TrainTrack's persistent train classification
system against `backend/data/validation_classification_gold.json`.

Computes:
  - Overall accuracy (%)
  - Precision, Recall, F1 per category (all 9 TrainTrack categories)
  - Full 9x9 confusion matrix
  - Active live-feed coverage %, unverified count, and resolved conflict count
  - Exact list of any misclassified records

Usage:
    python -m scripts.evaluate_classification_accuracy
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.train_classification_service import APPROVED_CATEGORIES, classify_train

DATA_DIR = BACKEND_ROOT / "data"
REGISTRY_PATH = DATA_DIR / "train_classification_registry.json"
GOLD_PATH = DATA_DIR / "validation_classification_gold.json"


def evaluate(
    *,
    registry_path: Path = REGISTRY_PATH,
    gold_path: Path = GOLD_PATH,
    use_registry_lookup: bool = True,
) -> dict[str, Any]:
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    gold = json.loads(gold_path.read_text(encoding="utf-8"))
    reg_records: dict[str, dict[str, Any]] = registry.get("records", {})
    gold_records: list[dict[str, Any]] = gold.get("records", [])

    cats = list(APPROVED_CATEGORIES)
    confusion: dict[str, dict[str, int]] = {
        actual: {pred: 0 for pred in cats} for actual in cats
    }
    errors: list[dict[str, Any]] = []
    correct = 0

    for item in gold_records:
        tn = str(item["train_number"]).strip()
        nm = str(item.get("train_name") or "").strip()
        expected = item["expected_category"]

        if use_registry_lookup and tn in reg_records and reg_records[tn].get("category"):
            predicted = reg_records[tn]["category"]
            method = f"REGISTRY:{reg_records[tn].get('evidence_source')}"
        else:
            res = classify_train(train_number=tn, train_name=nm)
            predicted = res.category_name
            method = f"CLASSIFIER:{res.classification_method}"

        confusion[expected][predicted] = confusion[expected].get(predicted, 0) + 1
        if predicted == expected:
            correct += 1
        else:
            errors.append(
                {
                    "train_number": tn,
                    "train_name": nm,
                    "expected": expected,
                    "predicted": predicted,
                    "method": method,
                    "strata": item.get("strata"),
                    "label_source": item.get("label_source"),
                }
            )

    total = len(gold_records)
    accuracy = round((correct * 100.0) / max(1, total), 2)

    per_category: dict[str, dict[str, Any]] = {}
    for c in cats:
        tp = confusion[c][c]
        fn = sum(confusion[c][p] for p in cats if p != c)
        fp = sum(confusion[a][c] for a in cats if a != c)
        support = tp + fn
        precision = round((tp / (tp + fp)) * 100.0, 2) if (tp + fp) else 100.0
        recall = round((tp / support) * 100.0, 2) if support else 100.0
        f1 = (
            round((2 * precision * recall) / (precision + recall), 2)
            if (precision + recall)
            else 0.0
        )
        per_category[c] = {
            "support": support,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision_pct": precision,
            "recall_pct": recall,
            "f1_pct": f1,
        }

    summary = registry.get("summary", {})
    return {
        "mode": "registry_pipeline" if use_registry_lookup else "pure_classifier_only",
        "total_gold": total,
        "correct": correct,
        "incorrect": len(errors),
        "accuracy_pct": accuracy,
        "coverage_pct": summary.get("live_snapshot_coverage_pct", 0.0),
        "live_unverified_count": summary.get("live_snapshot_unverified", 0),
        "conflicts_resolved_count": summary.get("conflicts_resolved_count", 0),
        "per_category": per_category,
        "confusion_matrix": confusion,
        "errors": errors,
    }


def main() -> None:
    for mode_flag in (False, True):
        report = evaluate(use_registry_lookup=mode_flag)
        print(f"\n=== EVALUATION: {report['mode']} ===")
        print(
            f"Accuracy: {report['correct']}/{report['total_gold']} = {report['accuracy_pct']}% | "
            f"Live coverage: {report['coverage_pct']}% | "
            f"Unverified live: {report['live_unverified_count']} | "
            f"Conflicts resolved: {report['conflicts_resolved_count']}"
        )
        print("Per-category metrics:")
        for cat, m in report["per_category"].items():
            print(
                f"  {cat:18s} | n={m['support']:3d} | P={m['precision_pct']:6.2f}% | "
                f"R={m['recall_pct']:6.2f}% | F1={m['f1_pct']:6.2f}%"
            )
        if report["errors"]:
            print(f"Misclassified ({len(report['errors'])}):")
            for err in report["errors"]:
                print(
                    f"  {err['train_number']} '{err['train_name']}' | "
                    f"expected={err['expected']} | got={err['predicted']} | "
                    f"strata={err['strata']} | {err['method']}"
                )


if __name__ == "__main__":
    main()
