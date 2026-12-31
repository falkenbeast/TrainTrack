from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.train import Train


def get_train_by_number(db: Session, train_number: str) -> Train | None:
    """Fetch an existing Train by its unique train_number."""
    stmt = select(Train).where(Train.train_number == train_number)
    return db.execute(stmt).scalar_one_or_none()


def upsert_train(
    db: Session,
    train_number: str,
    train_name: str | None = None,
) -> Train:
    """
    Find or create a Train by train_number, preserving existing enrichment
    fields (train_type, operator_zone, runs_on_days) when NTES omits them.
    """
    if not train_number:
        raise ValueError("train_number is required for Train persistence.")

    train = get_train_by_number(db, train_number)
    if train is None:
        train = Train(
            train_number=train_number,
            train_name=train_name,
        )
        db.add(train)
        db.flush()
        return train

    if train_name and train_name != train.train_name:
        train.train_name = train_name
        db.flush()

    return train


def search_trains_autocomplete(
    db: Session,
    query: str,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """
    Case-insensitive partial autocomplete search over stored trains by
    train_number or train_name, enriched with active route origin/destination.
    Never triggers NTES scraping.
    """
    cleaned = (query or "").strip()
    if not cleaned:
        return []

    like_contains = f"%{cleaned}%"
    like_prefix = f"{cleaned}%"

    rows = db.execute(
        text(
            """
            SELECT
                t.train_number,
                t.train_name,
                t.train_type,
                r.route_name,
                orig.station_name AS origin,
                orig.station_code AS origin_code,
                dest.station_name AS destination,
                dest.station_code AS destination_code
            FROM trains t
            LEFT JOIN LATERAL (
                SELECT r.route_name, r.origin_station_id, r.destination_station_id
                FROM routes r
                WHERE r.train_id = t.id AND r.is_active IS TRUE
                ORDER BY r.id DESC
                LIMIT 1
            ) r ON TRUE
            LEFT JOIN stations orig ON r.origin_station_id = orig.id
            LEFT JOIN stations dest ON r.destination_station_id = dest.id
            WHERE t.is_active IS TRUE
              AND (
                  t.train_number ILIKE :contains
                  OR COALESCE(t.train_name, '') ILIKE :contains
              )
            ORDER BY
                CASE
                    WHEN t.train_number ILIKE :prefix THEN 0
                    WHEN COALESCE(t.train_name, '') ILIKE :prefix THEN 1
                    ELSE 2
                END,
                t.train_number ASC
            LIMIT :limit
            """
        ),
        {
            "contains": like_contains,
            "prefix": like_prefix,
            "limit": limit,
        },
    ).mappings().all()

    return [
        {
            "train_number": r["train_number"],
            "train_name": r["train_name"],
            "train_type": r["train_type"],
            "route_name": r["route_name"],
            "origin": r["origin"],
            "origin_code": r["origin_code"],
            "destination": r["destination"],
            "destination_code": r["destination_code"],
        }
        for r in rows
    ]


def search_catalogue_trains(
    db: Session,
    query: str,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """
    Search the independent train_catalogue table with 6-tier relevance ranking:
    1. Exact train_number match
    2. Train_number prefix match
    3. Exact train_name match
    4. Train_name prefix match
    5. Partial train_name match
    6. Origin/destination station code or name match
    Never triggers NTES scraping.
    """
    cleaned = " ".join((query or "").strip().split())
    if not cleaned:
        return []

    safe_limit = max(1, min(int(limit or 200), 200))
    q_lower = cleaned.lower()
    prefix = f"{cleaned}%"
    contains = f"%{cleaned}%"

    rows = db.execute(
        text(
            """
            SELECT
                tc.train_number,
                tc.train_name,
                tc.source_station_code,
                tc.source_station_name,
                tc.destination_station_code,
                tc.destination_station_name,
                tc.running_days,
                tc.total_distance_km
            FROM train_catalogue tc
            WHERE tc.is_active IS TRUE
              AND (
                  tc.train_number ILIKE :contains
                  OR tc.train_name ILIKE :contains
                  OR COALESCE(tc.source_station_code, '') ILIKE :contains
                  OR COALESCE(tc.source_station_name, '') ILIKE :contains
                  OR COALESCE(tc.destination_station_code, '') ILIKE :contains
                  OR COALESCE(tc.destination_station_name, '') ILIKE :contains
              )
            ORDER BY
                CASE
                    WHEN LOWER(tc.train_number) = :q_lower THEN 1
                    WHEN tc.train_number ILIKE :prefix THEN 2
                    WHEN LOWER(tc.train_name) = :q_lower THEN 3
                    WHEN tc.train_name ILIKE :prefix THEN 4
                    WHEN tc.train_name ILIKE :contains THEN 5
                    ELSE 6
                END,
                tc.train_number ASC
            LIMIT :limit
            """
        ),
        {
            "q_lower": q_lower,
            "prefix": prefix,
            "contains": contains,
            "limit": safe_limit,
        },
    ).mappings().all()

    from app.services.train_classification_service import classify_train_by_name

    results = []
    for r in rows:
        cls_res = classify_train_by_name(r["train_name"], r["train_number"])
        results.append(
            {
                "train_number": r["train_number"],
                "train_name": r["train_name"],
                "train_type": cls_res.category_name,
                "category_id": cls_res.category_id,
                "category_color": cls_res.category_color,
                "classification_method": cls_res.classification_method,
                "source_station_code": r["source_station_code"],
                "source_station_name": r["source_station_name"],
                "destination_station_code": r["destination_station_code"],
                "destination_station_name": r["destination_station_name"],
                "origin": r["source_station_name"],
                "origin_code": r["source_station_code"],
                "destination": r["destination_station_name"],
                "destination_code": r["destination_station_code"],
                "running_days": r["running_days"],
                "total_distance_km": r["total_distance_km"],
            }
        )

    if len(results) < limit:
        seen_nums = {item["train_number"] for item in results}
        op_rows = search_trains_autocomplete(db, query=cleaned, limit=limit)
        for op in op_rows:
            tn = op.get("train_number")
            if tn and tn not in seen_nums:
                seen_nums.add(tn)
                op_cls = classify_train_by_name(op.get("train_name"), tn)
                results.append(
                    {
                        "train_number": tn,
                        "train_name": op.get("train_name"),
                        "train_type": op_cls.category_name,
                        "category_id": op_cls.category_id,
                        "category_color": op_cls.category_color,
                        "classification_method": op_cls.classification_method,
                        "source_station_code": op.get("origin_code"),
                        "source_station_name": op.get("origin"),
                        "destination_station_code": op.get("destination_code"),
                        "destination_station_name": op.get("destination"),
                        "origin": op.get("origin"),
                        "origin_code": op.get("origin_code"),
                        "destination": op.get("destination"),
                        "destination_code": op.get("destination_code"),
                        "running_days": None,
                        "total_distance_km": None,
                    }
                )
                if len(results) >= limit:
                    break

    return results


def get_verified_category_map(
    db: Session,
    compact: bool = False,
) -> dict[str, dict[str, Any]]:
    """
    Return the authoritative hybrid 7-category map keyed by train_number.
    Uses Priority 1 (verified Stage 3.5 HIGH records) -> Priority 2 (canonical
    train-name matching) -> Priority 3 (verified local catalogue) -> Priority 4 (Others).
    When compact=True, omits internal audit fields unused by map rendering/search.
    """
    from app.services.train_classification_service import classify_train

    rows = db.execute(
        text(
            """
            SELECT
                train_number,
                train_name,
                train_type,
                source_station_name,
                destination_station_name
            FROM train_catalogue
            WHERE is_active IS TRUE
            """
        )
    ).mappings().all()

    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        tn = str(r["train_number"] or "").strip()
        if not tn:
            continue
        res = classify_train(
            train_number=tn,
            train_name=r["train_name"],
            catalogue_type=r["train_type"],
        )
        if compact:
            out[tn] = {
                "category": res.category_name,
                "category_id": res.category_id,
                "train_name": res.canonical_train_name,
                "source_station_name": r["source_station_name"],
                "destination_station_name": r["destination_station_name"],
            }
        else:
            out[tn] = {
                "category": res.category_name,
                "category_id": res.category_id,
                "category_color": res.category_color,
                "train_name": res.canonical_train_name,
                "source_station_name": r["source_station_name"],
                "destination_station_name": r["destination_station_name"],
                "classification_method": res.classification_method,
                "matched_keyword": res.matched_keyword,
                "has_conflict": res.has_conflict,
                "conflict_reason": res.conflict_reason,
            }

    extra_rows = db.execute(
        text(
            """
            SELECT
                train_number,
                train_name,
                category,
                service_status,
                confidence,
                origin_station,
                destination_station
            FROM curated_train_classification
            WHERE service_status = 'ACTIVE'
            """
        )
    ).mappings().all()
    for r in extra_rows:
        tn = str(r["train_number"] or "").strip()
        if not tn or tn in out:
            continue
        res = classify_train(
            train_number=tn,
            train_name=r["train_name"],
            curated_record=dict(r),
        )
        if compact:
            out[tn] = {
                "category": res.category_name,
                "category_id": res.category_id,
                "train_name": res.canonical_train_name,
                "source_station_name": r["origin_station"],
                "destination_station_name": r["destination_station"],
            }
        else:
            out[tn] = {
                "category": res.category_name,
                "category_id": res.category_id,
                "category_color": res.category_color,
                "train_name": res.canonical_train_name,
                "source_station_name": r["origin_station"],
                "destination_station_name": r["destination_station"],
                "classification_method": res.classification_method,
                "matched_keyword": res.matched_keyword,
                "has_conflict": res.has_conflict,
                "conflict_reason": res.conflict_reason,
            }

    # Merge verified entries from the persistent auditable classification registry
    # (covers active live trains missing from train_catalogue and independently
    # verified reclassifications/conflict resolutions without mutating DB rows).
    from app.services.train_classification_service import (
        _CONFIG_BY_NAME,
        load_classification_registry,
    )

    for tn, rec in load_classification_registry().items():
        cat = rec["category"]
        v_status = str(rec.get("verification_status") or "").upper()
        if tn in out and v_status != "CONFLICT_RESOLVED" and rec.get("evidence_source") != "INDEPENDENT_WEB_AND_TAG_2026":
            continue
        if compact:
            out[tn] = {
                "category": cat,
                "category_id": rec.get("category_id") or _CONFIG_BY_NAME[cat]["category_id"],
                "train_name": rec.get("train_name") or (out.get(tn) or {}).get("train_name") or "",
                "source_station_name": rec.get("source_station_name") or (out.get(tn) or {}).get("source_station_name"),
                "destination_station_name": rec.get("destination_station_name") or (out.get(tn) or {}).get("destination_station_name"),
            }
        else:
            out[tn] = {
                "category": cat,
                "category_id": rec.get("category_id") or _CONFIG_BY_NAME[cat]["category_id"],
                "category_color": _CONFIG_BY_NAME[cat]["category_color"],
                "train_name": rec.get("train_name") or (out.get(tn) or {}).get("train_name") or "",
                "source_station_name": rec.get("source_station_name") or (out.get(tn) or {}).get("source_station_name"),
                "destination_station_name": rec.get("destination_station_name") or (out.get(tn) or {}).get("destination_station_name"),
                "classification_method": rec.get("evidence_source"),
                "matched_keyword": None,
                "has_conflict": v_status == "CONFLICT_RESOLVED",
                "conflict_reason": rec.get("evidence_reference") if v_status == "CONFLICT_RESOLVED" else None,
            }
    return out
