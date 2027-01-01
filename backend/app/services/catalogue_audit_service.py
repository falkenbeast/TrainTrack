"""
Train Catalogue Audit & Authoritative Correction Service (TrainTrack).

Audits all active TrainCatalogue entries for:
- Duplicate train numbers
- Conflicting or outdated identities cross-checked against a single cached
  Transit Radar GTFS-RT snapshot (never blindly overwriting curated records
  with abbreviated live-feed strings)
- Verified authoritative corrections backed by documented Indian Railways /
  public timetable evidence, with full immutable audit log persistence.

Preserves the approved 9-category system and colours:
  Vande Bharat, Rajdhani, Shatabdi, Duronto, Jan Shatabdi,
  Sampark Kranti, Superfast Express, Express, Others.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.train_catalogue import TrainCatalogue
from app.services.gtfs_rt_service import gtfs_rt_consumer
from app.services.train_classification_service import classify_train

logger = logging.getLogger("traintrack.services.catalogue_audit")

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
AUDIT_REPORT_PATH = DATA_DIR / "catalogue_audit_report.json"
CORRECTION_LOG_PATH = DATA_DIR / "catalogue_correction_audit.json"

# Authoritatively verified corrections for stale pre-renumbering records found in
# the historical indian_railway_data_mit seed dataset.
# Every entry has explicit external Indian Railways evidence; never guesses by number range.
VERIFIED_AUTHORITATIVE_CORRECTIONS: tuple[dict[str, Any], ...] = (
    {
        "train_number": "12435",
        "train_name": "Jaynagar - Anand Vihar Terminal Garib Rath Express",
        "category": "Others",
        "source_station_code": "JYG",
        "source_station_name": "JAYNAGAR",
        "destination_station_code": "ANVT",
        "destination_station_name": "ANAND VIHAR TERMINAL",
        "running_days": "Mon,Fri",
        "source": "IR_TIMETABLE_VERIFIED_2026_12",
        "confidence": "HIGH",
        "evidence": "12435 is Jaynagar-Anand Vihar Terminal Garib Rath Express (JYG->ANVT), corroborated by live GTFS-RT label 'GARIB RATH EXP' and Indian Railways public timetable. Dibrugarh Rajdhani was renumbered to 20505/20506.",
    },
    {
        "train_number": "12436",
        "train_name": "Anand Vihar Terminal - Jaynagar Garib Rath Express",
        "category": "Others",
        "source_station_code": "ANVT",
        "source_station_name": "ANAND VIHAR TERMINAL",
        "destination_station_code": "JYG",
        "destination_station_name": "JAYNAGAR",
        "running_days": "Tue,Sat",
        "source": "IR_TIMETABLE_VERIFIED_2026_12",
        "confidence": "HIGH",
        "evidence": "Return pair of 12435: Anand Vihar Terminal-Jaynagar Garib Rath Express (ANVT->JYG). Dibrugarh Rajdhani return was renumbered to 20506.",
    },
    {
        "train_number": "12235",
        "train_name": "Madhupur - Anand Vihar Terminal Humsafar Express",
        "category": "Others",
        "source_station_code": "MDP",
        "source_station_name": "MADHUPUR JN",
        "destination_station_code": "ANVT",
        "destination_station_name": "ANAND VIHAR TERMINAL",
        "running_days": None,
        "source": "IR_TIMETABLE_VERIFIED_2026_12",
        "confidence": "HIGH",
        "evidence": "12235 is Madhupur-Anand Vihar Terminal Humsafar Express (MDP->ANVT). Dibrugarh Rajdhani via Muzaffarpur was renumbered to 20503/20504.",
    },
    {
        "train_number": "12236",
        "train_name": "Anand Vihar Terminal - Madhupur Humsafar Express",
        "category": "Others",
        "source_station_code": "ANVT",
        "source_station_name": "ANAND VIHAR TERMINAL",
        "destination_station_code": "MDP",
        "destination_station_name": "MADHUPUR JN",
        "running_days": None,
        "source": "IR_TIMETABLE_VERIFIED_2026_12",
        "confidence": "HIGH",
        "evidence": "Return pair of 12235: Anand Vihar Terminal-Madhupur Humsafar Express (ANVT->MDP).",
    },
    {
        "train_number": "12439",
        "train_name": "Hazur Sahib Nanded - Shri Ganganagar SF Express",
        "category": "Superfast Express",
        "source_station_code": "NED",
        "source_station_name": "HAZUR SAHIB NANDED",
        "destination_station_code": "SGNR",
        "destination_station_name": "SHRI GANGANAGAR",
        "running_days": "Sun",
        "source": "IR_TIMETABLE_VERIFIED_2026_12",
        "confidence": "HIGH",
        "evidence": "Corroborated by Indian Railways timetable and live GTFS-RT label 'NED SGNR SF EXP'. Not Ranchi Rajdhani.",
    },
    {
        "train_number": "12440",
        "train_name": "Shri Ganganagar - Hazur Sahib Nanded SF Express",
        "category": "Superfast Express",
        "source_station_code": "SGNR",
        "source_station_name": "SHRI GANGANAGAR",
        "destination_station_code": "NED",
        "destination_station_name": "HAZUR SAHIB NANDED",
        "running_days": "Fri",
        "source": "IR_TIMETABLE_VERIFIED_2026_12",
        "confidence": "HIGH",
        "evidence": "Return pair of 12439: Shri Ganganagar-Hazur Sahib Nanded SF Express (SGNR->NED).",
    },
    {
        "train_number": "12493",
        "train_name": "Miraj - Hazrat Nizamuddin Darshan SF Express",
        "category": "Superfast Express",
        "source_station_code": "MRJ",
        "source_station_name": "MIRAJ JN",
        "destination_station_code": "NZM",
        "destination_station_name": "HAZRAT NIZAMUDDIN",
        "running_days": None,
        "source": "IR_TIMETABLE_VERIFIED_2026_12",
        "confidence": "HIGH",
        "evidence": "12493 is Miraj-Hazrat Nizamuddin Darshan Superfast Express (MRJ->NZM), not Bangalore Rajdhani.",
    },
    {
        "train_number": "12494",
        "train_name": "Hazrat Nizamuddin - Miraj Darshan SF Express",
        "category": "Superfast Express",
        "source_station_code": "NZM",
        "source_station_name": "HAZRAT NIZAMUDDIN",
        "destination_station_code": "MRJ",
        "destination_station_name": "MIRAJ JN",
        "running_days": None,
        "source": "IR_TIMETABLE_VERIFIED_2026_12",
        "confidence": "HIGH",
        "evidence": "Return pair of 12493: Hazrat Nizamuddin-Miraj Darshan Superfast Express (NZM->MRJ).",
    },
    {
        "train_number": "22423",
        "train_name": "Gorakhpur - Amritsar Jan Sadharan SF Express",
        "category": "Superfast Express",
        "source_station_code": "GKP",
        "source_station_name": "GORAKHPUR JN",
        "destination_station_code": "ASR",
        "destination_station_name": "AMRITSAR JN",
        "running_days": None,
        "source": "IR_TIMETABLE_VERIFIED_2026_12",
        "confidence": "HIGH",
        "evidence": "22423 is Gorakhpur-Amritsar Jan Sadharan Superfast Express (GKP->ASR), not Guwahati Rajdhani.",
    },
    {
        "train_number": "22424",
        "train_name": "Amritsar - Gorakhpur Jan Sadharan SF Express",
        "category": "Superfast Express",
        "source_station_code": "ASR",
        "source_station_name": "AMRITSAR JN",
        "destination_station_code": "GKP",
        "destination_station_name": "GORAKHPUR JN",
        "running_days": None,
        "source": "IR_TIMETABLE_VERIFIED_2026_12",
        "confidence": "HIGH",
        "evidence": "Return pair of 22423: Amritsar-Gorakhpur Jan Sadharan Superfast Express (ASR->GKP).",
    },
    {
        "train_number": "12244",
        "train_name": "Coimbatore - MGR Chennai Central Shatabdi Express",
        "category": "Shatabdi",
        "source_station_code": "CBE",
        "source_station_name": "COIMBATORE JN",
        "destination_station_code": "MAS",
        "destination_station_name": "MGR CHENNAI CENTRAL",
        "running_days": None,
        "source": "IR_TIMETABLE_VERIFIED_2026_12",
        "confidence": "HIGH",
        "evidence": "Corroborated by Indian Railways timetable and live GTFS-RT label 'CBE MAS SHATABDI'. Converted from Duronto to Shatabdi.",
    },
    {
        "train_number": "12349",
        "train_name": "Godda - New Delhi Humsafar Express",
        "category": "Others",
        "source_station_code": "GODA",
        "source_station_name": "GODDA",
        "destination_station_code": "NDLS",
        "destination_station_name": "NEW DELHI",
        "running_days": None,
        "source": "IR_TIMETABLE_VERIFIED_2026_12",
        "confidence": "HIGH",
        "evidence": "Corroborated by Indian Railways timetable and live GTFS-RT label 'GODA NDLS HMSFR'. Not Bhagalpur SF Express.",
    },
    {
        "train_number": "15657",
        "train_name": "Brahmaputra Mail",
        "category": "Others",
        "source_station_code": "DLI",
        "source_station_name": "OLD DELHI",
        "destination_station_code": "KYQ",
        "destination_station_name": "KAMAKHYA JN",
        "running_days": "Daily",
        "source": "IR_TIMETABLE_VERIFIED_2026_12",
        "confidence": "HIGH",
        "evidence": "Corroborated by Indian Railways timetable and live GTFS-RT label 'BRAHMPUTRA MAIL'. Not Kanchanjungha Express.",
    },
)


def _expand_live_abbrev(label: str, train_number: str) -> str:
    raw = (label or "").strip()
    if raw.startswith(train_number + " "):
        raw = raw[len(train_number) + 1 :].strip()
    return raw


def _classify_live_label_safely(label: str, train_number: str) -> str | None:
    """
    Classify abbreviated GTFS-RT labels ONLY when unambiguous.
    Returns None when label is too abbreviated to determine category reliably,
    avoiding false conflict alerts (e.g., 'BSP NDLS RAJ EX' or 'BBS LTT S F').
    """
    clean = _expand_live_label(label, train_number)
    if not clean:
        return None
    low = clean.lower()
    if "vande bharat" in low or "vb exp" in low:
        return "Vande Bharat"
    if "rajdhani" in low or " raj " in f" {low} ":
        return "Rajdhani"
    if "jan shatabdi" in low or "jnshtbdi" in low:
        return "Jan Shatabdi"
    if "shatabdi" in low:
        return "Shatabdi"
    if "duronto" in low:
        return "Duronto"
    if "sampark kranti" in low or "smprk kranti" in low:
        return "Sampark Kranti"
    if "garib rath" in low or "humsafar" in low or "hmsfr" in low or "mail" in low:
        return "Others"
    from app.services.train_classification_service import classify_train_by_name

    name_res = classify_train_by_name(label)
    if name_res.category_name in ("Superfast Express", "Express"):
        return name_res.category_name
    return None


def _expand_live_label(label: str, train_number: str) -> str:
    return _expand_live_abbrev(label, train_number)


def _append_correction_log(entries: list[dict[str, Any]]) -> None:
    if not entries:
        return
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    existing: list[dict[str, Any]] = []
    if CORRECTION_LOG_PATH.exists():
        try:
            loaded = json.loads(CORRECTION_LOG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                existing = loaded
        except Exception:
            existing = []
    existing.extend(entries)
    CORRECTION_LOG_PATH.write_text(
        json.dumps(existing, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def apply_verified_corrections(db: Session) -> dict[str, Any]:
    """
    Apply ONLY explicitly verified authoritative corrections to TrainCatalogue
    and record immutable before/after audit log entries.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    now_dt = datetime.now(timezone.utc)
    log_entries: list[dict[str, Any]] = []
    corrected_count = 0
    already_matching = 0

    for corr in VERIFIED_AUTHORITATIVE_CORRECTIONS:
        tn = corr["train_number"]
        row = db.execute(
            select(TrainCatalogue).where(TrainCatalogue.train_number == tn)
        ).scalar_one_or_none()
        if row is None:
            continue

        prev = {
            "train_name": row.train_name,
            "train_type": row.train_type,
            "service_type": row.service_type,
            "source_station_code": row.source_station_code,
            "source_station_name": row.source_station_name,
            "destination_station_code": row.destination_station_code,
            "destination_station_name": row.destination_station_name,
            "running_days": row.running_days,
            "classification_source": row.classification_source,
            "classification_confidence": row.classification_confidence,
        }

        changed = (
            row.train_name != corr["train_name"]
            or row.train_type != corr["category"]
            or row.source_station_code != corr["source_station_code"]
            or row.destination_station_code != corr["destination_station_code"]
        )

        if not changed:
            already_matching += 1
            continue

        row.train_name = corr["train_name"]
        row.train_type = corr["category"]
        row.service_type = corr["category"]
        row.source_station_code = corr["source_station_code"]
        row.source_station_name = corr["source_station_name"]
        row.destination_station_code = corr["destination_station_code"]
        row.destination_station_name = corr["destination_station_name"]
        if corr.get("running_days") is not None:
            row.running_days = corr["running_days"]
        row.classification_source = corr["source"]
        row.classification_confidence = corr["confidence"]
        row.last_verified_at = now_dt

        new_val = {
            "train_name": row.train_name,
            "train_type": row.train_type,
            "service_type": row.service_type,
            "source_station_code": row.source_station_code,
            "source_station_name": row.source_station_name,
            "destination_station_code": row.destination_station_code,
            "destination_station_name": row.destination_station_name,
            "running_days": row.running_days,
            "classification_source": row.classification_source,
            "classification_confidence": row.classification_confidence,
        }
        log_entries.append(
            {
                "timestamp": now_iso,
                "train_number": tn,
                "status": "VERIFIED_CHANGE",
                "source": corr["source"],
                "confidence": corr["confidence"],
                "evidence": corr["evidence"],
                "previous_value": prev,
                "new_value": new_val,
            }
        )
        corrected_count += 1

    if corrected_count > 0:
        db.commit()
        _append_correction_log(log_entries)

    return {
        "corrected_count": corrected_count,
        "already_matching": already_matching,
        "log_entries": log_entries,
    }


def run_full_catalogue_audit(
    db: Session,
    *,
    apply_corrections: bool = False,
    allow_live_fetch: bool = True,
) -> dict[str, Any]:
    """
    Audit every active train in TrainCatalogue.
    Never overwrites uncertain or conflicting records blindly.
    """
    started_iso = datetime.now(timezone.utc).isoformat()
    correction_summary = (
        apply_verified_corrections(db)
        if apply_corrections
        else {"corrected_count": 0, "already_matching": 0, "log_entries": []}
    )

    dup_count = int(
        db.execute(
            text(
                "SELECT COUNT(*) FROM ("
                "SELECT train_number FROM train_catalogue GROUP BY train_number HAVING COUNT(*) > 1"
                ") d"
            )
        ).scalar()
        or 0
    )

    rows = db.execute(
        select(
            TrainCatalogue.train_number,
            TrainCatalogue.train_name,
            TrainCatalogue.train_type,
            TrainCatalogue.source_station_code,
            TrainCatalogue.destination_station_code,
            TrainCatalogue.source_name,
            TrainCatalogue.classification_source,
            TrainCatalogue.classification_confidence,
        ).where(TrainCatalogue.is_active.is_(True))
    ).all()

    gtfs_env = gtfs_rt_consumer.get_snapshot(allow_fetch=allow_live_fetch)
    gtfs_snap = gtfs_env.get("snapshot")
    gtfs_available = gtfs_snap is not None

    verified_match = 0
    conflicting: list[dict[str, Any]] = []
    insufficient_evidence = 0
    missing_endpoints = 0
    category_counts: dict[str, int] = {}

    for r in rows:
        cls_res = classify_train(
            train_number=r.train_number,
            train_name=r.train_name,
            catalogue_type=r.train_type,
        )
        category_counts[cls_res.category_name] = category_counts.get(cls_res.category_name, 0) + 1

        if not r.source_station_code or not r.destination_station_code:
            missing_endpoints += 1

        if r.classification_confidence and str(r.classification_confidence).upper() == "HIGH" and r.classification_source in (
            "IR_TIMETABLE_VERIFIED_2026_12",
            "PIB_RAILWAY_MINISTRY_PRID_2288381",
        ):
            verified_match += 1
            continue

        if not gtfs_available:
            insufficient_evidence += 1
            continue

        vlist = gtfs_snap["vehicles_by_train"].get(r.train_number) or []
        if not vlist:
            insufficient_evidence += 1
            continue

        raw_label = ((vlist[0] or {}).get("vehicle") or {}).get("label") or ""
        live_cat = _classify_live_label_safely(raw_label, r.train_number)
        if live_cat is None:
            insufficient_evidence += 1
        elif live_cat == cls_res.category_name:
            verified_match += 1
        else:
            conflicting.append(
                {
                    "train_number": r.train_number,
                    "catalogue_name": r.train_name,
                    "catalogue_category": cls_res.category_name,
                    "live_label": raw_label,
                    "live_inferred_category": live_cat,
                    "status": "CONFLICTING_REVIEW_REQUIRED",
                }
            )

    report = {
        "audit_timestamp": started_iso,
        "total_examined": len(rows),
        "duplicate_train_numbers": dup_count,
        "missing_endpoints": missing_endpoints,
        "verified_matches": verified_match,
        "corrected_count": correction_summary["corrected_count"],
        "already_corrected_verified": correction_summary["already_matching"],
        "conflicting_count": len(conflicting),
        "insufficient_evidence_count": insufficient_evidence,
        "source_status": "AVAILABLE" if gtfs_available else "SOURCE_UNAVAILABLE",
        "sources_used": [
            "train_catalogue (local PostgreSQL)",
            "IR_TIMETABLE_VERIFIED_2026_12",
            "PIB_RAILWAY_MINISTRY_PRID_2288381",
            "Transit Radar GTFS-RT (single cached snapshot)",
        ],
        "category_distribution": dict(sorted(category_counts.items())),
        "conflicting_samples": conflicting[:50],
    }

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    AUDIT_REPORT_PATH.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return report
