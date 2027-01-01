"""
Comprehensive unit tests for TrainTrack's durable train service-identity and
effective-dated renumbering/alias architecture.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.train_identity_service import (
    resolve_classification_via_verified_alias,
    resolve_service_identity,
)


class TestTrainIdentityAndRenumbering(unittest.TestCase):
    def test_one_step_renumbering_and_effective_date_boundaries(self):
        # 16605 -> 16237 (Ernad Express) effective 2027-01-01
        before = resolve_service_identity("16605", as_of_date="2026-12-31")
        after_old = resolve_service_identity("16605", as_of_date="2027-01-01")
        after_new = resolve_service_identity("16237", as_of_date="2027-01-01")

        self.assertEqual(before["service_identity"], "SVC_SR_ERANAD_EXP_DN")
        self.assertTrue(before["is_active_on_date"])
        self.assertTrue(before["allow_classification_inheritance"])
        self.assertTrue(before["is_historical_alias"])
        self.assertEqual(before["current_train_number"], "16237")

        # Historical number must NOT be treated as active on/after renumbering date
        self.assertFalse(after_old["is_active_on_date"])
        self.assertFalse(after_old["allow_classification_inheritance"])
        self.assertIsNone(resolve_classification_via_verified_alias("16605", as_of_date="2027-01-01"))

        # New number active from 2027-01-01 onwards
        self.assertTrue(after_new["is_active_on_date"])
        self.assertFalse(after_new["is_historical_alias"])
        self.assertTrue(after_new["allow_classification_inheritance"])
        self.assertEqual(after_new["category"], "Express")

    def test_multiple_successive_renumberings_single_service(self):
        ledger = {
            "schema_version": "1.0",
            "services": [
                {
                    "service_identity": "SERVICE_12345",
                    "canonical_name": "Sample Express",
                    "category": "Express",
                    "service_type": "Express",
                    "assignments": [
                        {"train_number": "01234", "effective_from": None, "effective_to": "2022-12-31", "status": "SUPERSEDED", "verification_status": "VERIFIED", "confidence": "HIGH", "evidence_source": "TEST"},
                        {"train_number": "12345", "effective_from": "2023-01-01", "effective_to": "2026-12-31", "status": "SUPERSEDED", "verification_status": "VERIFIED", "confidence": "HIGH", "evidence_source": "TEST"},
                        {"train_number": "22345", "effective_from": "2027-01-01", "effective_to": None, "status": "CURRENT", "verification_status": "VERIFIED", "confidence": "HIGH", "evidence_source": "TEST"},
                    ],
                }
            ],
        }
        r0 = resolve_service_identity("01234", as_of_date="2021-06-01", ledger_override=ledger)
        r1 = resolve_service_identity("12345", as_of_date="2025-06-01", ledger_override=ledger)
        r2 = resolve_service_identity("22345", as_of_date="2027-01-01", ledger_override=ledger)
        self.assertEqual(r0["service_identity"], "SERVICE_12345")
        self.assertEqual(r1["service_identity"], "SERVICE_12345")
        self.assertEqual(r2["service_identity"], "SERVICE_12345")
        self.assertEqual(r0["current_train_number"], "22345")
        self.assertEqual([h["train_number"] for h in r2["historical_numbers"]], ["01234", "12345"])
        self.assertTrue(r0["allow_classification_inheritance"])
        self.assertTrue(r1["allow_classification_inheritance"])
        self.assertTrue(r2["allow_classification_inheritance"])

    def test_different_services_with_similar_names_stay_distinct(self):
        # 16237 (Ernad Express DN) vs 16238 (Ernad Express UP) vs 16249 (Parasuram DN)
        dn = resolve_service_identity("16237")
        up = resolve_service_identity("16238")
        self.assertNotEqual(dn["service_identity"], up["service_identity"])

    def test_reused_number_collision_isolation_and_unverified_alias_blocked(self):
        # Real reused number 14812
        modern = resolve_service_identity("14812", as_of_date="2027-01-01")
        legacy = resolve_service_identity("14812", as_of_date="2024-06-01")
        self.assertTrue(modern["reused_number_collision"])
        self.assertNotEqual(modern["service_identity"], legacy["service_identity"])

        # Synthetic UNVERIFIED alias & overlapping conflicting services must block inheritance
        conflict_ledger = {
            "schema_version": "1.0",
            "services": [
                {
                    "service_identity": "SVC_UNVERIFIED",
                    "canonical_name": "Unknown Train",
                    "category": "Rajdhani",
                    "service_type": "Rajdhani Express",
                    "assignments": [
                        {"train_number": "99001", "effective_from": "2027-01-01", "effective_to": None, "status": "CURRENT", "verification_status": "UNVERIFIED", "confidence": "LOW", "evidence_source": "RUMOR"}
                    ],
                },
                {
                    "service_identity": "SVC_CONFLICT_A",
                    "canonical_name": "Train A",
                    "category": "Express",
                    "service_type": "Express",
                    "assignments": [
                        {"train_number": "99002", "effective_from": "2026-01-01", "effective_to": None, "status": "CURRENT", "verification_status": "VERIFIED", "confidence": "HIGH", "evidence_source": "TEST"}
                    ],
                },
                {
                    "service_identity": "SVC_CONFLICT_B",
                    "canonical_name": "Train B",
                    "category": "Superfast Express",
                    "service_type": "Superfast Express",
                    "assignments": [
                        {"train_number": "99002", "effective_from": "2026-01-01", "effective_to": None, "status": "CURRENT", "verification_status": "VERIFIED", "confidence": "HIGH", "evidence_source": "TEST"}
                    ],
                },
            ],
        }
        unv = resolve_service_identity("99001", as_of_date="2027-01-01", ledger_override=conflict_ledger)
        self.assertFalse(unv["allow_classification_inheritance"])
        self.assertIsNone(unv["category"])
        self.assertIsNone(resolve_classification_via_verified_alias("99001", as_of_date="2027-01-01", ledger_override=conflict_ledger))

        conf = resolve_service_identity("99002", as_of_date="2027-01-01", ledger_override=conflict_ledger)
        self.assertTrue(conf["reused_number_collision"])
        self.assertTrue(conf["is_ambiguous"])
        self.assertFalse(conf["allow_classification_inheritance"])
        self.assertIsNone(conf["category"])

    def test_categories_map_carries_service_identity_metadata(self):
        from app.services.train_service import get_verified_category_map

        cat_map = get_verified_category_map(None, compact=True)
        self.assertEqual(cat_map["16237"]["service_identity"], "SVC_SR_ERANAD_EXP_DN")
        self.assertEqual(cat_map["16237"]["current_train_number"], "16237")
        self.assertFalse(cat_map["16237"]["is_historical_alias"])
        self.assertEqual(cat_map["16605"]["service_identity"], "SVC_SR_ERANAD_EXP_DN")
        self.assertEqual(cat_map["16605"]["current_train_number"], "16237")
        self.assertTrue(cat_map["16605"]["is_historical_alias"])
        self.assertEqual(cat_map["16379"]["service_identity"], "SVC_SR_CAN_TVC_JAN_SHATABDI")
        self.assertEqual(cat_map["12081"]["current_train_number"], "16379")

    def test_effective_dated_category_and_service_type_changes_preserve_history(self):
        ledger = {
            "schema_version": "1.0",
            "services": [
                {
                    "service_identity": "SVC_EXP_TO_SF",
                    "canonical_name": "Sample Coastal Service",
                    "category": "Superfast Express",
                    "service_type": "Superfast Express",
                    "assignments": [
                        {"train_number": "12991", "effective_from": None, "effective_to": None, "status": "CURRENT", "verification_status": "VERIFIED", "confidence": "HIGH", "evidence_source": "TEST"}
                    ],
                    "classification_history": [
                        {"category": "Express", "service_type": "Express", "effective_from": "2020-01-01", "effective_to": "2025-12-31", "status": "SUPERSEDED", "change_type": "CATEGORY_CHANGE", "verification_status": "VERIFIED", "confidence": "HIGH", "evidence_source": "TEST", "reason": "Prior Express service"},
                        {"category": "Superfast Express", "service_type": "Superfast Express", "effective_from": "2026-01-01", "effective_to": None, "status": "CURRENT", "change_type": "CATEGORY_CHANGE", "verification_status": "VERIFIED", "confidence": "HIGH", "evidence_source": "TEST", "reason": "Upgraded to Superfast"},
                        {"category": "Vande Bharat", "service_type": "Vande Bharat", "effective_from": "2027-06-01", "effective_to": None, "status": "PROPOSED", "change_type": "CATEGORY_CHANGE", "verification_status": "UNVERIFIED", "confidence": "LOW", "evidence_source": "RUMOR", "reason": "Unverified rumor"},
                    ],
                },
                {
                    "service_identity": "SVC_DURONTO_TO_EXP",
                    "canonical_name": "Sample Long Haul",
                    "category": "Express",
                    "service_type": "Express",
                    "assignments": [
                        {"train_number": "12992", "effective_from": None, "effective_to": None, "status": "CURRENT", "verification_status": "VERIFIED", "confidence": "HIGH", "evidence_source": "TEST"}
                    ],
                    "classification_history": [
                        {"category": "Duronto", "service_type": "Duronto Express", "effective_from": "2018-01-01", "effective_to": "2026-03-31", "status": "SUPERSEDED", "change_type": "CATEGORY_CHANGE", "verification_status": "VERIFIED", "confidence": "HIGH", "evidence_source": "TEST"},
                        {"category": "Express", "service_type": "Express", "effective_from": "2026-04-01", "effective_to": None, "status": "CURRENT", "change_type": "CATEGORY_CHANGE", "verification_status": "VERIFIED", "confidence": "HIGH", "evidence_source": "TEST"},
                    ],
                },
                {
                    "service_identity": "SVC_PASS_TO_MEMU",
                    "canonical_name": "Sample Commuter",
                    "category": "Others",
                    "service_type": "MEMU",
                    "assignments": [
                        {"train_number": "68999", "effective_from": None, "effective_to": None, "status": "CURRENT", "verification_status": "VERIFIED", "confidence": "HIGH", "evidence_source": "TEST"}
                    ],
                    "classification_history": [
                        {"category": "Others", "service_type": "Passenger", "effective_from": "2015-01-01", "effective_to": "2025-09-30", "status": "SUPERSEDED", "change_type": "SERVICE_TYPE_CHANGE", "verification_status": "VERIFIED", "confidence": "HIGH", "evidence_source": "TEST"},
                        {"category": "Others", "service_type": "MEMU", "effective_from": "2025-10-01", "effective_to": None, "status": "CURRENT", "change_type": "SERVICE_TYPE_CHANGE", "verification_status": "VERIFIED", "confidence": "HIGH", "evidence_source": "TEST"},
                    ],
                },
            ],
        }
        old_sf = resolve_service_identity("12991", as_of_date="2025-06-01", ledger_override=ledger)
        new_sf = resolve_service_identity("12991", as_of_date="2027-01-01", ledger_override=ledger)
        self.assertEqual(old_sf["category"], "Express")
        self.assertEqual(new_sf["category"], "Superfast Express")
        self.assertEqual(len(new_sf["pending_updates"]), 1)
        self.assertEqual(new_sf["pending_updates"][0]["proposed_category"], "Vande Bharat")
        self.assertTrue(any(e["event_type"] == "CATEGORY_CHANGE" for e in new_sf["detected_changes"]))

        old_d = resolve_service_identity("12992", as_of_date="2025-01-01", ledger_override=ledger)
        new_d = resolve_service_identity("12992", as_of_date="2027-01-01", ledger_override=ledger)
        self.assertEqual(old_d["category"], "Duronto")
        self.assertEqual(new_d["category"], "Express")

        old_m = resolve_service_identity("68999", as_of_date="2025-01-01", ledger_override=ledger)
        new_m = resolve_service_identity("68999", as_of_date="2027-01-01", ledger_override=ledger)
        self.assertEqual(old_m["service_type"], "Passenger")
        self.assertEqual(new_m["service_type"], "MEMU")
        self.assertTrue(any(e["event_type"] == "SERVICE_TYPE_CHANGE" for e in new_m["detected_changes"]))

    def test_resilience_queue_diagnostics_and_registry_change_guard(self):
        from fastapi.testclient import TestClient
        from app.main import app
        from app.services.train_classification_service import validate_registry_change_entry
        from app.services.train_identity_service import get_resilience_tracker

        tracker = get_resilience_tracker()
        tracker.reset()
        client = TestClient(app)

        # Batch with verified + unknown + 7-SPL 3 + malformed + updated metadata
        resp = client.post(
            "/api/v1/trains/classify/batch",
            json={
                "train_numbers": ["12301", "68768", "99991", "7-SPL 3", "BAD-ID"],
                "observations": [
                    {"train_number": "12301", "type_id": 8, "expected_type_id": 1, "journey_date": "2027-01-01"},
                    {"train_number": "99991", "type_id": 3, "current_station": "HWH", "next_station": "DLI", "journey_date": "2027-01-01"},
                    {"train_number": "7-SPL 3", "type_id": 9, "current_station": "ANLG", "next_station": "MAE"},
                ],
            },
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["can_publish_verified"])
        self.assertFalse(body["all_resolved"])
        self.assertEqual(body["statuses"]["12301"], "VERIFIED_WITH_UPDATED_METADATA")
        self.assertEqual(body["statuses"]["68768"], "VERIFIED")
        self.assertEqual(body["statuses"]["99991"], "PROVISIONAL_UNVERIFIED")
        self.assertEqual(body["provisional_classifications"]["99991"]["category"], "Others")
        self.assertEqual(body["provisional_classifications"]["99991"]["category_color"], "#FF7043")
        self.assertTrue(body["provisional_classifications"]["99991"]["is_provisional"])
        self.assertNotIn("99991", body["classifications"])
        self.assertEqual(body["statuses"]["7-SPL 3"], "NON_STANDARD_EXCLUDED")
        self.assertEqual(body["statuses"]["BAD-ID"], "INVALID_IDENTIFIER")
        self.assertEqual(body["classifications"]["12301"]["category"], "Rajdhani")
        self.assertEqual(body["classifications"]["68768"]["service_type"], "MEMU")

        diag_resp = client.get("/api/v1/trains/classification/diagnostics")
        self.assertEqual(diag_resp.status_code, 200)
        diag = diag_resp.json()
        self.assertTrue(diag["registry"]["registry_ready"])
        self.assertGreaterEqual(diag["registry"]["verified_count"], 16051)
        self.assertEqual(diag["resilience"]["unresolved_queue_count"], 3)
        self.assertGreaterEqual(diag["resilience"]["detected_changes_count"], 1)

        # Registry governance guard blocks silent overwrite and unverified category assignment
        ok, errs = validate_registry_change_entry(
            {"train_number": "12301", "category": "Rajdhani", "verification_status": "VERIFIED"},
            {"train_number": "12301", "service_identity": "12301", "category": "Express", "display_category": "Express", "service_type": "Express", "evidence_source": "TEST", "evidence_reference": "ref", "verification_status": "VERIFIED", "confidence": "HIGH"},
        )
        self.assertFalse(ok)
        self.assertTrue(any("CONFLICT_RESOLVED" in e for e in errs))

        ok_cr, errs_cr = validate_registry_change_entry(
            {"train_number": "12301", "category": "Rajdhani", "verification_status": "VERIFIED"},
            {"train_number": "12301", "service_identity": "12301", "category": "Express", "display_category": "Express", "service_type": "Express", "evidence_source": "IR_TIMETABLE", "evidence_reference": "ref", "verification_status": "CONFLICT_RESOLVED", "confidence": "HIGH", "effective_from": "2027-01-01", "reason": "Official reclassification"},
        )
        self.assertTrue(ok_cr, errs_cr)

        ok_unv, errs_unv = validate_registry_change_entry(
            None,
            {"train_number": "99999", "category": "Others", "verification_status": "PENDING_VERIFICATION"},
        )
        self.assertFalse(ok_unv)
        self.assertTrue(any("must not carry" in e for e in errs_unv))

    def test_live_tracking_eligibility_prioritizes_active_and_stationary_active_only(self):
        from datetime import date, datetime, timezone
        from fastapi.testclient import TestClient
        from app.main import app
        from app.services.train_identity_service import (
            evaluate_live_tracking_eligibility,
            get_resilience_tracker,
        )

        now_iso = datetime.now(timezone.utc).isoformat()
        today = date.today()

        # En-route awaiting GPS (is_live=False, departed=True, fresh) -> MUST stay eligible
        e_wait = evaluate_live_tracking_eligibility(
            {"is_live": False, "departed": True, "speed": 0, "observation_timestamp": now_iso},
            now_epoch=datetime.now(timezone.utc).timestamp(),
            today_ist=today,
        )
        self.assertTrue(e_wait["is_eligible_for_live_map"])
        self.assertEqual(e_wait["state"], "STATIONARY_ACTIVE")

        # Inactive (is_live=False, departed=False, no active status) -> excluded from active queue
        e_inact = evaluate_live_tracking_eligibility(
            {"is_live": False, "departed": False, "speed": 0, "observation_timestamp": now_iso},
            now_epoch=datetime.now(timezone.utc).timestamp(),
            today_ist=today,
        )
        self.assertFalse(e_inact["is_eligible_for_live_map"])
        self.assertEqual(e_inact["state"], "INACTIVE_NON_LIVE")

        # Stale (>2h) -> excluded
        e_stale = evaluate_live_tracking_eligibility(
            {"is_live": True, "departed": True, "speed": 60, "observation_timestamp": "2020-01-01T00:00:00Z"},
            now_epoch=datetime.now(timezone.utc).timestamp(),
            today_ist=today,
        )
        self.assertFalse(e_stale["is_eligible_for_live_map"])
        self.assertEqual(e_stale["reason"], "STALE_FEED_OBSERVATION")

        # Historical batch check: inactive/stale/historical unknowns do NOT enter active queue
        # Also confirm 16124 resolves via verified alias 20624 -> 16124 (Express)
        tracker = get_resilience_tracker()
        tracker.reset()
        client = TestClient(app)
        resp = client.post(
            "/api/v1/trains/classify/batch",
            json={
                "train_numbers": ["12301", "16124", "69149", "99988", "99991"],
                "as_of_date": "2027-01-01",
                "observations": [
                    {"train_number": "12301", "is_live": True, "departed": True, "speed": 90, "observation_timestamp": now_iso},
                    {"train_number": "16124", "is_live": False, "departed": True, "speed": 0, "observation_timestamp": now_iso},
                    {"train_number": "69149", "is_live": False, "departed": False, "speed": 0, "observation_timestamp": now_iso},
                    {"train_number": "99988", "is_live": False, "departed": True, "data_mode": "HISTORICAL"},
                    {"train_number": "99991", "is_live": False, "departed": True, "speed": 0, "observation_timestamp": now_iso},
                ],
            },
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["can_publish_verified"])
        self.assertEqual(body["classifications"]["16124"]["category"], "Express")
        self.assertEqual(body["classifications"]["16124"]["category_color"], "#FF5EC4")
        self.assertEqual(body["classifications"]["16124"]["service_identity"], "SVC_SWR_MALGUDI_EXP_DN")
        self.assertEqual(body["unresolved_train_numbers"], ["99991"])
        self.assertEqual(sorted(body["inactive_excluded_train_numbers"]), ["69149", "99988"])
        self.assertEqual(body["statuses"]["69149"], "INACTIVE_NON_LIVE")
        self.assertEqual(body["statuses"]["99988"], "HISTORICAL_OR_COMPLETED")
        self.assertEqual(tracker.snapshot()["unresolved_queue_count"], 1)

    def test_malgudi_20624_to_16124_renumbering_and_category_downgrade(self):
        from fastapi.testclient import TestClient
        from app.main import app
        from app.services.train_identity_service import load_alias_ledger, resolve_classification_via_verified_alias

        ledger = load_alias_ledger()
        self.assertEqual(ledger.get("ledger_version"), "2027.01.2")

        # Historical 20624 on 2026-12-31 -> Superfast Express
        old_id = resolve_service_identity("20624", as_of_date="2026-12-31")
        self.assertEqual(old_id["service_identity"], "SVC_SWR_MALGUDI_EXP_DN")
        self.assertTrue(old_id["is_active_on_date"])
        self.assertTrue(old_id["is_historical_alias"])
        self.assertEqual(old_id["current_train_number"], "16124")
        self.assertEqual(old_id["category"], "Superfast Express")
        self.assertTrue(old_id["allow_classification_inheritance"])

        # Old number 20624 inactive on/after 2027-01-01
        old_after = resolve_service_identity("20624", as_of_date="2027-01-01")
        self.assertFalse(old_after["is_active_on_date"])
        self.assertFalse(old_after["allow_classification_inheritance"])
        self.assertIsNone(resolve_classification_via_verified_alias("20624", as_of_date="2027-01-01"))

        # New number 16124 active from 2027-01-01 -> Express (downgraded from SF)
        new_id = resolve_service_identity("16124", as_of_date="2027-01-01")
        self.assertEqual(new_id["service_identity"], "SVC_SWR_MALGUDI_EXP_DN")
        self.assertTrue(new_id["is_active_on_date"])
        self.assertFalse(new_id["is_historical_alias"])
        self.assertEqual(new_id["category"], "Express")
        self.assertEqual(new_id["historical_numbers"][0]["train_number"], "20624")
        self.assertTrue(
            any(
                e["event_type"] == "CATEGORY_CHANGE"
                and e["from_category"] == "Superfast Express"
                and e["to_category"] == "Express"
                for e in new_id["detected_changes"]
            )
        )

        # Category map API exposes 16124 while canonical registry remains 16,051
        client = TestClient(app)
        cat_resp = client.get("/api/v1/trains/categories/map?compact=true")
        self.assertEqual(cat_resp.status_code, 200)
        cat_body = cat_resp.json()
        self.assertEqual(cat_body["readiness"]["verified_count"], 16051)
        self.assertEqual(cat_body["data"]["16124"]["category"], "Express")
        self.assertEqual(cat_body["data"]["16124"]["category_color"], "#FF5EC4")
        self.assertEqual(cat_body["data"]["16124"]["service_identity"], "SVC_SWR_MALGUDI_EXP_DN")
        self.assertEqual(cat_body["data"]["20624"]["service_identity"], "SVC_SWR_MALGUDI_EXP_DN")
        self.assertTrue(cat_body["data"]["20624"]["is_historical_alias"])

        id_resp = client.get("/api/v1/trains/16124/identity?as_of_date=2027-01-01")
        self.assertEqual(id_resp.status_code, 200)
        self.assertTrue(id_resp.json()["has_alias_history"])
        self.assertEqual(id_resp.json()["data"]["category"], "Express")

    def test_background_classification_verifier_lifecycle_dedup_and_stale_guard(self):
        from fastapi.testclient import TestClient
        from app.main import app
        from app.services.train_identity_service import get_resilience_tracker
        from app.workers.classification_verifier import classification_verifier

        tracker = get_resilience_tracker()
        tracker.reset()
        classification_verifier.reset_state()

        # Enqueue one provisional live train (99991)
        tracker.record_unresolved(
            train_number="99991",
            verification_status="PROVISIONAL_UNVERIFIED",
            reason="NOT_FOUND_IN_VERIFIED_REGISTRY_OR_ALIASES",
            observation={"is_live": True, "departed": True, "speed": 60},
        )

        # Prevent duplicate concurrent jobs for the same train number
        self.assertTrue(classification_verifier.acquire_in_flight("99991"))
        self.assertFalse(classification_verifier.acquire_in_flight("99991"))
        classification_verifier.release_in_flight("99991")

        # Temporary failure keeps train visible as PROVISIONAL_UNVERIFIED (never drops or guesses)
        def failing_resolver(_tn, _rec):
            raise ConnectionError("provider timeout")

        fail_sum = classification_verifier.run_verification_cycle(force=True, resolver_fn=failing_resolver)
        self.assertEqual(fail_sum["failed_count"], 1)
        self.assertEqual(fail_sum["resolved_count"], 0)
        self.assertEqual(tracker.snapshot()["unresolved_queue_count"], 1)

        # Successful background verification upgrades provisional -> verified independently of browser refresh
        def ok_resolver(tn, _rec):
            return {
                "category": "Superfast Express",
                "service_type": "Superfast Express",
                "service_identity": tn,
                "classification_source": "AUTHORITATIVE_TEST_SOURCE",
                "verification_status": "VERIFIED",
                "confidence": "HIGH",
            }

        ok_sum = classification_verifier.run_verification_cycle(force=True, resolver_fn=ok_resolver)
        self.assertEqual(ok_sum["resolved_count"], 1)
        self.assertEqual(tracker.snapshot()["unresolved_queue_count"], 0)

        # Stale write guard: lower seq MUST be rejected; higher seq updates category downgrade (SF -> Express)
        applied_stale, _ = classification_verifier.apply_verified_override(
            "99991",
            {"category": "Rajdhani", "verification_status": "VERIFIED"},
            source_seq=0,
        )
        self.assertFalse(applied_stale)
        applied_new, new_seq = classification_verifier.apply_verified_override(
            "99991",
            {"category": "Express", "verification_status": "CONFLICT_RESOLVED"},
            source_seq=ok_sum["current_seq"] + 5,
        )
        self.assertTrue(applied_new)

        # Incremental updates endpoint serves verified upgrade to all clients (no provisional leak)
        client = TestClient(app)
        upd_resp = client.get("/api/v1/trains/classification/updates?since_seq=0")
        self.assertEqual(upd_resp.status_code, 200)
        upd_body = upd_resp.json()
        self.assertEqual(upd_body["current_seq"], new_seq)
        self.assertEqual(upd_body["updates"]["99991"]["category"], "Express")
        self.assertEqual(upd_body["updates"]["99991"]["category_color"], "#FF5EC4")
        self.assertFalse(upd_body["updates"]["99991"]["is_provisional"])

        # Clean transient override state so canonical test isolation stays intact
        classification_verifier.reset_state()
        tracker.reset()


if __name__ == "__main__":
    unittest.main()
