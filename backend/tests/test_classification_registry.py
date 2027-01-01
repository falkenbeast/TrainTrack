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

    def test_categories_map_api_complete_and_db_resilient(self):
        from fastapi.testclient import TestClient
        from app.main import app
        from app.services.train_service import get_verified_category_map

        # Direct call without DB must still serve every verified registry entry with full metadata
        reg_only = get_verified_category_map(None, compact=True)
        self.assertGreaterEqual(len(reg_only), 16051)
        for tn in (
            "00132", "02423", "12122", "22330", "27421", "40001", "11031",
            "22075", "22076", "07126", "47222", "96655", "65103", "67223",
            "74009", "31240", "52546", "01149", "68768",
            "00454", "08245", "09707", "13265", "14502", "14656", "14812",
            "15317", "15318", "15677", "16237", "16238", "16243", "16244",
            "16249", "16250", "16275", "16276", "16379", "17081", "17689",
            "18062", "26407", "26655", "26656", "26659", "26903", "33864",
            "33868", "34559", "35026", "56215", "61629", "63278", "64635",
            "64636", "64637", "65140", "66074", "77653",
        ):
            self.assertIn(tn, reg_only, tn)
            entry = reg_only[tn]
            self.assertIn(entry["category"], APPROVED_CATEGORIES)
            self.assertEqual(entry["display_category"], entry["category"])
            self.assertTrue(entry["service_type"])
            self.assertTrue(entry["classification_source"])
            self.assertTrue(entry["verification_status"])
            self.assertTrue(entry["confidence"])
        self.assertEqual(reg_only["26407"]["category"], "Vande Bharat")
        self.assertEqual(reg_only["26659"]["category"], "Vande Bharat")
        self.assertEqual(reg_only["16379"]["category"], "Jan Shatabdi")
        self.assertEqual(reg_only["15677"]["category"], "Jan Shatabdi")
        self.assertEqual(reg_only["08245"]["category"], "Superfast Express")
        self.assertEqual(reg_only["09707"]["category"], "Superfast Express")
        self.assertEqual(reg_only["16237"]["category"], "Express")
        self.assertEqual(reg_only["77653"]["service_type"], "DEMU")
        self.assertEqual(reg_only["68768"]["category"], "Others")
        self.assertEqual(reg_only["68768"]["service_type"], "MEMU")
        self.assertEqual(reg_only["68768"]["train_name"], "Raipur - Rowghat MEMU")
        self.assertEqual(reg_only["22075"]["category"], "Express")
        self.assertEqual(reg_only["22075"]["service_type"], "Amrit Bharat Express")
        self.assertEqual(reg_only["07126"]["category"], "Others")
        self.assertEqual(reg_only["47222"]["service_type"], "Suburban MMTS Local")
        self.assertEqual(reg_only["96655"]["service_type"], "Suburban EMU Local")

        client = TestClient(app)
        resp = client.get("/api/v1/trains/categories/map?compact=true")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["success"])
        self.assertTrue(body["registry_ready"])
        self.assertIn("registry_version", body)
        self.assertIn("color_palette", body)
        self.assertEqual(len(body["color_palette"]), 9)
        self.assertEqual(body["readiness"]["invalid_count"], 0)
        self.assertGreaterEqual(body["count"], 16051)
        self.assertEqual(body["registry_version"], "2027.01.6")
        self.assertIn(body.get("source"), ("db+registry", "registry_only"))
        self.assertEqual(body["data"]["12122"]["category"], "Sampark Kranti")
        self.assertEqual(body["data"]["12122"]["category_color"], "#E6FF00")
        self.assertEqual(body["data"]["22330"]["category"], "Express")
        self.assertEqual(body["data"]["22330"]["category_color"], "#FF5EC4")
        self.assertEqual(body["data"]["27421"]["service_type"], "Vande Bharat Sleeper")
        self.assertIn("00132", body["data"])
        self.assertEqual(body["data"]["00132"]["category_color"], "#FF7043")

    def test_batch_classification_endpoint_completeness_and_no_guessing(self):
        from fastapi.testclient import TestClient
        from app.main import app

        client = TestClient(app)
        # Complete known batch including leading zeros
        ok_resp = client.post(
            "/api/v1/trains/classify/batch",
            json={"train_numbers": ["00132", "02423", "12122", "22330", "12301"]},
        )
        self.assertEqual(ok_resp.status_code, 200)
        ok_body = ok_resp.json()
        self.assertTrue(ok_body["success"])
        self.assertTrue(ok_body["registry_ready"])
        self.assertTrue(ok_body["all_resolved"])
        self.assertEqual(ok_body["classified_count"], 5)
        self.assertEqual(ok_body["unresolved_count"], 0)
        self.assertEqual(ok_body["classifications"]["02423"]["category"], "Rajdhani")
        self.assertEqual(ok_body["classifications"]["02423"]["category_color"], "#F5222D")

        # Unknown train MUST be reported unresolved (never guessed as Others/Express)
        inc_resp = client.post(
            "/api/v1/trains/classify/batch",
            json={"train_numbers": ["12301", "99991", "BAD"]},
        )
        self.assertEqual(inc_resp.status_code, 200)
        inc_body = inc_resp.json()
        self.assertFalse(inc_body["all_resolved"])
        self.assertEqual(inc_body["classified_count"], 1)
        self.assertEqual(inc_body["unresolved_count"], 1)
        self.assertEqual(inc_body["unresolved_train_numbers"], ["99991"])
        self.assertEqual(inc_body["invalid_train_numbers"], ["BAD"])
        self.assertNotIn("99991", inc_body["classifications"])

    def test_corrupt_registry_fails_explicitly_with_503(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from app.main import app

        client = TestClient(app)
        with patch(
            "app.services.train_classification_service.load_classification_registry_with_meta",
            side_effect=RuntimeError("registry missing"),
        ):
            r_map = client.get("/api/v1/trains/categories/map?compact=true")
            self.assertEqual(r_map.status_code, 503)
            r_batch = client.post("/api/v1/trains/classify/batch", json={"train_numbers": ["12301"]})
            self.assertEqual(r_batch.status_code, 503)

    def test_service_identity_renumbering_and_reused_number_isolation(self):
        from fastapi.testclient import TestClient
        from app.main import app
        from app.services.train_identity_service import resolve_service_identity

        # Bidirectional renumbering: Ernad Express (16605 -> 16237 eff. 2027-01-01)
        new_id = resolve_service_identity("16237", as_of_date="2027-01-01")
        old_id = resolve_service_identity("16605", as_of_date="2026-12-30")
        self.assertEqual(new_id["service_identity"], "SVC_SR_ERANAD_EXP_DN")
        self.assertEqual(old_id["service_identity"], "SVC_SR_ERANAD_EXP_DN")
        self.assertFalse(new_id["is_historical_alias"])
        self.assertTrue(old_id["is_historical_alias"])
        self.assertEqual(old_id["current_train_number"], "16237")
        self.assertEqual(new_id["historical_numbers"][0]["train_number"], "16605")

        # Jan Shatabdi renumbering: 12081 -> 16379
        js_new = resolve_service_identity("16379", as_of_date="2027-01-01")
        self.assertEqual(js_new["category"], "Jan Shatabdi")
        self.assertEqual(js_new["historical_numbers"][0]["train_number"], "12081")

        # Reused number MUST stay isolated across distinct services (14812)
        hdp_ju = resolve_service_identity("14812", as_of_date="2027-01-01")
        dee_sikr = resolve_service_identity("14812", as_of_date="2024-06-01")
        self.assertTrue(hdp_ju["reused_number_collision"])
        self.assertNotEqual(hdp_ju["service_identity"], dee_sikr["service_identity"])
        self.assertEqual(hdp_ju["service_identity"], "SVC_NWR_HDP_JU_EXP")
        self.assertEqual(dee_sikr["service_identity"], "SVC_NWR_DEE_SIKR_EXP_LEGACY")

        # API endpoint check
        client = TestClient(app)
        resp = client.get("/api/v1/trains/16237/identity?as_of_date=2027-01-01")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["has_alias_history"])
        self.assertEqual(resp.json()["data"]["service_identity"], "SVC_SR_ERANAD_EXP_DN")

    def test_exp_abbreviation_token_matching_false_positives_and_priority(self):
        # EXP / EXPRESS and punctuated variants -> Express (#FF5EC4)
        for name in (
            "EXP",
            "EXP.",
            "INTERCITY EXP",
            "PASSENGER EXP",
            "PASSENGER/EXP",
            "MAIL EXP",
            "INTERCITY-EXP",
            "MAIL/EXP",
            "EXPRESS",
            "Deccan Express",
        ):
            res = classify_train_by_name(name)
            self.assertEqual(res.category_name, "Express", name)
            self.assertEqual(res.category_color, "#FF5EC4", name)

        # SF EXP / SF-EXP / SFEXP / SUPERFAST EXP / SUPERFAST EXPRESS -> Superfast Express (#00C2A8)
        for name in (
            "SF EXP",
            "SF-EXP",
            "SF/EXP",
            "SF_EXP",
            "SF.EXP",
            "SF-EXP.",
            "S.F.EXP",
            "S.F.-EXP",
            "SFEXP",
            "SFEXPRESS",
            "CHENNAI SF EXP",
            "HOWRAH SF-EXP",
            "MUMBAI SFEXP",
            "DELHI SUPERFAST EXP",
            "DELHI SUPER FAST EXP",
            "DELHI SUPERFAST-EXP",
            "DELHI SUPER-FAST EXP",
            "MUMBAI SUPERFAST EXPRESS",
            "Example S.F. Express",
        ):
            res = classify_train_by_name(name)
            self.assertEqual(res.category_name, "Superfast Express", name)
            self.assertEqual(res.category_color, "#00C2A8", name)

        # Negated SF and unrelated SF-prefixed codes must resolve to Express, NOT Superfast
        for name in (
            "NON-SF EXP",
            "NON-SUPERFAST EXP",
            "MYSORE - SFG EXP",
            "SFD EXPRESS",
        ):
            res = classify_train_by_name(name)
            self.assertEqual(res.category_name, "Express", name)
            self.assertEqual(res.category_color, "#FF5EC4", name)

        # Ambiguous conflicting keywords preserve highest priority while flagging conflict
        raj_sf = classify_train_by_name("RAJDHANI SF EXP")
        self.assertEqual(raj_sf.category_name, "Rajdhani")
        self.assertTrue(raj_sf.has_conflict)

        # False positives containing substring "exp" or "sf" MUST NOT match Express or Superfast Express
        for name in (
            "EXPORT SHUTTLE",
            "EXPERIMENT SPECIAL",
            "EXPERT LOCAL",
            "EXPLORER MEMU",
            "COMPLEX PASSENGER",
            "EXPECTED DEMU",
            "INDEX LOCAL",
            "EXP123 SPECIAL",
            "SAFETY SPECIAL",
            "TRANSFER LOCAL",
            "SATISFACTION MEMU",
            "MYSF PASSENGER",
            "SF123 LOCAL",
            "CLASSIFICATION DEMO",
        ):
            res = classify_train_by_name(name)
            self.assertEqual(res.category_name, "Others", name)

        # Higher-priority categories MUST win over EXP and SF
        for name, expected in (
            ("HOWRAH RAJDHANI EXP", "Rajdhani"),
            ("BHOPAL SHATABDI EXP", "Shatabdi"),
            ("ERNAKULAM JAN SHATABDI EXP", "Jan Shatabdi"),
            ("SEALDAH DURONTO EXP", "Duronto"),
            ("VANDE BHARAT EXP", "Vande Bharat"),
            ("MP SAMPARK KRANTI EXP", "Sampark Kranti"),
            ("CHENNAI SF EXP", "Superfast Express"),
            ("MUMBAI SUPERFAST EXP", "Superfast Express"),
        ):
            res = classify_train_by_name(name)
            self.assertEqual(res.category_name, expected, name)

        # Explicit higher-priority verified record wins over EXP/SF in name
        verified_override = classify_train(
            train_number="12301",
            train_name="HOWRAH SFEXP",
            curated_record={
                "category": "Rajdhani",
                "confidence": "HIGH",
                "service_status": "ACTIVE",
            },
        )
        self.assertEqual(verified_override.category_name, "Rajdhani")


if __name__ == "__main__":
    unittest.main()
