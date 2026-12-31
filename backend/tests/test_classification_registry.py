"""
Comprehensive regression & independent accuracy tests for TrainTrack's
persistent train classification registry and classification rules.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.train_classification_service import (
    APPROVED_CATEGORIES,
    classify_train,
    classify_train_by_name,
    load_classification_registry,
)
from scripts.evaluate_classification_accuracy import evaluate

DATA_DIR = BACKEND_ROOT / "data"
REGISTRY_PATH = DATA_DIR / "train_classification_registry.json"
GOLD_PATH = DATA_DIR / "validation_classification_gold.json"


class TestClassificationRegistryAndRules(unittest.TestCase):
    def test_all_nine_categories_have_unique_colors(self):
        self.assertEqual(len(APPROVED_CATEGORIES), 9)
        colors = set()
        for cat in APPROVED_CATEGORIES:
            res = classify_train_by_name(f"Test {cat}" if cat != "Others" else "Local DEMU")
            if cat != "Others":
                self.assertEqual(res.category_name, cat)
            self.assertRegex(res.category_color, r"^#[0-9A-Fa-f]{6}$")
            colors.add(res.category_color.upper())
        self.assertEqual(len(colors), 9)

    def test_sampark_kranti_abbreviations_recognized(self):
        for name in (
            "DELHI H NIZAMUDDIN - JABALPUR S Kranti Exp",
            "JABALPUR - DELHI H NIZAMUDDIN S. Kranti Exp",
            "Madurai - H. Nizamuddin Tamil Nadu S Kranti",
            "Andhra Pradesh Sampark Kranti Express",
        ):
            res = classify_train_by_name(name)
            self.assertEqual(res.category_name, "Sampark Kranti", name)

    def test_stale_discontinued_flag_does_not_force_named_trains_to_others(self):
        # 05697 Hill Queen Express, 02423 Dibrugarh Guwahati Rajdhani Express
        hill_queen = classify_train(train_number="05697", train_name="Hill Queen Express")
        self.assertEqual(hill_queen.category_name, "Express")
        self.assertTrue(hill_queen.has_conflict)

        rajdhani = classify_train(
            train_number="02423", train_name="Dibrugarh Guwahati Rajdhani Express"
        )
        self.assertEqual(rajdhani.category_name, "Rajdhani")
        self.assertTrue(rajdhani.has_conflict)

    def test_legacy_ir_timetable_verified_others_upgrades_to_express(self):
        for tn, nm in (
            ("12235", "Madhupur - Anand Vihar Terminal Humsafar Express"),
            ("12236", "Anand Vihar Terminal - Madhupur Humsafar Express"),
            ("12435", "Jaynagar - Anand Vihar Terminal Garib Rath Express"),
            ("12436", "Anand Vihar Terminal - Jaynagar Garib Rath Express"),
            ("12349", "Godda - New Delhi Humsafar Express"),
        ):
            res = classify_train(train_number=tn, train_name=nm)
            self.assertEqual(res.category_name, "Express", f"{tn}: {nm}")

    def test_missing_name_does_not_invent_express(self):
        res = classify_train_by_name("", train_number="12999")
        self.assertTrue(res.name_missing)
        self.assertEqual(res.category_name, "Others")
        self.assertEqual(res.classification_method, "NAME_MISSING_FALLBACK")

    def test_registry_schema_and_auditability(self):
        self.assertTrue(REGISTRY_PATH.exists())
        payload = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        self.assertIn("classification_version", payload)
        self.assertIn("records", payload)
        self.assertIn("summary", payload)
        self.assertIn("unverified_live_train_numbers", payload)
        self.assertEqual(payload["summary"]["live_snapshot_coverage_pct"], 100.0)
        self.assertEqual(payload["summary"]["live_snapshot_unverified"], 0)
        self.assertEqual(len(payload["unverified_live_train_numbers"]), 0)

        required_fields = {
            "train_number",
            "service_identity",
            "service_type",
            "display_category",
            "category",
            "evidence_source",
            "evidence_reference",
            "verification_status",
            "confidence",
            "last_verified_at",
            "classification_version",
        }
        for tn, rec in payload["records"].items():
            self.assertTrue(required_fields.issubset(rec.keys()), f"Missing fields for {tn}")
            self.assertEqual(rec["display_category"], rec["category"], f"Category mismatch for {tn}")
            if rec["verification_status"] == "UNVERIFIED":
                self.assertIsNone(rec["category"], f"Unverified train {tn} must not silently become Others")
            else:
                self.assertIn(rec["category"], APPROVED_CATEGORIES, f"Invalid category for {tn}")

    def test_new_vande_bharat_sleeper_and_supplemental_evidence(self):
        loaded = load_classification_registry()
        for tn in ("27421", "27422", "27651", "27652"):
            self.assertEqual(loaded[tn]["category"], "Vande Bharat", tn)
            self.assertEqual(loaded[tn]["service_type"], "Vande Bharat Sleeper", tn)
        self.assertEqual(loaded["150351"]["category"], "Sampark Kranti")
        self.assertEqual(loaded["150131"]["category"], "Express")
        self.assertEqual(loaded["15577"]["category"], "Express")
        self.assertEqual(loaded["14693"]["service_type"], "Garib Rath Express")
        self.assertEqual(loaded["14693"]["category"], "Express")
        self.assertEqual(loaded["91000"]["service_type"], "Suburban EMU Local")
        self.assertEqual(loaded["91000"]["category"], "Others")
        self.assertEqual(loaded["68804"]["service_type"], "MEMU")
        self.assertEqual(loaded["77624"]["service_type"], "DEMU")

    def test_registry_loader_excludes_unverified(self):
        loaded = load_classification_registry()
        self.assertGreater(len(loaded), 7000)
        for tn, rec in loaded.items():
            self.assertNotEqual(rec["verification_status"], "UNVERIFIED", tn)
            self.assertIn(rec["category"], APPROVED_CATEGORIES, tn)

    def test_verified_reclassifications_present_in_registry(self):
        loaded = load_classification_registry()
        expected = {
            "12461": "Vande Bharat",
            "12462": "Vande Bharat",
            "22447": "Vande Bharat",
            "22926": "Vande Bharat",
            "12243": "Shatabdi",
            "12277": "Shatabdi",
            "12278": "Shatabdi",
            "12037": "Jan Shatabdi",
            "12038": "Jan Shatabdi",
            "12121": "Sampark Kranti",
            "12122": "Sampark Kranti",
            "12275": "Express",
            "12276": "Express",
            "12583": "Superfast Express",
            "12584": "Superfast Express",
            "12651": "Sampark Kranti",
            "12652": "Sampark Kranti",
            "12707": "Sampark Kranti",
            "12708": "Sampark Kranti",
            "05697": "Express",
            "02423": "Rajdhani",
        }
        for tn, cat in expected.items():
            self.assertIn(tn, loaded, f"Missing {tn}")
            self.assertEqual(loaded[tn]["category"], cat, f"{tn} mismatch")

    def test_independent_validation_meets_97_percent_accuracy(self):
        self.assertTrue(GOLD_PATH.exists())
        reg_report = evaluate(use_registry_lookup=True)
        cls_report = evaluate(use_registry_lookup=False)
        self.assertGreaterEqual(reg_report["total_gold"], 500)
        self.assertGreaterEqual(reg_report["accuracy_pct"], 97.0, reg_report["errors"])
        self.assertGreaterEqual(cls_report["accuracy_pct"], 97.0, cls_report["errors"])
        # Ensure every single approved category is represented in the gold set
        for cat in APPROVED_CATEGORIES:
            self.assertGreater(reg_report["per_category"][cat]["support"], 0, cat)


if __name__ == "__main__":
    unittest.main()
