from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

PREMIUM_CATEGORIES: tuple[str, ...] = (
    "Vande Bharat",
    "Rajdhani",
    "Shatabdi",
    "Duronto",
    "Jan Shatabdi",
    "Sampark Kranti",
)

CURATED_CATEGORIES: tuple[str, ...] = (
    "Vande Bharat",
    "Rajdhani",
    "Shatabdi",
    "Duronto",
    "Jan Shatabdi",
    "Sampark Kranti",
    "Others",
)

DEFAULT_DATASET_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "curated_train_classification.json"
)


def resolve_effective_category(
    category: str | None,
    service_status: str | None,
    confidence: str | None,
) -> str:
    """
    Authoritative 7-category rule:
    IF active AND HIGH confidence AND in the 6 premium categories -> curated category.
    ELSE -> 'Others'.
    """
    cat = (category or "").strip()
    status = (service_status or "").strip().upper()
    conf = (confidence or "").strip().upper()
    if status == "ACTIVE" and conf == "HIGH" and cat in PREMIUM_CATEGORIES:
        return cat
    return "Others"


def import_curated_dataset(
    db: "Session",
    records: list[dict[str, Any]],
) -> dict[str, int]:
    """
    Idempotently upsert curated train classification records by train_number.
    """
    from sqlalchemy import select

    from app.models.curated_train_classification import CuratedTrainClassification

    existing_by_num = {
        r.train_number: r
        for r in db.execute(select(CuratedTrainClassification)).scalars().all()
    }
    now_utc = datetime.now(timezone.utc)
    inserted = 0
    updated = 0

    for item in records:
        tn = str(item.get("train_number") or "").strip()
        if not tn:
            continue
        verified_raw = item.get("verified_at")
        verified_dt = (
            datetime.fromisoformat(str(verified_raw).replace("Z", "+00:00"))
            if verified_raw
            else now_utc
        )
        row = existing_by_num.get(tn)
        if row is None:
            row = CuratedTrainClassification(
                train_number=tn,
                train_name=str(item.get("train_name") or "").strip(),
                category=str(item.get("category") or "Others").strip(),
                origin_station=item.get("origin_station"),
                origin_station_code=item.get("origin_station_code"),
                destination_station=item.get("destination_station"),
                destination_station_code=item.get("destination_station_code"),
                running_days=item.get("running_days"),
                service_status=str(item.get("service_status") or "ACTIVE").strip().upper(),
                confidence=str(item.get("confidence") or "UNVERIFIED").strip().upper(),
                source_name=str(item.get("source_name") or "CURATED_DATASET").strip(),
                source_url=item.get("source_url"),
                verified_at=verified_dt,
            )
            db.add(row)
            existing_by_num[tn] = row
            inserted += 1
        else:
            row.train_name = str(item.get("train_name") or row.train_name).strip()
            row.category = str(item.get("category") or row.category).strip()
            row.origin_station = item.get("origin_station")
            row.origin_station_code = item.get("origin_station_code")
            row.destination_station = item.get("destination_station")
            row.destination_station_code = item.get("destination_station_code")
            row.running_days = item.get("running_days")
            row.service_status = str(item.get("service_status") or row.service_status).strip().upper()
            row.confidence = str(item.get("confidence") or row.confidence).strip().upper()
            row.source_name = str(item.get("source_name") or row.source_name).strip()
            row.source_url = item.get("source_url")
            row.verified_at = verified_dt
            updated += 1

    db.commit()
    return {"total_input": len(records), "inserted": inserted, "updated": updated}


def load_and_import_default_dataset(db: "Session") -> dict[str, int]:
    if not DEFAULT_DATASET_PATH.exists():
        raise FileNotFoundError(f"Curated dataset not found: {DEFAULT_DATASET_PATH}")
    payload = json.loads(DEFAULT_DATASET_PATH.read_text(encoding="utf-8"))
    records = payload.get("records", payload) if isinstance(payload, dict) else payload
    return import_curated_dataset(db, records)


def get_curated_category_map(db: "Session") -> dict[str, dict[str, Any]]:
    """
    Return authoritative category map keyed by train_number.
    Only ACTIVE + HIGH-confidence records in the 6 premium categories
    receive their premium category; all others map to 'Others'.
    """
    from sqlalchemy import select

    from app.models.curated_train_classification import CuratedTrainClassification

    rows = db.execute(select(CuratedTrainClassification)).scalars().all()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        tn = str(r.train_number or "").strip()
        if not tn:
            continue
        effective = resolve_effective_category(r.category, r.service_status, r.confidence)
        out[tn] = {
            "category": effective,
            "curated_category": r.category,
            "train_name": r.train_name,
            "service_status": r.service_status,
            "confidence": r.confidence,
            "source_name": r.source_name,
            "source_url": r.source_url,
        }
    return out


def get_curated_category_for_train(db: "Session", train_number: str | None) -> str:
    from sqlalchemy import select

    from app.models.curated_train_classification import CuratedTrainClassification

    tn = str(train_number or "").strip()
    if not tn:
        return "Others"
    row = db.execute(
        select(CuratedTrainClassification).where(CuratedTrainClassification.train_number == tn)
    ).scalar_one_or_none()
    if row is None:
        return "Others"
    return resolve_effective_category(row.category, row.service_status, row.confidence)


def reconcile_curated_with_catalogue(db: "Session") -> dict[str, Any]:
    """
    Compare curated_train_classification against every train in TrainCatalogue.
    """
    from sqlalchemy import select

    from app.models.curated_train_classification import CuratedTrainClassification
    from app.models.train_catalogue import TrainCatalogue

    curated_rows = db.execute(
        select(CuratedTrainClassification).order_by(CuratedTrainClassification.train_number.asc())
    ).scalars().all()
    catalogue_rows = db.execute(
        select(TrainCatalogue).order_by(TrainCatalogue.train_number.asc())
    ).scalars().all()

    curated_by_num = {r.train_number: r for r in curated_rows}
    catalogue_by_num = {r.train_number: r for r in catalogue_rows}

    missing_from_catalogue = []
    conflicting_names = []
    excluded_uncertain_or_discontinued = []
    missing_directional_pairs = []

    for r in curated_rows:
        if r.service_status != "ACTIVE" or r.confidence != "HIGH":
            excluded_uncertain_or_discontinued.append(
                {
                    "train_number": r.train_number,
                    "train_name": r.train_name,
                    "category": r.category,
                    "service_status": r.service_status,
                    "confidence": r.confidence,
                }
            )
        cat_row = catalogue_by_num.get(r.train_number)
        if cat_row is None:
            missing_from_catalogue.append(
                {
                    "train_number": r.train_number,
                    "train_name": r.train_name,
                    "category": r.category,
                }
            )
        else:
            c1 = (r.train_name or "").strip().lower()
            c2 = (cat_row.train_name or "").strip().lower()
            if c1 and c2 and c1 != c2:
                conflicting_names.append(
                    {
                        "train_number": r.train_number,
                        "curated_name": r.train_name,
                        "catalogue_name": cat_row.train_name,
                    }
                )

        if r.service_status == "ACTIVE" and r.confidence == "HIGH":
            # Check reverse directional number (+1 / -1 or swapped origin/dest)
            try:
                num_int = int(r.train_number)
                pair_candidates = {str(num_int + 1).zfill(len(r.train_number)), str(num_int - 1).zfill(len(r.train_number))}
            except ValueError:
                pair_candidates = set()
            has_pair = any(
                p in curated_by_num and curated_by_num[p].category == r.category
                for p in pair_candidates
            )
            if not has_pair and r.origin_station_code and r.destination_station_code:
                has_pair = any(
                    other.train_number != r.train_number
                    and other.category == r.category
                    and other.origin_station_code == r.destination_station_code
                    and other.destination_station_code == r.origin_station_code
                    for other in curated_rows
                )
            if not has_pair:
                missing_directional_pairs.append(
                    {
                        "train_number": r.train_number,
                        "train_name": r.train_name,
                        "category": r.category,
                    }
                )

    incorrect_in_catalogue = []
    for c in catalogue_rows:
        if c.train_type in PREMIUM_CATEGORIES:
            cur = curated_by_num.get(c.train_number)
            if cur is None or resolve_effective_category(cur.category, cur.service_status, cur.confidence) != c.train_type:
                incorrect_in_catalogue.append(
                    {
                        "train_number": c.train_number,
                        "train_name": c.train_name,
                        "catalogue_train_type": c.train_type,
                        "curated_effective": (
                            resolve_effective_category(cur.category, cur.service_status, cur.confidence)
                            if cur
                            else "Others"
                        ),
                    }
                )

    return {
        "curated_total": len(curated_rows),
        "catalogue_total": len(catalogue_rows),
        "missing_from_catalogue": missing_from_catalogue,
        "incorrect_in_catalogue": incorrect_in_catalogue,
        "conflicting_names": conflicting_names,
        "excluded_uncertain_or_discontinued": excluded_uncertain_or_discontinued,
        "missing_directional_pairs": missing_directional_pairs,
    }
