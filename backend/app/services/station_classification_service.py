from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.station_classification import StationClassification

CLASSIFICATION_VERSION = "2.2.0"

VALID_STATION_CATEGORIES = (
    "capital_hub",
    "tier_1_hub",
    "tier_2_hub",
    "regional_station",
)

VALID_CONFIDENCES = ("HIGH", "MEDIUM", "LOW")

# Verified principal railway terminals/junctions serving Indian state & UT capitals.
# Suburban or minor halts inside capital cities are intentionally excluded.
VERIFIED_CAPITAL_TERMINALS: dict[str, dict[str, str]] = {
    # National Capital Territory (Delhi)
    "NDLS": {"capital": "New Delhi", "role": "National capital primary terminal"},
    "DLI": {"capital": "New Delhi", "role": "Old Delhi principal junction terminal"},
    "NZM": {"capital": "New Delhi", "role": "South Delhi major intercity terminal"},
    "ANVT": {"capital": "New Delhi", "role": "East Delhi major long-distance terminal"},
    "DEE": {"capital": "New Delhi", "role": "Delhi Sarai Rohilla major terminal"},
    # West Bengal (Kolkata)
    "HWH": {"capital": "Kolkata", "role": "Primary eastern terminal serving Kolkata"},
    "SDAH": {"capital": "Kolkata", "role": "Sealdah principal Kolkata terminal"},
    "KOAA": {"capital": "Kolkata", "role": "Kolkata Chitpur terminal"},
    "SHM": {"capital": "Kolkata", "role": "Shalimar Kolkata metropolitan terminal"},
    # Maharashtra (Mumbai)
    "CSTM": {"capital": "Mumbai", "role": "Mumbai CSMT principal terminal"},
    "MMCT": {"capital": "Mumbai", "role": "Mumbai Central principal terminal"},
    "BCT": {"capital": "Mumbai", "role": "Mumbai Central principal terminal"},
    "LTT": {"capital": "Mumbai", "role": "Lokmanya Tilak Terminus"},
    "BDTS": {"capital": "Mumbai", "role": "Bandra Terminus"},
    "DR": {"capital": "Mumbai", "role": "Dadar principal Mumbai interchange"},
    # Tamil Nadu (Chennai)
    "MAS": {"capital": "Chennai", "role": "Chennai Central principal terminal"},
    "MS": {"capital": "Chennai", "role": "Chennai Egmore principal terminal"},
    "TBM": {"capital": "Chennai", "role": "Tambaram southern Chennai terminal"},
    # Karnataka (Bengaluru)
    "SBC": {"capital": "Bengaluru", "role": "KSR Bengaluru City principal junction"},
    "YPR": {"capital": "Bengaluru", "role": "Yesvantpur major Bengaluru terminal"},
    "SMVB": {"capital": "Bengaluru", "role": "Sir M. Visvesvaraya Terminal Bengaluru"},
    # Telangana (Hyderabad)
    "SC": {"capital": "Hyderabad", "role": "Secunderabad principal capital junction"},
    "HYB": {"capital": "Hyderabad", "role": "Hyderabad Deccan Nampally terminal"},
    "KCG": {"capital": "Hyderabad", "role": "Kacheguda major Hyderabad terminal"},
    # Uttar Pradesh (Lucknow)
    "LKO": {"capital": "Lucknow", "role": "Lucknow Charbagh NR principal junction"},
    "LJN": {"capital": "Lucknow", "role": "Lucknow Junction NER principal terminal"},
    # Bihar (Patna)
    "PNBE": {"capital": "Patna", "role": "Patna Junction principal state capital hub"},
    "RJPB": {"capital": "Patna", "role": "Rajendra Nagar Terminal Patna"},
    "DNR": {"capital": "Patna", "role": "Danapur major Patna metropolitan junction"},
    # Rajasthan (Jaipur)
    "JP": {"capital": "Jaipur", "role": "Jaipur Junction principal state capital hub"},
    # Madhya Pradesh (Bhopal)
    "BPL": {"capital": "Bhopal", "role": "Bhopal Junction principal state capital hub"},
    "RKMP": {"capital": "Bhopal", "role": "Rani Kamalapati Bhopal terminal"},
    # Odisha (Bhubaneswar)
    "BBS": {"capital": "Bhubaneswar", "role": "Bhubaneswar principal state capital hub"},
    # Kerala (Thiruvananthapuram)
    "TVC": {"capital": "Thiruvananthapuram", "role": "Thiruvananthapuram Central"},
    "KCVL": {"capital": "Thiruvananthapuram", "role": "Kochuveli Thiruvananthapuram terminal"},
    # Punjab & Haryana (Chandigarh)
    "CDG": {"capital": "Chandigarh", "role": "Chandigarh Junction UT/state capital hub"},
    # Assam (Dispur / Guwahati)
    "GHY": {"capital": "Guwahati / Dispur", "role": "Guwahati principal Northeast gateway"},
    "KYQ": {"capital": "Guwahati / Dispur", "role": "Kamakhya Junction Guwahati terminal"},
    # Jharkhand (Ranchi)
    "RNC": {"capital": "Ranchi", "role": "Ranchi Junction principal state capital hub"},
    "HTE": {"capital": "Ranchi", "role": "Hatia Ranchi terminal"},
    # Chhattisgarh (Raipur)
    "R": {"capital": "Raipur", "role": "Raipur Junction principal state capital hub"},
    # Uttarakhand (Dehradun)
    "DDN": {"capital": "Dehradun", "role": "Dehradun state capital terminal"},
    # Himachal Pradesh (Shimla)
    "SML": {"capital": "Shimla", "role": "Shimla state capital terminal"},
    # Jammu & Kashmir (Jammu / Srinagar)
    "JAT": {"capital": "Jammu", "role": "Jammu Tawi winter capital terminal"},
    "SINA": {"capital": "Srinagar", "role": "Srinagar Kashmir capital station"},
    # Goa (Panaji / Madgaon / Karmali)
    "MAO": {"capital": "Goa (Madgaon)", "role": "Madgaon principal Goa junction"},
    "KRMI": {"capital": "Panaji", "role": "Karmali nearest railhead to Panaji"},
    # Gujarat (Gandhinagar)
    "GNC": {"capital": "Gandhinagar", "role": "Gandhinagar Capital station"},
    # Tripura (Agartala)
    "AGTL": {"capital": "Agartala", "role": "Agartala state capital terminal"},
    # Arunachal Pradesh (Itanagar / Naharlagun)
    "NHLN": {"capital": "Itanagar (Naharlagun)", "role": "Naharlagun state capital terminal"},
    # Puducherry
    "PDY": {"capital": "Puducherry", "role": "Puducherry UT capital terminal"},
    # Andhra Pradesh (Amaravati / Vijayawada)
    "BZA": {"capital": "Amaravati / Vijayawada", "role": "Vijayawada Junction capital region hub"},
}

_JUNCTION_NAME_RE = re.compile(
    r"\b(JN|JUNCTION|CENTRAL|TERMINAL|TERMINUS|CANTT|CANT|CITY)\b",
    re.IGNORECASE,
)


def validate_station_category(category: str) -> str:
    cleaned = str(category or "").strip()
    if cleaned not in VALID_STATION_CATEGORIES:
        raise ValueError(
            f"Invalid station_category '{category}'. Expected one of {VALID_STATION_CATEGORIES}."
        )
    return cleaned


def validate_confidence(confidence: str) -> str:
    cleaned = str(confidence or "").strip().upper()
    if cleaned not in VALID_CONFIDENCES:
        raise ValueError(
            f"Invalid confidence '{confidence}'. Expected one of {VALID_CONFIDENCES}."
        )
    return cleaned


def classify_station_from_evidence(
    *,
    station_code: str,
    station_name: str,
    state: str | None = None,
    zone: str | None = None,
    is_junction: bool = False,
    od_trains: int = 0,
    stop_trains: int = 0,
    total_trains: int = 0,
    candidate_track_count: int = 0,
) -> tuple[str, str, str, dict[str, Any]]:
    """
    Deterministic, evidence-based 4-tier station classifier.
    Returns (station_category, confidence, reason, evidence_sources).
    LOW-confidence records never become capital_hub or tier_1_hub.
    """
    code = str(station_code or "").strip().upper()
    name = str(station_name or "").strip()
    od = max(0, int(od_trains or 0))
    stops = max(0, int(stop_trains or 0))
    total = max(0, int(total_trains or 0))
    tracks = max(0, int(candidate_track_count or 0))
    is_junc_signal = bool(is_junction) or bool(_JUNCTION_NAME_RE.search(name))
    connectivity_score = od * 3 + stops

    cap_meta = VERIFIED_CAPITAL_TERMINALS.get(code)
    needs_manual_review = False

    evidence: dict[str, Any] = {
        "od_trains": od,
        "stop_trains": stops,
        "total_trains": total,
        "connectivity_score": connectivity_score,
        "candidate_track_count": tracks,
        "is_junction_signal": is_junc_signal,
        "state": state,
        "zone": zone,
        "verified_capital": cap_meta["capital"] if cap_meta else None,
        "needs_manual_review": False,
    }

    # 1. Capital Hubs (verified administrative capital + operational evidence)
    if cap_meta is not None:
        if od >= 5 or stops >= 10 or total >= 10:
            confidence = "HIGH" if (connectivity_score >= 60 or od >= 10) else "MEDIUM"
            if confidence == "MEDIUM" and total < 15:
                needs_manual_review = True
                evidence["needs_manual_review"] = True
            reason = (
                f"{cap_meta['role']} ({cap_meta['capital']}); "
                f"{od} originating/terminating trains, {stops} scheduled halts, {tracks} tracks."
            )
            return "capital_hub", confidence, reason, evidence

        # Capital terminal with insufficient catalogue evidence -> do not promote blindly
        needs_manual_review = True
        evidence["needs_manual_review"] = True
        reason = (
            f"Listed capital terminal ({cap_meta['capital']}) with limited catalogue "
            f"evidence ({total} trains); held at Regional Station pending review."
        )
        return "regional_station", "LOW", reason, evidence

    # 2. Tier 1 Hubs (major railway junctions / long-distance terminals)
    qualifies_tier1 = (
        (od >= 15 and (stops >= 15 or od >= 30))
        or (stops >= 75 and is_junc_signal and tracks >= 6)
        or (connectivity_score >= 120 and (od >= 8 or stops >= 50) and tracks >= 5)
    )
    if qualifies_tier1:
        confidence = (
            "HIGH"
            if (connectivity_score >= 140 and tracks >= 6)
            else "MEDIUM"
        )
        reason = (
            f"Major railway hub/interchange: {od} originating/terminating trains, "
            f"{stops} scheduled halts, {tracks} track candidates."
        )
        return "tier_1_hub", confidence, reason, evidence

    # 3. Tier 2 Hubs (significant regional junctions / district hubs)
    qualifies_tier2 = (
        (connectivity_score >= 30 and (stops >= 12 or od >= 4))
        or (is_junc_signal and stops >= 8 and tracks >= 3)
    )
    if qualifies_tier2:
        confidence = (
            "HIGH"
            if (connectivity_score >= 55 and tracks >= 3)
            else "MEDIUM"
        )
        reason = (
            f"Regional interchange/station: {od} originating/terminating trains, "
            f"{stops} scheduled halts, {tracks} track candidates."
        )
        return "tier_2_hub", confidence, reason, evidence

    # 4. Regional Stations (default fallback)
    if total == 0:
        confidence = "LOW"
        reason = "Default Regional Station (no catalogue train stops recorded)."
    elif connectivity_score < 15:
        confidence = "HIGH"
        reason = (
            f"Regional/local station with limited long-distance connectivity "
            f"({od} terminal, {stops} halts, {total} total trains)."
        )
    else:
        confidence = "MEDIUM"
        reason = (
            f"Regional station below Tier 2 hub thresholds "
            f"({od} terminal, {stops} halts, {tracks} track candidates)."
        )

    return "regional_station", confidence, reason, evidence


def classify_and_persist_all_stations(
    db: Session,
    *,
    dry_run: bool = False,
    audit_output_path: str | Path | None = None,
) -> dict[str, Any]:
    """
    Bulk-compute 4-tier classifications for all stations in a single SQL aggregation
    and upsert into station_classifications. Returns an audit report.
    """
    rows = db.execute(
        text(
            """
            WITH orig_dest AS (
                SELECT UPPER(code) AS code, COUNT(DISTINCT train_number) AS od_trains
                FROM (
                    SELECT source_station_code AS code, train_number
                    FROM train_catalogue
                    WHERE source_station_code IS NOT NULL
                    UNION ALL
                    SELECT destination_station_code AS code, train_number
                    FROM train_catalogue
                    WHERE destination_station_code IS NOT NULL
                ) u
                GROUP BY UPPER(code)
            ),
            real_halts AS (
                SELECT
                    UPPER(station_code) AS code,
                    COUNT(
                        DISTINCT CASE
                            WHEN scheduled_arrival IS NOT NULL
                             AND scheduled_departure IS NOT NULL
                             AND scheduled_arrival <> scheduled_departure
                            THEN train_number
                        END
                    ) AS stop_trains,
                    COUNT(DISTINCT train_number) AS total_trains
                FROM train_catalogue_stops
                GROUP BY UPPER(station_code)
            )
            SELECT
                s.station_code,
                s.station_name,
                s.state,
                s.zone,
                s.is_junction,
                COALESCE(od.od_trains, 0) AS od_trains,
                COALESCE(rh.stop_trains, 0) AS stop_trains,
                COALESCE(rh.total_trains, 0) AS total_trains,
                COALESCE(stc.candidate_track_count, 0) AS candidate_track_count
            FROM stations s
            LEFT JOIN orig_dest od ON od.code = UPPER(s.station_code)
            LEFT JOIN real_halts rh ON rh.code = UPPER(s.station_code)
            LEFT JOIN station_track_connectivity stc ON stc.station_id = s.id
            ORDER BY s.station_code ASC
            """
        )
    ).mappings().all()

    category_counts = {c: 0 for c in VALID_STATION_CATEGORIES}
    confidence_counts = {c: 0 for c in VALID_CONFIDENCES}
    manual_review_records: list[dict[str, Any]] = []
    payloads: list[dict[str, Any]] = []

    for r in rows:
        cat, conf, reason, evidence = classify_station_from_evidence(
            station_code=r["station_code"],
            station_name=r["station_name"],
            state=r["state"],
            zone=r["zone"],
            is_junction=bool(r["is_junction"]),
            od_trains=int(r["od_trains"] or 0),
            stop_trains=int(r["stop_trains"] or 0),
            total_trains=int(r["total_trains"] or 0),
            candidate_track_count=int(r["candidate_track_count"] or 0),
        )
        validate_station_category(cat)
        validate_confidence(conf)
        category_counts[cat] += 1
        confidence_counts[conf] += 1
        if evidence.get("needs_manual_review"):
            manual_review_records.append(
                {
                    "station_code": r["station_code"],
                    "station_name": r["station_name"],
                    "station_category": cat,
                    "confidence": conf,
                    "reason": reason,
                    "evidence": evidence,
                }
            )
        payloads.append(
            {
                "station_code": r["station_code"],
                "station_category": cat,
                "confidence": conf,
                "classification_reason": reason,
                "evidence_sources": evidence,
                "classification_version": CLASSIFICATION_VERSION,
            }
        )

    if not dry_run and payloads:
        batch_size = 1000
        for i in range(0, len(payloads), batch_size):
            batch = payloads[i : i + batch_size]
            stmt = pg_insert(StationClassification).values(batch)
            stmt = stmt.on_conflict_do_update(
                index_elements=["station_code"],
                set_={
                    "station_category": stmt.excluded.station_category,
                    "confidence": stmt.excluded.confidence,
                    "classification_reason": stmt.excluded.classification_reason,
                    "evidence_sources": stmt.excluded.evidence_sources,
                    "classification_version": stmt.excluded.classification_version,
                },
            )
            db.execute(stmt)
        db.commit()

    report = {
        "classification_version": CLASSIFICATION_VERSION,
        "total_stations_considered": len(rows),
        "category_counts": category_counts,
        "confidence_counts": confidence_counts,
        "unclassified_count": 0 if not dry_run else len(rows),
        "manual_review_count": len(manual_review_records),
        "manual_review_records": manual_review_records,
    }

    if audit_output_path:
        out_path = Path(audit_output_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return report


def get_station_classification(db: Session, station_code: str) -> dict[str, Any] | None:
    code = str(station_code or "").strip().upper()
    if not code:
        return None
    row = db.execute(
        select(StationClassification).where(
            StationClassification.station_code == code
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    return {
        "station_code": row.station_code,
        "station_category": row.station_category,
        "classification_confidence": row.confidence,
        "classification_reason": row.classification_reason,
        "evidence_sources": row.evidence_sources,
        "classification_version": row.classification_version,
    }
