"""
Non-destructive, evidence-backed expansion of TrainTrack's canonical train
classification registry using verified open Indian Railways GTFS datasets.

Strictly:
- Preserves ALL existing verified records in `train_classification_registry.json`
  verbatim (never overwrites or downgrades an existing record).
- Preserves leading-zero train numbers strictly.
- Uses ONLY explicit GTFS agency/route identity or explicit train-name keywords.
- Leaves truly ambiguous keyword-less records untouched (reports them explicitly).
- Updates `backend/data/train_classification_registry.json` and regenerates
  `frontend/src/data/verifiedRegistryOverlay.json` with full parity metadata.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import re
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
REGISTRY_PATH = BACKEND_ROOT / "data" / "train_classification_registry.json"
OVERLAY_PATH = REPO_ROOT / "frontend" / "src" / "data" / "verifiedRegistryOverlay.json"
SCRATCH_DIR = Path(
    r"C:\Users\arsha\.gemini\antigravity\brain\917c2679-0a49-4649-9c05-9e5623fe3dc3\scratch"
)

NEW_VERSION = "2027.01.3"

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

# Explicit, high-signal word-boundary patterns (plus well-known GTFS truncations/typos)
RE_VB = re.compile(r"\bvande\s+bharat\b")
RE_RAJ = re.compile(r"\brajdhani\b")
RE_JSH = re.compile(r"\bjan\s*shatabdi\b")
RE_SH = re.compile(r"\bshatabdi\b")
RE_DUR = re.compile(r"\bduronto\b")
RE_SK = re.compile(r"\b(?:sampark\s+kranti|s\.?\s*kranti)\b")
RE_SF = re.compile(r"\b(?:sf\s*(?:express|exp)|sf|s\s+f\s+(?:express|exp|mail|special|spl|intercity)|super\s*fast)\b")
RE_EXP = re.compile(
    r"\b(?:exp|express|expres+|pexp|jexp|mail|mex|garib\s*rath|humsafar|amrit\s*bhara?t|amrit\s*bh|amrit\s*b|jan\s*sadharan|jansadharan|antyodaya|intercity)\b|\bex$"
)
RE_MEMU = re.compile(r"\bmemu\b")
RE_DEMU = re.compile(r"\b(?:demu|dmu)\b")
RE_SUBURBAN = re.compile(
    r"(?:\b(?:emu|sub|suburban|local|loc|locald|locall|loca|ocal|ladies|fast|slow|mmts|metro|rrts)\b|local$)"
)
RE_PASSENGER = re.compile(r"\b(?:pass|passenger|pgr)\b")
RE_CARGO = re.compile(r"\b(?:cargo|parcel|pcet)\b")
RE_TOURIST = re.compile(
    r"\b(?:bharat\s*ga[iu]rav|palace\s*on|luxury|maharaja|deccan\s*odyssey|golden\s*chariot|ramayan|tourist|yatra|heritage|toy)\b"
)
RE_SPECIAL = re.compile(
    r"\b(?:spl|special|hspl|sfsp|mela|kumbh|rakhi|raksha|rakshabandhan|tod|shuttle|railbus|unreserved|summer|winter|festival|holiday|puja|chhath|diwali|holi|eid|urs|exam|darshan|darsan|ftr|sp)\b"
)


def classify_neo2308_name(name: str) -> tuple[str | None, str | None, str]:
    raw = (name or "").strip()
    if not raw:
        return None, None, ""
    norm = re.sub(r"[-–—_/.,()]+", " ", raw.lower())
    norm = re.sub(r"\s+", " ", norm).strip()

    if RE_VB.search(norm):
        return "Vande Bharat", "Vande Bharat Express", "HIGH"
    if RE_RAJ.search(norm):
        return "Rajdhani", "Rajdhani Express", "HIGH"
    if RE_JSH.search(norm):
        return "Jan Shatabdi", "Jan Shatabdi Express", "HIGH"
    if RE_SH.search(norm):
        return "Shatabdi", "Shatabdi Express", "HIGH"
    if RE_DUR.search(norm):
        return "Duronto", "Duronto Express", "HIGH"
    if RE_SK.search(norm):
        return "Sampark Kranti", "Sampark Kranti Express", "HIGH"
    if RE_SF.search(norm):
        svc = "Superfast Special" if RE_SPECIAL.search(norm) else "Superfast Express"
        return "Superfast Express", svc, "MEDIUM"
    if RE_EXP.search(norm):
        if "amrit" in norm:
            svc = "Amrit Bharat Express"
        elif "garib" in norm:
            svc = "Garib Rath Express"
        elif "humsafar" in norm:
            svc = "Humsafar Express"
        elif "jansadharan" in norm or "jan sadharan" in norm:
            svc = "Jan Sadharan Express"
        elif "antyodaya" in norm:
            svc = "Antyodaya Express"
        elif RE_SPECIAL.search(norm):
            svc = "Express Special"
        elif "mail" in norm or "mex" in norm:
            svc = "Mail/Express"
        else:
            svc = "Express"
        return "Express", svc, "MEDIUM"
    if RE_MEMU.search(norm):
        return "Others", "MEMU", "MEDIUM"
    if RE_DEMU.search(norm):
        return "Others", "DEMU", "MEDIUM"
    if RE_SUBURBAN.search(norm):
        return "Others", "Suburban EMU Local", "MEDIUM"
    if RE_PASSENGER.search(norm):
        return "Others", "Passenger", "MEDIUM"
    if RE_CARGO.search(norm):
        return "Others", "Parcel/Cargo", "MEDIUM"
    if RE_TOURIST.search(norm):
        return "Others", "Tourist Train", "MEDIUM"
    if RE_SPECIAL.search(norm):
        return "Others", "Special", "MEDIUM"
    return None, None, ""


def make_record(
    *,
    tn: str,
    train_name: str,
    category: str,
    service_type: str,
    evidence_source: str,
    evidence_reference: str,
    verification_status: str,
    confidence: str,
    now_iso: str,
    source_station_name: str = "",
    destination_station_name: str = "",
) -> dict[str, Any]:
    cat_id, _ = COLOR_PALETTE[category]
    return {
        "train_number": tn,
        "service_identity": tn,
        "train_name": train_name.strip(),
        "category": category,
        "category_id": cat_id,
        "display_category": category,
        "service_type": service_type,
        "evidence_source": evidence_source,
        "evidence_reference": evidence_reference,
        "verification_status": verification_status,
        "confidence": confidence,
        "last_verified_at": now_iso,
        "classification_version": NEW_VERSION,
        "source_station_name": source_station_name.strip(),
        "destination_station_name": destination_station_name.strip(),
    }


def main() -> None:
    now_iso = datetime.now(timezone.utc).isoformat()
    payload = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    records: dict[str, dict[str, Any]] = payload["records"]
    original_count = len(records)

    added_by_source: Counter[str] = Counter()
    added_by_category: Counter[str] = Counter()
    skipped_ambiguous: list[tuple[str, str, str]] = []

    # 1. Official Southern Railway Chennai Suburban GTFS (agency=SR)
    ch_zip = SCRATCH_DIR / "CHENNAI_SRR_GTFS.zip"
    if ch_zip.exists():
        with zipfile.ZipFile(ch_zip) as z:
            ch_routes = list(csv.DictReader(io.TextIOWrapper(z.open("routes.txt"), encoding="utf-8-sig")))
        for r in ch_routes:
            tn = (r.get("route_id") or "").strip()
            if not re.fullmatch(r"\d{4,6}", tn) or tn in records:
                continue
            nm = (r.get("route_long_name") or r.get("route_desc") or f"Chennai Suburban {tn}").strip()
            records[tn] = make_record(
                tn=tn,
                train_name=f"{nm} EMU Local",
                category="Others",
                service_type="Suburban EMU Local",
                evidence_source="CHENNAI_SUBURBAN_GTFS",
                evidence_reference="sr.indianrailways.gov.in:chennai_suburban:routes.txt",
                verification_status="VERIFIED",
                confidence="HIGH",
                now_iso=now_iso,
            )
            added_by_source["CHENNAI_SUBURBAN_GTFS"] += 1
            added_by_category["Others"] += 1

    # 2. Mumbai Suburban GTFS (explicit WR/CR suburban lines & AC locals)
    mum_routes_path = SCRATCH_DIR / "mumbai_gtfs_routes.csv"
    mum_trips_path = SCRATCH_DIR / "mumbai_gtfs_trips.csv"
    if mum_routes_path.exists() and mum_trips_path.exists():
        mum_routes = {
            r["route_id"].strip(): (r.get("route_long_name") or r["route_id"]).strip()
            for r in csv.DictReader(mum_routes_path.open(encoding="utf-8-sig"))
        }
        seen_mum: set[str] = set()
        for t in csv.DictReader(mum_trips_path.open(encoding="utf-8-sig")):
            tn = (t.get("trip_short_name") or "").strip()
            if not re.fullmatch(r"\d{4,6}", tn) or tn in records or tn in seen_mum:
                continue
            seen_mum.add(tn)
            rid = (t.get("route_id") or "").strip()
            line_name = mum_routes.get(rid, rid)
            is_ac = rid.endswith("_AC") or "ac local" in line_name.lower()
            headsign = (t.get("trip_headsign") or "").strip()
            svc = "Suburban EMU AC Local" if is_ac else "Suburban EMU Local"
            nm = f"{line_name} - {headsign}" if headsign else f"{line_name} Local"
            records[tn] = make_record(
                tn=tn,
                train_name=nm,
                category="Others",
                service_type=svc,
                evidence_source="MUMBAI_SUBURBAN_GTFS_2026",
                evidence_reference=f"mumbai_gtfs:{rid}",
                verification_status="VERIFIED",
                confidence="HIGH",
                now_iso=now_iso,
                destination_station_name=headsign,
            )
            added_by_source["MUMBAI_SUBURBAN_GTFS_2026"] += 1
            added_by_category["Others"] += 1

    # 3. NEO2308 IR GTFS (explicit keyword/service evidence only — NEVER guess keyword-less!)
    neo_zip = SCRATCH_DIR / "NEO2308_IR_GTFS.zip"
    if neo_zip.exists():
        with zipfile.ZipFile(neo_zip) as z:
            neo_routes = list(csv.DictReader(io.TextIOWrapper(z.open("routes.txt"), encoding="utf-8-sig")))
        for r in neo_routes:
            tn = (r.get("route_id") or "").strip()
            if not re.fullmatch(r"\d{4,6}", tn) or tn in records:
                continue
            nm = (r.get("route_long_name") or "").strip()
            cat, svc, conf = classify_neo2308_name(nm)
            if not cat or not svc:
                skipped_ambiguous.append((tn, nm, "NO_EXPLICIT_SERVICE_KEYWORD"))
                continue
            records[tn] = make_record(
                tn=tn,
                train_name=nm,
                category=cat,
                service_type=svc,
                evidence_source="NEO2308_IR_GTFS",
                evidence_reference="NEO2308_IR_GTFS:2026-08-30:routes.txt",
                verification_status="CORROBORATED",
                confidence=conf,
                now_iso=now_iso,
            )
            added_by_source["NEO2308_IR_GTFS"] += 1
            added_by_category[cat] += 1

    # Save updated canonical backend registry (sorted keys preserving leading zeros)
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
    summary["gtfs_expansion_2027_01_3"] = {
        "previous_registry_count": original_count,
        "added_total": len(sorted_records) - original_count,
        "added_by_source": dict(added_by_source),
        "added_by_category": dict(added_by_category),
        "skipped_ambiguous_count": len(skipped_ambiguous),
        "skipped_ambiguous_sample": [
            {"train_number": tn, "train_name": nm, "reason": reason}
            for tn, nm, reason in skipped_ambiguous[:25]
        ],
    }

    REGISTRY_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Regenerate full-parity lazy frontend overlay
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

    overlay_payload = {
        "version": NEW_VERSION,
        "generated_at": now_iso,
        "count": len(overlay_data),
        "data": overlay_data,
    }
    ov_text = json.dumps(overlay_payload, ensure_ascii=False, separators=(",", ":"))
    OVERLAY_PATH.write_text(ov_text, encoding="utf-8")
    ov_gz_kb = len(gzip.compress(ov_text.encode("utf-8"), compresslevel=9)) / 1024

    print(f"Original registry: {original_count}")
    print(f"Added total:       {len(sorted_records) - original_count}")
    print(f"New registry:      {len(sorted_records)} (version {NEW_VERSION})")
    print(f"Added by source:   {dict(added_by_source)}")
    print(f"Added by category: {dict(added_by_category)}")
    print(f"Skipped ambiguous: {len(skipped_ambiguous)} (sample: {skipped_ambiguous[:10]})")
    print(f"Category dist all: {dict(cat_dist.most_common())}")
    print(f"Overlay size:      {len(ov_text.encode('utf-8'))/1024:.1f} kB raw | {ov_gz_kb:.1f} kB gzip")
    print(f"Leading-zero keys: {sum(1 for k in sorted_records if k.startswith('0'))}")


if __name__ == "__main__":
    main()
