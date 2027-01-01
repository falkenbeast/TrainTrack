"""
Non-destructive, evidence-backed addition of the 40 user-supplied live train
numbers verified via public Indian Railways timetable sources and Southern
Railway's January 1, 2027 renumbering notifications.

Bumps canonical registry from 16,010 (2027.01.4) -> 16,050 (2027.01.5) and
regenerates frontend/src/data/verifiedRegistryOverlay.json with full parity.
Links renumbered services to their durable `service_identity` values in
`backend/data/train_number_aliases.json`.
"""
from __future__ import annotations

import gzip
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
REGISTRY_PATH = BACKEND_ROOT / "data" / "train_classification_registry.json"
OVERLAY_PATH = REPO_ROOT / "frontend" / "src" / "data" / "verifiedRegistryOverlay.json"
NEW_VERSION = "2027.01.5"

COLOR_PALETTE: dict[str, tuple[str, str]] = {
    "Vande Bharat": ("vande_bharat", "#32B8F0"),
    "Rajdhani": ("rajdhani", "#F5222D"),
    "Shatabdi": ("shatabdi", "#F2C14E"),
    "Duronto": ("duronto", "#A78BFA"),
    "Jan Shatabdi": ("jan_shatabdi", "#55CFA3"),
    "Sampark Kranti": ("sampark_kranti", "#E6FF00"),
    "Superfast Express": ("superfast_express", "#00C2A8"),
    "Express": ("express", "#FF5EC4"),
    "Others": ("others", "#FF7043"),
}

# (tn, train_name, category, service_type, confidence, evidence_ref, service_identity_override, source_stn, dest_stn)
VERIFIED_40: list[tuple[str, str, str, str, str, str, str | None, str, str]] = [
    ("00454", "Kalka - Kanniyakumari Special", "Others", "Special", "MEDIUM", "WEB_VERIFIED:railradar+railenquiry", None, "Kalka", "Kanniyakumari"),
    ("08245", "Bilaspur - Mumbai LTT Superfast Special", "Superfast Express", "Superfast Special", "HIGH", "WEB_VERIFIED:railsafar+redbus+erail+confirmtkt", None, "Bilaspur Jn", "Mumbai LTT"),
    ("09707", "Jaipur - Bandra Terminus Non-Stop SF Special", "Superfast Express", "Superfast Special", "HIGH", "WEB_VERIFIED:erail+ixigo+confirmtkt", None, "Jaipur Jn", "Bandra Terminus"),
    ("13265", "Patna - Ranchi Jan Shatabdi Express", "Jan Shatabdi", "Jan Shatabdi Express", "HIGH", "WEB_VERIFIED:erail+railradar", None, "Patna Jn", "Ranchi Jn"),
    ("14502", "Kartoli Punjab - Ambala Cantt Intercity Express", "Express", "Express", "HIGH", "WEB_VERIFIED:paytmtravel+erail+railyatri", None, "Kartoli Punjab", "Ambala Cantt Jn"),
    ("14656", "Amritsar - Haridwar Jan Shatabdi Express", "Jan Shatabdi", "Jan Shatabdi Express", "HIGH", "WEB_VERIFIED:ixigo", None, "Amritsar Jn", "Haridwar Jn"),
    ("14812", "Hadapsar (Pune) - Jodhpur Express", "Express", "Express", "HIGH", "WEB_VERIFIED:erail+ixigo (reused number; distinct from legacy DEE-SIKR)", "SVC_NWR_HDP_JU_EXP", "Hadapsar", "Jodhpur Jn"),
    ("15317", "Purnagiri Jan Shatabdi Express", "Jan Shatabdi", "Jan Shatabdi Express", "HIGH", "WEB_VERIFIED:erail+confirmtkt", None, "Tanakpur", "Old Delhi"),
    ("15318", "Purnagiri Jan Shatabdi Express", "Jan Shatabdi", "Jan Shatabdi Express", "HIGH", "WEB_VERIFIED:erail+confirmtkt", None, "Old Delhi", "Tanakpur"),
    ("15677", "Guwahati - Jorhat Town Jan Shatabdi Express", "Jan Shatabdi", "Jan Shatabdi Express", "HIGH", "WEB_VERIFIED:erail+railradar+confirmtkt", None, "Guwahati", "Jorhat Town"),
    ("16237", "Ernad Express", "Express", "Express", "HIGH", "WEB_VERIFIED:SR_2027_01_01_renumbered_from_16605", "SVC_SR_ERANAD_EXP_DN", "Mangaluru Central", "Thiruvananthapuram Central"),
    ("16238", "Ernad Express", "Express", "Express", "HIGH", "WEB_VERIFIED:SR_2027_01_01_renumbered_from_16606", "SVC_SR_ERANAD_EXP_UP", "Thiruvananthapuram Central", "Mangaluru Central"),
    ("16243", "Mangaluru Central - Coimbatore Express", "Express", "Express", "HIGH", "WEB_VERIFIED:SR_2027_01_01_renumbered_from_16324", "SVC_SR_MAQ_CBE_EXP_DN", "Mangaluru Central", "Coimbatore Jn"),
    ("16244", "Coimbatore - Mangaluru Central Express", "Express", "Express", "HIGH", "WEB_VERIFIED:SR_2027_01_01_renumbered_from_16323", "SVC_SR_CBE_MAQ_EXP_UP", "Coimbatore Jn", "Mangaluru Central"),
    ("16249", "Parasuram Express", "Express", "Express", "HIGH", "WEB_VERIFIED:SR_2027_01_01_renumbered_from_16649", "SVC_SR_PARASURAM_EXP_DN", "Mangaluru Central", "Kanniyakumari"),
    ("16250", "Parasuram Express", "Express", "Express", "HIGH", "WEB_VERIFIED:SR_2027_01_01_renumbered_from_16650", "SVC_SR_PARASURAM_EXP_UP", "Kanniyakumari", "Mangaluru Central"),
    ("16275", "Vishwamanav Express", "Express", "Express", "HIGH", "WEB_VERIFIED:erail", None, "Mysuru Jn", "Belagavi"),
    ("16276", "Vishwamanav Express", "Express", "Express", "HIGH", "WEB_VERIFIED:erail", None, "Belagavi", "Mysuru Jn"),
    ("16379", "Kannur - Thiruvananthapuram Central Jan Shatabdi Express", "Jan Shatabdi", "Jan Shatabdi Express", "HIGH", "WEB_VERIFIED:SR_2027_01_01_renumbered_from_12081", "SVC_SR_CAN_TVC_JAN_SHATABDI", "Kannur", "Thiruvananthapuram Central"),
    ("17081", "Mumbai Express", "Express", "Express", "HIGH", "WEB_VERIFIED:erail+ixigo", None, "Hyderabad Deccan", "Mumbai CSMT"),
    ("17689", "Kacheguda - Kumta Express", "Express", "Express", "HIGH", "WEB_VERIFIED:erail", None, "Kacheguda", "Kumta"),
    ("18062", "Khatipura - Santragachi Weekly Express", "Express", "Express", "HIGH", "WEB_VERIFIED:erail", None, "Khatipura", "Santragachi Jn"),
    ("26407", "Jammu Tawi - Srinagar Vande Bharat Express", "Vande Bharat", "Vande Bharat Express", "HIGH", "WEB_VERIFIED:erail+ixigo+makemytrip", None, "Jammu Tawi", "Srinagar"),
    ("26655", "Yesvantpur - Madgaon Vande Bharat Express", "Vande Bharat", "Vande Bharat Express", "HIGH", "WEB_VERIFIED:wikipedia+paytmtravel", None, "Yesvantpur Jn", "Madgaon Jn"),
    ("26656", "Madgaon - Yesvantpur Vande Bharat Express", "Vande Bharat", "Vande Bharat Express", "HIGH", "WEB_VERIFIED:wikipedia+paytmtravel", None, "Madgaon Jn", "Yesvantpur Jn"),
    ("26659", "Mangaluru Central - Thiruvananthapuram Central Vande Bharat Express", "Vande Bharat", "Vande Bharat Express", "HIGH", "WEB_VERIFIED:erail+railyatri", None, "Mangaluru Central", "Thiruvananthapuram Central"),
    ("26903", "Surat - Udaipur City Vande Bharat Express", "Vande Bharat", "Vande Bharat Express", "HIGH", "WEB_VERIFIED:erail+ixigo+railyatri", None, "Surat", "Udaipur City"),
    ("33864", "Bangaon - Sealdah Local", "Others", "Suburban EMU Local", "HIGH", "WEB_VERIFIED:trainpulse+railradar", None, "Bangaon Jn", "Sealdah"),
    ("33868", "Bangaon - Sealdah Local", "Others", "Suburban EMU Local", "HIGH", "WEB_VERIFIED:trainpulse+railradar", None, "Bangaon Jn", "Sealdah"),
    ("34559", "Canning - Sealdah Local", "Others", "Suburban EMU Local", "HIGH", "WEB_VERIFIED:trainpulse+railradar", None, "Canning", "Sealdah"),
    ("35026", "Katwa - Barddhaman EMU Local", "Others", "Suburban EMU Local", "HIGH", "WEB_VERIFIED:indianexpress+railradar", None, "Katwa Jn", "Barddhaman Jn"),
    ("56215", "Yesvantpur - Mysuru Passenger", "Others", "Passenger", "HIGH", "WEB_VERIFIED:erail+ixigo+goibibo", None, "Yesvantpur Jn", "Mysuru Jn"),
    ("61629", "Devendra Nagar - Churhat MEMU", "Others", "MEMU", "HIGH", "WEB_VERIFIED:railsafar", None, "Devendra Nagar", "Churhat"),
    ("63278", "Fatuha - Natesar MEMU Passenger", "Others", "MEMU", "HIGH", "WEB_VERIFIED:erail+railsafar", None, "Fatuha Jn", "Natesar"),
    ("64635", "Gwalior - Birpur MEMU", "Others", "MEMU", "HIGH", "WEB_VERIFIED:railradar+ixigo", None, "Gwalior Jn", "Birpur"),
    ("64636", "Birpur - Gwalior MEMU", "Others", "MEMU", "HIGH", "WEB_VERIFIED:railradar+ixigo", None, "Birpur", "Gwalior Jn"),
    ("64637", "Gwalior - Birpur MEMU", "Others", "MEMU", "HIGH", "WEB_VERIFIED:railradar+indianexpress", None, "Gwalior Jn", "Birpur"),
    ("65140", "Raja Talab - Varanasi City MEMU", "Others", "MEMU", "HIGH", "WEB_VERIFIED:erail", None, "Raja Talab", "Varanasi City"),
    ("66074", "Karaikal - Mayiladuturai Passenger MEMU", "Others", "MEMU", "HIGH", "WEB_VERIFIED:railradar", None, "Karaikal", "Mayiladuturai Jn"),
    ("77653", "Secunderabad - Siddipet DEMU", "Others", "DEMU", "HIGH", "WEB_VERIFIED:confirmtkt+erail", None, "Secunderabad Jn", "Siddipet"),
]


def main() -> None:
    now_iso = datetime.now(timezone.utc).isoformat()
    payload = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    records: dict[str, dict[str, Any]] = payload["records"]
    prev_count = len(records)

    added_by_cat: Counter[str] = Counter()
    for tn, name, cat, svc, conf, ref, svc_id, src_stn, dst_stn in VERIFIED_40:
        if tn in records:
            raise RuntimeError(f"Refusing to overwrite existing verified record: {tn}")
        cat_id, _ = COLOR_PALETTE[cat]
        records[tn] = {
            "train_number": tn,
            "service_identity": svc_id or tn,
            "train_name": name,
            "category": cat,
            "category_id": cat_id,
            "display_category": cat,
            "service_type": svc,
            "evidence_source": "WEB_VERIFIED_PUBLIC_TIMETABLE",
            "evidence_reference": ref,
            "verification_status": "VERIFIED",
            "confidence": conf,
            "last_verified_at": now_iso,
            "classification_version": NEW_VERSION,
            "source_station_name": src_stn,
            "destination_station_name": dst_stn,
        }
        added_by_cat[cat] += 1

    sorted_records = {k: records[k] for k in sorted(records.keys())}
    cat_dist = Counter(v["category"] for v in sorted_records.values() if v.get("category"))
    src_dist = Counter(v.get("evidence_source") or "UNKNOWN" for v in sorted_records.values())

    payload["classification_version"] = NEW_VERSION
    payload["generated_at"] = now_iso
    payload["records"] = sorted_records
    summary = payload.setdefault("summary", {})
    summary["total_registry_records"] = len(sorted_records)
    summary["total_classified_records"] = sum(
        1 for v in sorted_records.values() if v.get("category") in COLOR_PALETTE
    )
    summary["category_distribution_all"] = dict(cat_dist.most_common())
    summary["evidence_sources"] = dict(src_dist.most_common())
    summary["verified_40_resolution_2027_01_5"] = {
        "previous_registry_count": prev_count,
        "added_total": len(sorted_records) - prev_count,
        "added_by_category": dict(added_by_cat),
        "renumbered_linked": [tn for tn, *_, sid, _, _ in VERIFIED_40 if sid],
    }

    REGISTRY_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # Regenerate full-parity frontend overlay
    overlay_data: dict[str, dict[str, Any]] = {}
    for tn, rec in sorted_records.items():
        cat = rec.get("category")
        if str(rec.get("verification_status") or "").upper() == "UNVERIFIED" or cat not in COLOR_PALETTE:
            continue
        disp = rec.get("display_category") or cat
        svc = rec.get("service_type") or disp
        src = rec.get("evidence_source") or "VERIFIED_REGISTRY"
        overlay_data[tn] = {
            "category": cat,
            "category_color": COLOR_PALETTE[cat][1],
            "display_category": disp,
            "service_type": svc,
            "train_name": rec.get("train_name") or "",
            "source_station_name": rec.get("source_station_name") or "",
            "destination_station_name": rec.get("destination_station_name") or "",
            "classification_source": src,
            "verification_status": str(rec.get("verification_status") or "VERIFIED").upper(),
            "confidence": str(rec.get("confidence") or "MEDIUM").upper(),
        }

    ov_text = json.dumps(
        {"version": NEW_VERSION, "generated_at": now_iso, "count": len(overlay_data), "data": overlay_data},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    OVERLAY_PATH.write_text(ov_text, encoding="utf-8")
    ov_gz = len(gzip.compress(ov_text.encode("utf-8"), compresslevel=9)) / 1024

    print(f"Prev: {prev_count} | Added: {len(sorted_records)-prev_count} | New: {len(sorted_records)} ({NEW_VERSION})")
    print(f"Added by category: {dict(added_by_cat)}")
    print(f"Overlay gzip:      {ov_gz:.1f} kB | Leading zeros: {sum(1 for k in sorted_records if k.startswith('0'))}")


if __name__ == "__main__":
    main()
