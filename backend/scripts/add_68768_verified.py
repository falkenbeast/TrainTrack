"""
Non-destructive, evidence-backed addition of train 68768 (Raipur - Rowghat MEMU),
verified across erail.in, railradar.in, railsafar.in, totaltraininfo.com, and etrain.info.

Bumps canonical registry from 16,050 (2027.01.5) -> 16,051 (2027.01.6) and
regenerates frontend/src/data/verifiedRegistryOverlay.json with full parity.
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
NEW_VERSION = "2027.01.6"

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


def main() -> None:
    now_iso = datetime.now(timezone.utc).isoformat()
    payload = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    records: dict[str, dict[str, Any]] = payload["records"]
    prev_count = len(records)

    if "68768" in records:
        raise RuntimeError("Refusing to overwrite existing verified record: 68768")

    records["68768"] = {
        "train_number": "68768",
        "service_identity": "68768",
        "train_name": "Raipur - Rowghat MEMU",
        "category": "Others",
        "category_id": "others",
        "display_category": "Others",
        "service_type": "MEMU",
        "evidence_source": "WEB_VERIFIED_PUBLIC_TIMETABLE",
        "evidence_reference": "WEB_VERIFIED:erail+railradar+railsafar+totaltraininfo+etrain",
        "verification_status": "VERIFIED",
        "confidence": "HIGH",
        "last_verified_at": now_iso,
        "classification_version": NEW_VERSION,
        "source_station_name": "Raipur Jn",
        "destination_station_name": "Rowghat",
    }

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
    summary["verified_68768_2027_01_6"] = {
        "previous_registry_count": prev_count,
        "added_total": len(sorted_records) - prev_count,
        "train_number": "68768",
    }

    REGISTRY_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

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
    print(f"Prev: {prev_count} | Added: {len(sorted_records)-prev_count} | New: {len(sorted_records)} ({NEW_VERSION}) | Overlay gzip: {ov_gz:.1f} kB")


if __name__ == "__main__":
    main()
