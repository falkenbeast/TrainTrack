"""
Isolated Global Railway Catalogue Refresh & Reconciliation Script for TrainTrack.

Sources (zero scraping, zero WAF bypass, zero header forging):
1. Official Indian Railways Railway Board — Trains at a Glance (TAG) 2026 PDFs:
   https://rb.indianrailways.gov.in/show-directorate/preview/228
2. Loko authorised single endpoint — GET /api/v1/network/specials (487 active specials).
   (Bulk scraping of individual /train/schedule endpoints is explicitly prohibited by Loko ToS
   without a server key and is NOT performed here.)
3. Existing TrainTrack PostgreSQL `train_catalogue` as comparison baseline.

Safety guarantees:
- Staging-first: generates backend/data/catalogue_refresh_staging.json and
  backend/data/catalogue_refresh_report.json before any DB write.
- With --apply: strictly additive & idempotent inserts of validated genuinely-new records
  with verified train_number, train_name, and origin/destination metadata.
- Never deletes existing records, never overwrites verified existing records,
  never fabricates 'Daily' operating days, never merges distinct stations (LKO != LJN),
  never merges opposite-direction services (e.g., 12301 != 12302).
- Does not create fake intermediate stops in train_catalogue_stops.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from typing import Any

from pypdf import PdfReader
from sqlalchemy import select

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal
from app.models.train_catalogue import TrainCatalogue
from app.services.train_classification_service import classify_train

DATA_DIR = BACKEND_DIR / "data"
STAGING_PATH = DATA_DIR / "catalogue_refresh_staging.json"
REPORT_PATH = DATA_DIR / "catalogue_refresh_report.json"

DEFAULT_TAG_DIR = Path(
    r"C:\Users\arsha\.gemini\antigravity\brain\917c2679-0a49-4649-9c05-9e5623fe3dc3\scratch\tag2026"
)

ALL_DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
MON_FIRST_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

_DAY_TOKEN_MAP = {
    "SU": "Sun",
    "SUN": "Sun",
    "M": "Mon",
    "MO": "Mon",
    "MON": "Mon",
    "TU": "Tue",
    "TUE": "Tue",
    "W": "Wed",
    "WE": "Wed",
    "WED": "Wed",
    "TH": "Thu",
    "THU": "Thu",
    "F": "Fri",
    "FR": "Fri",
    "FRI": "Fri",
    "SA": "Sat",
    "SAT": "Sat",
}

TAG_FAMILY_FILES: list[tuple[str, str]] = [
    ("VandeBharatTrains.pdf", "Vande Bharat"),
    ("Rajdhani_Exp.pdf", "Rajdhani"),
    ("Duronto_Exp.pdf", "Duronto"),
    ("Shatabdi_Exp.pdf", "Shatabdi"),
    ("Janshatabdi_Exp.pdf", "Jan Shatabdi"),
    ("Sampark_Kranti_Exp.pdf", "Sampark Kranti"),
    ("Amrit_Bharat_Trains.pdf", "Others"),
    ("Humsafar_Exp.pdf", "Others"),
    ("AntyodayTrains.pdf", "Others"),
    ("YuvaTejas_Uday_GatimanTrains.pdf", "Others"),
    ("DD.pdf", "Others"),
    ("NamoBharatRapidRail.pdf", "Others"),
    ("TOD_Special_Trains.pdf", "Others"),
]


def decode_loko_bitmask(bitmask: str | None) -> str | None:
    """Verified against 12301 (0111111=Mon-Sat), 12305 (1000000=Sun), 12209 (0010000=Tue), 12210 (0100000=Mon)."""
    s = str(bitmask or "").strip()
    if not re.fullmatch(r"[01]{7}", s):
        return None
    active = [ALL_DAYS[i] for i, ch in enumerate(s) if ch == "1"]
    if not active:
        return None
    if len(active) == 7:
        return "Daily"
    return ",".join(d for d in MON_FIRST_DAYS if d in active)


def parse_tag_days_of_service(raw: str | None) -> str | None:
    """Parse official TAG 2026 'Days of services' text (e.g., 'Except Tu', 'M, Th', 'Daily'). Returns None if ambiguous."""
    s = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not s:
        return None
    low = s.lower()
    if low == "daily" or "all days" in low:
        return "Daily"
    except_match = re.match(r"^except\s+(.+)$", s, re.I)
    if except_match:
        toks = re.split(r"[\s,;/]+", except_match.group(1).strip())
        excluded = set()
        for t in toks:
            mapped = _DAY_TOKEN_MAP.get(t.upper().rstrip("."))
            if mapped:
                excluded.add(mapped)
        if excluded:
            kept = [d for d in MON_FIRST_DAYS if d not in excluded]
            return ",".join(kept) if kept else None
        return None
    toks = re.split(r"[\s,;/]+", s)
    included = []
    for t in toks:
        mapped = _DAY_TOKEN_MAP.get(t.upper().rstrip("."))
        if mapped and mapped not in included:
            included.append(mapped)
    if not included:
        return None
    if len(included) == 7:
        return "Daily"
    return ",".join(d for d in MON_FIRST_DAYS if d in included)


def clean_text(val: str | None) -> str:
    return re.sub(r"\s+", " ", str(val or "").replace("\xa0", " ").replace("\u2013", "-").replace("\u2014", "-")).strip()


def parse_tag_index_pdf(pdf_path: Path) -> list[dict[str, Any]]:
    """Parse official TAG 2026 TableNumberIndex.pdf preserving individual directional train numbers."""
    reader = PdfReader(str(pdf_path))
    full_lines: list[str] = []
    for page in reader.pages:
        txt = page.extract_text() or ""
        for line in txt.splitlines():
            cleaned = clean_text(line)
            if cleaned:
                full_lines.append(cleaned)

    records: list[dict[str, Any]] = []
    # Match lines starting with a 5-digit train number pair "01025/01026 ..." or single "12301 ..."
    entry_re = re.compile(r"^(\d{5})(?:\s*/\s*(\d{5}))?\s+(.+)$")
    # Strip trailing table numbers like "6,6A,63,63A" or "18, 24A"
    tail_table_re = re.compile(r"\s+(?:\d+[A-Z0-9-]*\s*,\s*)*\d+[A-Z0-9-]*$")

    current_buf = ""
    raw_entries: list[tuple[list[str], str]] = []

    def flush(buf_nums: list[str], buf_text: str):
        if not buf_nums:
            return
        body = clean_text(tail_table_re.sub("", buf_text))
        if len(body) >= 3:
            raw_entries.append((buf_nums, body))

    active_nums: list[str] = []
    for line in full_lines:
        if line.startswith(("TAG-26", "Train", "No.", "From", "To", "Table")):
            continue
        if re.fullmatch(r"\d{1,3}", line):
            continue
        m = entry_re.match(line)
        if m:
            flush(active_nums, current_buf)
            n1, n2, rest = m.group(1), m.group(2), m.group(3)
            active_nums = [n1, n2] if n2 else [n1]
            current_buf = rest
        elif active_nums:
            current_buf = f"{current_buf} {line}"
    flush(active_nums, current_buf)

    for nums, body in raw_entries:
        for idx, tn in enumerate(nums):
            # Do NOT fabricate origin/destination split from unpunctuated whitespace rows;
            # keep full official label faithfully as train_name provenance for index entries.
            direction = "PAIR_FIRST" if (len(nums) == 2 and idx == 0) else ("PAIR_SECOND" if len(nums) == 2 else "SINGLE")
            records.append(
                {
                    "train_number": tn,
                    "train_name": body[:200],
                    "direction_pair": "/".join(nums) if len(nums) == 2 else None,
                    "direction_role": direction,
                    "source_origin_name": None,
                    "source_dest_name": None,
                    "source_origin_code": None,
                    "source_dest_code": None,
                    "running_days": None,
                    "source": f"TAG_2026:{pdf_path.name}",
                    "confidence": "HIGH",
                    "has_full_stops": False,
                }
            )
    return records


def parse_tag_family_pdf(pdf_path: Path, family_hint: str) -> list[dict[str, Any]]:
    """Parse official TAG 2026 two-column family PDFs extracting train_number, running_days, and origin-destination."""
    reader = PdfReader(str(pdf_path))
    records: list[dict[str, Any]] = []
    # Pattern matches: "20101 Except Tu Nagpur - Secunderabad 9"
    row_re = re.compile(
        r"(\b\d{5}\b)\s+(Daily|Except\s+[A-Za-z,\s]+?|(?:(?:Su|Sun|M|Mo|Mon|Tu|Tue|W|We|Wed|Th|Thu|F|Fr|Fri|Sa|Sat)\.?(?:,\s*|\s+))+)\s+([A-Za-z0-9.()'/&\s]+?)\s*-\s*([A-Za-z0-9.()'/&\s]+?)(?=\s+\d+[A-Z0-9,\s-]*$|\s+\b\d{5}\b|$)",
        re.I,
    )
    for page in reader.pages:
        txt = page.extract_text() or ""
        for line in txt.splitlines():
            cleaned = clean_text(line)
            if not cleaned or "(Dep)" in cleaned or "(Arr)" in cleaned:
                continue
            for m in row_re.finditer(cleaned):
                tn = m.group(1)
                raw_days = clean_text(m.group(2))
                origin = clean_text(m.group(3))
                dest = clean_text(re.sub(r"\s+\d+[A-Z0-9-]*$", "", m.group(4)))
                if len(origin) < 2 or len(dest) < 2:
                    continue
                if family_hint == "Others":
                    label_base = re.sub(r"(_Exp|_Trains|\.pdf)$", "", pdf_path.name).replace("_", " ")
                    tname = f"{origin} - {dest} {label_base}".strip()
                else:
                    tname = f"{origin} - {dest} {family_hint}".strip()
                records.append(
                    {
                        "train_number": tn,
                        "train_name": tname[:200],
                        "source_origin_name": origin[:150],
                        "source_dest_name": dest[:150],
                        "source_origin_code": None,
                        "source_dest_code": None,
                        "running_days": parse_tag_days_of_service(raw_days),
                        "category_hint": family_hint,
                        "source": f"TAG_2026:{pdf_path.name}",
                        "confidence": "HIGH",
                        "has_full_stops": False,
                    }
                )
    return records


def parse_loko_specials(json_path: Path) -> list[dict[str, Any]]:
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    rows = payload.get("trains") if isinstance(payload, dict) else []
    records: list[dict[str, Any]] = []
    for item in rows or []:
        tn = str(item.get("train_no") or "").strip()
        name = clean_text(item.get("train_name"))
        if not re.fullmatch(r"\d{4,6}", tn) or not name:
            continue
        frm = item.get("from") or {}
        to = item.get("to") or {}
        from_code = str(frm.get("code") or "").strip().upper() or None
        to_code = str(to.get("code") or "").strip().upper() or None
        from_name = clean_text(frm.get("name")) or None
        to_name = clean_text(to.get("name")) or None
        records.append(
            {
                "train_number": tn,
                "train_name": name[:200],
                "source_origin_code": from_code,
                "source_origin_name": from_name[:150] if from_name else None,
                "source_dest_code": to_code,
                "source_dest_name": to_name[:150] if to_name else None,
                "running_days": decode_loko_bitmask(item.get("runs_on")),
                "duration_minutes": item.get("duration_min"),
                "valid_to": item.get("valid_to"),
                "last_seen_running": item.get("last_seen_running"),
                "source": "LOKO_NETWORK_SPECIALS",
                "confidence": "MEDIUM",
                "has_full_stops": False,
            }
        )
    return records


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag-dir", type=Path, default=DEFAULT_TAG_DIR)
    parser.add_argument("--apply", action="store_true", help="Safely insert validated new records into train_catalogue")
    args = parser.parse_args()

    now_iso = datetime.now(timezone.utc).isoformat()
    tag_dir: Path = args.tag_dir

    # 1. Load existing baseline from PostgreSQL
    db = SessionLocal()
    try:
        existing_rows = db.execute(select(TrainCatalogue)).scalars().all()
        existing_by_num: dict[str, TrainCatalogue] = {r.train_number: r for r in existing_rows}
    finally:
        db.close()

    # 2. Extract records from accessible sources
    tag_family_records: list[dict[str, Any]] = []
    source_counts: dict[str, int] = {
        "existing_train_catalogue": len(existing_by_num),
    }

    for fname, fam_hint in TAG_FAMILY_FILES:
        fpath = tag_dir / fname
        if not fpath.exists():
            source_counts[f"TAG_2026:{fname}"] = 0
            continue
        parsed = parse_tag_family_pdf(fpath, fam_hint)
        source_counts[f"TAG_2026:{fname}"] = len(parsed)
        tag_family_records.extend(parsed)

    index_path = tag_dir / "TableNumberIndex.pdf"
    tag_index_records = parse_tag_index_pdf(index_path) if index_path.exists() else []
    source_counts["TAG_2026:TableNumberIndex.pdf"] = len(tag_index_records)

    specials_path = tag_dir / "loko_specials.json"
    loko_special_records = parse_loko_specials(specials_path) if specials_path.exists() else []
    source_counts["LOKO_NETWORK_SPECIALS"] = len(loko_special_records)

    # 3. Deduplicate staging records by canonical directional train_number (preserving leading zeros!)
    # Priority: TAG 2026 family PDFs (have official running_days + origin/dest) -> Loko specials (codes + runs_on) -> TAG index
    staged_by_num: dict[str, dict[str, Any]] = {}
    duplicates_in_sources = 0
    conflicts: list[dict[str, Any]] = []

    def merge_candidate(rec: dict[str, Any]):
        nonlocal duplicates_in_sources
        tn = rec["train_number"]
        existing = staged_by_num.get(tn)
        if existing is None:
            staged_by_num[tn] = {**rec, "verified_at": now_iso, "alt_sources": []}
            return
        duplicates_in_sources += 1
        existing["alt_sources"].append(rec["source"])
        # Fill strictly missing metadata without overwriting higher-confidence official values
        for field in ("source_origin_code", "source_dest_code", "source_origin_name", "source_dest_name", "running_days"):
            if not existing.get(field) and rec.get(field):
                existing[field] = rec[field]
            elif (
                field == "running_days"
                and existing.get(field)
                and rec.get(field)
                and existing[field] != rec[field]
            ):
                conflicts.append(
                    {
                        "train_number": tn,
                        "field": "running_days",
                        "kept_source": existing["source"],
                        "kept_value": existing[field],
                        "other_source": rec["source"],
                        "other_value": rec[field],
                    }
                )

    for rec in tag_family_records:
        merge_candidate(rec)
    for rec in loko_special_records:
        merge_candidate(rec)
    for rec in tag_index_records:
        merge_candidate(rec)

    # 4. Reconcile staging against existing train_catalogue
    already_present: list[str] = []
    genuinely_new_valid: list[dict[str, Any]] = []
    new_missing_stops_count = 0
    existing_conflicts: list[dict[str, Any]] = []
    safe_updates_available: list[dict[str, Any]] = []

    for tn, rec in sorted(staged_by_num.items()):
        cat_row = existing_by_num.get(tn)
        if cat_row is not None:
            already_present.append(tn)
            # Flag running_days disagreements without silently overwriting verified baseline
            if (
                rec.get("running_days")
                and cat_row.running_days
                and rec["running_days"] != cat_row.running_days
                and cat_row.source_name != "IR_TIMETABLE_VERIFIED_2026_12"
            ):
                existing_conflicts.append(
                    {
                        "train_number": tn,
                        "train_name": cat_row.train_name,
                        "field": "running_days",
                        "existing_value": cat_row.running_days,
                        "existing_source": cat_row.source_name,
                        "staged_value": rec["running_days"],
                        "staged_source": rec["source"],
                    }
                )
            elif rec.get("running_days") and not cat_row.running_days:
                safe_updates_available.append(
                    {
                        "train_number": tn,
                        "field": "running_days",
                        "value": rec["running_days"],
                        "source": rec["source"],
                    }
                )
            continue

        # Validate new record strictly before accepting
        if re.fullmatch(r"\d{4,6}", tn) and rec.get("train_name"):
            new_missing_stops_count += 1
            genuinely_new_valid.append(rec)

    # Safe DB integration ONLY when --apply is passed:
    # Insert validated genuinely new records into train_catalogue with complete provenance
    # (origin/destination codes or names when verified, running_days NULL if unknown, 0 stops fabricated!)
    inserted_count = 0
    updated_count = 0
    if args.apply:
        db = SessionLocal()
        try:
            for rec in genuinely_new_valid:
                # Only insert records that have verified origin & destination metadata OR come from Loko specials / TAG family PDFs
                if not (rec.get("source_origin_name") and rec.get("source_dest_name")):
                    continue
                exists = db.execute(
                    select(TrainCatalogue.id).where(TrainCatalogue.train_number == rec["train_number"])
                ).scalar_one_or_none()
                if exists is not None:
                    continue
                cls_info = classify_train(rec["train_number"], rec["train_name"])
                src_label = (
                    "TAG_2026_OFFICIAL"
                    if rec["source"].startswith("TAG_2026:")
                    else "LOKO_NETWORK_SPECIALS"
                )
                db.add(
                    TrainCatalogue(
                        train_number=rec["train_number"],
                        train_name=rec["train_name"],
                        train_type=cls_info.category_name,
                        source_station_code=rec.get("source_origin_code"),
                        source_station_name=rec.get("source_origin_name"),
                        destination_station_code=rec.get("source_dest_code"),
                        destination_station_name=rec.get("source_dest_name"),
                        total_distance_km=None,
                        running_days=rec.get("running_days"),
                        source_name=src_label,
                        source_updated_at=datetime.now(timezone.utc),
                        last_verified_at=datetime.now(timezone.utc),
                        is_active=True,
                        classification_source=cls_info.classification_method,
                        classification_confidence=cls_info.verification_grade or rec.get("confidence") or "MEDIUM",
                    )
                )
                inserted_count += 1

            for upd in safe_updates_available:
                row = db.execute(
                    select(TrainCatalogue).where(TrainCatalogue.train_number == upd["train_number"])
                ).scalar_one_or_none()
                if row is not None and not row.running_days:
                    row.running_days = upd["value"]
                    row.last_verified_at = datetime.now(timezone.utc)
                    updated_count += 1

            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STAGING_PATH.write_text(
        json.dumps(
            {
                "generated_at": now_iso,
                "total_unique_staged": len(staged_by_num),
                "records": list(staged_by_num.values()),
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    new_with_endpoints = [r for r in genuinely_new_valid if r.get("source_origin_name") and r.get("source_dest_name")]
    report = {
        "generated_at": now_iso,
        "applied_to_db": bool(args.apply),
        "existing_catalogue_count": len(existing_by_num),
        "total_raw_discovered": sum(v for k, v in source_counts.items() if k != "existing_train_catalogue"),
        "total_unique_staged": len(staged_by_num),
        "duplicates_resolved_across_sources": duplicates_in_sources,
        "already_in_existing_catalogue": len(already_present),
        "genuinely_new_total": len(genuinely_new_valid),
        "genuinely_new_with_verified_endpoints": len(new_with_endpoints),
        "genuinely_new_index_only_held_in_staging": len(genuinely_new_valid) - len(new_with_endpoints),
        "missing_intermediate_stops_count": new_missing_stops_count,
        "records_inserted_to_db": inserted_count,
        "records_updated_running_days": updated_count,
        "cross_source_conflicts_count": len(conflicts),
        "existing_catalogue_conflicts_count": len(existing_conflicts),
        "existing_catalogue_unverified_by_staging": len(existing_by_num) - len(already_present),
        "source_wise_counts": source_counts,
        "sample_new_records": new_with_endpoints[:10],
        "sample_existing_conflicts": existing_conflicts[:15],
        "limitations": [
            "TAG 2026 PDFs provide train numbers, official names, origins, destinations, and family running days, but NOT full intermediate stop timetables.",
            "Loko Terms of Service explicitly prohibit bulk downloads and scraping without a server key; only the single documented GET /api/v1/network/specials endpoint was consumed.",
            "NTES does not provide an authorised bulk national catalogue endpoint; bulk scraping was not performed.",
            "Index-only TAG 2026 entries without parsed origin/destination endpoints are held in staging rather than inserted into train_catalogue with incomplete fields.",
        ],
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
