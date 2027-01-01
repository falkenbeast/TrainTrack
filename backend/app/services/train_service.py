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
    db: Session | None,
    compact: bool = False,
) -> dict[str, dict[str, Any]]:
    """
    Return the authoritative 9-category map keyed by normalized train_number
    (preserving leading zeros).

    Guarantees:
    - Raises RuntimeError if the verified classification registry cannot be loaded.
    - Merges active DB rows (when db is available) with EVERY verified record in
      backend/data/train_classification_registry.json (verified registry always
      takes precedence over stale DB name guesses).
    - Preserves category, category_color, display_category, service_type,
      classification_source, verification_status, confidence, evidence_source,
      and registry_version in both compact and full modes.
    - Never silently omits verified registry entries.
    - Never fails completely if PostgreSQL is temporarily unavailable.
    """
    from sqlalchemy.exc import SQLAlchemyError
    from app.services.train_classification_service import (
        APPROVED_COLOR_PALETTE,
        _CONFIG_BY_NAME,
        classify_train,
        load_classification_registry_with_meta,
    )

    from app.services.train_identity_service import get_alias_index_by_train_number

    registry_records, registry_meta = load_classification_registry_with_meta()
    alias_index = get_alias_index_by_train_number()
    reg_version = registry_meta["classification_version"]
    out: dict[str, dict[str, Any]] = {}

    if db is not None:
        try:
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

            for r in rows:
                tn = str(r["train_number"] or "").strip()
                if not tn:
                    continue
                res = classify_train(
                    train_number=tn,
                    train_name=r["train_name"],
                    catalogue_type=r["train_type"],
                )
                entry = {
                    "category": res.category_name,
                    "category_color": APPROVED_COLOR_PALETTE[res.category_name],
                    "display_category": res.category_name,
                    "service_type": res.category_name,
                    "category_id": res.category_id,
                    "train_name": res.canonical_train_name,
                    "source_station_name": r["source_station_name"],
                    "destination_station_name": r["destination_station_name"],
                    "classification_source": res.classification_method,
                    "verification_status": "VERIFIED" if not res.has_conflict else "CONFLICT_RESOLVED",
                    "confidence": "HIGH" if res.classification_method in ("CURATED_EXACT", "REGISTRY_VERIFIED", "VERIFIED_NUMBER_RECORD") else "MEDIUM",
                    "registry_version": reg_version,
                }
                if not compact:
                    entry["classification_method"] = res.classification_method
                    entry["matched_keyword"] = res.matched_keyword
                    entry["has_conflict"] = res.has_conflict
                    entry["conflict_reason"] = res.conflict_reason
                out[tn] = entry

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
                entry = {
                    "category": res.category_name,
                    "category_color": APPROVED_COLOR_PALETTE[res.category_name],
                    "display_category": res.category_name,
                    "service_type": res.category_name,
                    "category_id": res.category_id,
                    "train_name": res.canonical_train_name,
                    "source_station_name": r["origin_station"],
                    "destination_station_name": r["destination_station"],
                    "classification_source": res.classification_method,
                    "verification_status": "VERIFIED",
                    "confidence": str(r["confidence"] or "MEDIUM").upper(),
                    "registry_version": reg_version,
                }
                if not compact:
                    entry["classification_method"] = res.classification_method
                    entry["matched_keyword"] = res.matched_keyword
                    entry["has_conflict"] = res.has_conflict
                    entry["conflict_reason"] = res.conflict_reason
                out[tn] = entry
        except SQLAlchemyError:
            pass

    # Always merge EVERY verified entry from the persistent auditable registry
    # on top so verified classifications are never dropped or overridden by stale
    # DB rows, and the API stays complete even without DB connectivity.
    for tn_raw, rec in registry_records.items():
        tn = str(tn_raw or "").strip()
        if not tn:
            continue
        cat = rec["category"]
        disp_cat = rec.get("display_category") or cat
        svc_type = rec.get("service_type") or disp_cat
        v_status = str(rec.get("verification_status") or "VERIFIED").upper()
        prev = out.get(tn) or {}
        evidence_src = rec.get("evidence_source") or "VERIFIED_REGISTRY"
        confidence = str(rec.get("confidence") or "MEDIUM").upper()
        alias_info = alias_index.get(tn)
        entry = {
            "category": cat,
            "category_color": APPROVED_COLOR_PALETTE[cat],
            "display_category": disp_cat,
            "service_type": svc_type,
            "category_id": rec.get("category_id") or _CONFIG_BY_NAME[cat]["category_id"],
            "service_identity": (
                alias_info["service_identity"]
                if alias_info and not alias_info.get("is_ambiguous")
                else rec.get("service_identity") or tn
            ),
            "train_name": rec.get("train_name") or prev.get("train_name") or "",
            "source_station_name": rec.get("source_station_name") or prev.get("source_station_name"),
            "destination_station_name": rec.get("destination_station_name") or prev.get("destination_station_name"),
            "classification_source": evidence_src,
            "verification_status": v_status,
            "confidence": confidence,
            "evidence_source": evidence_src,
            "registry_version": str(rec.get("classification_version") or reg_version),
        }
        if alias_info:
            if alias_info.get("reused_number_collision"):
                entry["reused_number_collision"] = True
            if alias_info.get("is_ambiguous"):
                entry["is_ambiguous"] = True
                entry["ambiguity_reason"] = alias_info.get("ambiguity_reason")
            else:
                entry["current_train_number"] = alias_info["current_train_number"]
                entry["is_historical_alias"] = alias_info["is_historical_alias"]
            if alias_info.get("pending_updates"):
                entry["pending_update_count"] = len(alias_info["pending_updates"])
        if not compact:
            entry["classification_method"] = evidence_src
            entry["matched_keyword"] = None
            entry["has_conflict"] = v_status == "CONFLICT_RESOLVED"
            entry["conflict_reason"] = rec.get("evidence_reference") if v_status == "CONFLICT_RESOLVED" else None
        out[tn] = entry

    # Also expose verified, unambiguous, active current alias numbers
    # (e.g. 16124 renumbered from 20624 eff. 2027-01-01) so Live Map
    # category-map lookups resolve them without altering the canonical
    # 16,051-record registry JSON.
    for tn, alias_info in alias_index.items():
        if tn in out:
            continue
        if (
            not alias_info.get("is_ambiguous")
            and not alias_info.get("is_historical_alias")
            and alias_info.get("allow_classification_inheritance")
            and alias_info.get("category") in APPROVED_COLOR_PALETTE
        ):
            cat = alias_info["category"]
            evidence_src = alias_info.get("evidence_source") or "VERIFIED_ALIAS"
            entry = {
                "category": cat,
                "category_color": APPROVED_COLOR_PALETTE[cat],
                "display_category": cat,
                "service_type": alias_info.get("service_type") or cat,
                "category_id": _CONFIG_BY_NAME[cat]["category_id"],
                "service_identity": alias_info["service_identity"],
                "current_train_number": alias_info["current_train_number"],
                "is_historical_alias": False,
                "train_name": alias_info.get("canonical_name") or "",
                "source_station_name": None,
                "destination_station_name": None,
                "classification_source": f"VERIFIED_ALIAS:{evidence_src}",
                "verification_status": alias_info.get("verification_status") or "VERIFIED",
                "confidence": alias_info.get("confidence") or "HIGH",
                "evidence_source": evidence_src,
                "registry_version": reg_version,
            }
            if alias_info.get("pending_updates"):
                entry["pending_update_count"] = len(alias_info["pending_updates"])
            out[tn] = entry

    # Overlay verified (never provisional) resolutions produced by the persistent
    # background classification verifier so multiple clients receive updates automatically.
    try:
        from app.workers.classification_verifier import classification_verifier

        for tn, override in classification_verifier.get_verified_overrides().items():
            if override.get("category") in APPROVED_COLOR_PALETTE and not override.get("is_provisional"):
                prev_entry = out.get(tn)
                prev_seq = int(prev_entry.get("verification_seq", 0)) if prev_entry else 0
                new_seq = int(override.get("verification_seq", 0))
                if prev_entry is None or new_seq >= prev_seq:
                    out[tn] = {
                        **override,
                        "registry_version": override.get("registry_version") or reg_version,
                    }
    except Exception:
        pass

    return out


def get_verified_category_map_resilient(
    compact: bool = False,
) -> tuple[dict[str, dict[str, Any]], str, dict[str, Any]]:
    """
    Attempt to enrich with PostgreSQL catalogue rows, falling back seamlessly to
    the persistent verified classification registry when DB is unavailable.
    Returns (data_map, source_mode, readiness_meta).
    Raises RuntimeError if the verified classification registry itself is missing/corrupt.
    """
    from sqlalchemy.exc import SQLAlchemyError
    from app.core.database import SessionLocal
    from app.services.train_classification_service import load_classification_registry_with_meta

    _, reg_meta = load_classification_registry_with_meta()
    db = None
    try:
        db = SessionLocal()
        db.execute(text("SELECT 1"))
        data = get_verified_category_map(db, compact=compact)
        return data, "db+registry", {**reg_meta, "active_map_count": len(data)}
    except (SQLAlchemyError, OSError):
        data = get_verified_category_map(None, compact=compact)
        return data, "registry_only", {**reg_meta, "active_map_count": len(data)}
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                pass


def classify_train_numbers_batch(
    train_numbers: list[str],
    as_of_date: str | None = None,
    observations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Authoritatively classify a batch of active train numbers against the complete
    verified registry (+ DB catalogue when reachable + verified alias inheritance
    strictly when unambiguous and active on `as_of_date`).

    Resilient verified-publication guarantees:
    - Strictly preserves leading zeros and never guesses categories for unknown trains.
    - Explicitly classifies every record into one of the 7 lifecycle statuses:
      VERIFIED, VERIFIED_WITH_UPDATED_METADATA, UNRESOLVED, INVALID_IDENTIFIER,
      AMBIGUOUS_IDENTITY, NON_STANDARD_EXCLUDED, PENDING_VERIFICATION.
    - Records unknown/ambiguous/invalid entries into the bounded, deduplicated,
      backoff-aware diagnostic queue without mutating the verified registry.
    - Never auto-reclassifies verified records from Loko `type_id` alone.
    """
    import re
    import time
    from datetime import datetime, timedelta, timezone
    from app.services.train_identity_service import (
        detect_metadata_change_without_reclassifying,
        evaluate_live_tracking_eligibility,
        get_resilience_tracker,
        is_non_standard_shuttle,
        resolve_classification_via_verified_alias,
        resolve_service_identity,
    )

    cat_map, source_mode, readiness = get_verified_category_map_resilient(compact=True)
    tracker = get_resilience_tracker()
    now_epoch = time.time()
    today_ist = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date()

    obs_by_num: dict[str, dict[str, Any]] = {}
    for obs in observations or []:
        if not isinstance(obs, dict):
            continue
        k = str(obs.get("train_number") or obs.get("trainNumber") or "").strip()
        if k and k not in obs_by_num:
            obs_by_num[k] = obs

    from app.workers.classification_verifier import classification_verifier

    classifications: dict[str, dict[str, Any]] = {}
    provisional_classifications: dict[str, dict[str, Any]] = {}
    statuses: dict[str, str] = {}
    unresolved: list[str] = []
    invalid: list[str] = []
    ambiguous: list[str] = []
    excluded_non_standard: list[str] = []
    inactive_excluded: list[str] = []
    pending_verification: list[str] = []
    alias_resolved: list[str] = []
    detected_changes: list[dict[str, Any]] = []
    seen: set[str] = set()

    for raw in train_numbers:
        tn = str(raw or "").strip()
        obs = obs_by_num.get(tn)
        if not tn or not re.fullmatch(r"\d{4,6}", tn):
            if is_non_standard_shuttle(tn, obs):
                excluded_non_standard.append(str(raw))
                statuses[str(raw)] = "NON_STANDARD_EXCLUDED"
                tracker.record_unresolved(
                    train_number=str(raw),
                    verification_status="NON_STANDARD_EXCLUDED",
                    reason="NON_STANDARD_HERITAGE_SHUTTLE_IDENTIFIER",
                    observation=obs,
                )
            else:
                invalid.append(str(raw))
                statuses[str(raw)] = "INVALID_IDENTIFIER"
                tracker.record_unresolved(
                    train_number=str(raw),
                    verification_status="INVALID_IDENTIFIER",
                    reason="FAILED_NUMERIC_TRAIN_NUMBER_FORMAT",
                    observation=obs,
                )
            continue
        if tn in seen:
            continue
        seen.add(tn)

        # Eligibility gate: prioritize active/stationary-active Live Map trains only.
        # Inactive/stale/historical records remain queryable via /identity but do NOT
        # pollute the active unresolved verification queue.
        if obs is not None:
            elig = evaluate_live_tracking_eligibility(
                obs,
                now_epoch=now_epoch,
                today_ist=today_ist,
            )
            if not elig["is_eligible_for_live_map"]:
                inactive_excluded.append(tn)
                statuses[tn] = elig["state"]
                tracker.clear_resolved(tn)
                continue

        ident = resolve_service_identity(tn, as_of_date=as_of_date)
        if ident and ident.get("is_ambiguous"):
            ambiguous.append(tn)
            statuses[tn] = "AMBIGUOUS_IDENTITY"
            tracker.record_unresolved(
                train_number=tn,
                verification_status="AMBIGUOUS_IDENTITY",
                reason=ident.get("ambiguity_reason") or "AMBIGUOUS_SERVICE_IDENTITY",
                observation=obs,
                candidate_identities=[
                    {"service_identity": ident["service_identity"]},
                    *[
                        {"service_identity": sid}
                        for sid in ident.get("other_service_identities_for_number", [])
                    ],
                ],
            )
            continue

        entry = cat_map.get(tn)
        if entry and str(entry.get("verification_status") or "").upper() in ("UNVERIFIED", "PENDING_VERIFICATION"):
            pending_verification.append(tn)
            statuses[tn] = "PENDING_VERIFICATION"
            tracker.record_unresolved(
                train_number=tn,
                verification_status="PENDING_VERIFICATION",
                reason="REGISTRY_ENTRY_AWAITING_VERIFICATION",
                observation=obs,
                candidate_categories=[entry["category"]] if entry.get("category") else [],
            )
            continue

        if not entry or entry.get("category") not in readiness["color_palette"]:
            alias_ident = resolve_classification_via_verified_alias(tn, as_of_date=as_of_date)
            if alias_ident and alias_ident.get("category") in readiness["color_palette"]:
                cat = alias_ident["category"]
                entry = {
                    "category": cat,
                    "category_color": readiness["color_palette"][cat],
                    "display_category": cat,
                    "service_type": alias_ident["service_type"],
                    "service_identity": alias_ident["service_identity"],
                    "current_train_number": alias_ident["current_train_number"],
                    "is_historical_alias": alias_ident["is_historical_alias"],
                    "train_name": alias_ident["canonical_name"],
                    "classification_source": f"VERIFIED_ALIAS:{alias_ident['evidence_source']}",
                    "verification_status": alias_ident["verification_status"],
                    "confidence": alias_ident["confidence"],
                    "registry_version": readiness["classification_version"],
                }
                alias_resolved.append(tn)
                for ev in alias_ident.get("detected_changes") or []:
                    detected_changes.append({"train_number": tn, **ev})
                    tracker.record_change_event({"train_number": tn, **ev})
            elif ident and ident.get("pending_updates"):
                pending_verification.append(tn)
                statuses[tn] = "PENDING_VERIFICATION"
                tracker.record_unresolved(
                    train_number=tn,
                    verification_status="PENDING_VERIFICATION",
                    reason="ALIAS_OR_CATEGORY_UPDATE_PENDING_VERIFICATION",
                    observation=obs,
                    candidate_identities=[{"service_identity": ident["service_identity"]}],
                )
                continue
            else:
                unresolved.append(tn)
                statuses[tn] = "PROVISIONAL_UNVERIFIED"
                cand_ids = [{"service_identity": ident["service_identity"]}] if ident else []
                tracker.record_unresolved(
                    train_number=tn,
                    verification_status="PROVISIONAL_UNVERIFIED",
                    reason="NOT_FOUND_IN_VERIFIED_REGISTRY_OR_ALIASES",
                    observation=obs,
                    candidate_identities=cand_ids,
                )
                provisional_classifications[tn] = {
                    "category": "Others",
                    "category_color": readiness["color_palette"]["Others"],
                    "display_category": "Others",
                    "service_type": "Provisional Unverified",
                    "train_name": (obs or {}).get("train_name") or (obs or {}).get("trainName") or "",
                    "classification_source": "PROVISIONAL_UNVERIFIED",
                    "record_status": "PROVISIONAL_UNVERIFIED",
                    "verification_status": "PROVISIONAL_UNVERIFIED",
                    "is_provisional": True,
                    "confidence": "NONE",
                    "registry_version": readiness["classification_version"],
                }
                continue

        # Cleared any prior unresolved queue entry now that it is verified
        tracker.clear_resolved(tn)
        meta_change = detect_metadata_change_without_reclassifying(tn, entry, obs)
        if meta_change is not None:
            statuses[tn] = "VERIFIED_WITH_UPDATED_METADATA"
            detected_changes.append(meta_change)
            tracker.record_change_event(meta_change)
        else:
            statuses[tn] = "VERIFIED"

        classifications[tn] = entry

    all_resolved = (
        len(unresolved) == 0
        and len(invalid) == 0
        and len(ambiguous) == 0
        and len(pending_verification) == 0
        and readiness["registry_ready"]
    )
    can_publish_verified = readiness["registry_ready"] and len(classifications) > 0
    can_publish_live = readiness["registry_ready"] and (
        len(classifications) > 0 or len(provisional_classifications) > 0
    )

    tracker.update_batch_summary(
        {
            "registry_version": readiness["classification_version"],
            "source": source_mode,
            "total_requested": len(seen) + len(invalid) + len(excluded_non_standard),
            "classified_count": len(classifications),
            "provisional_count": len(provisional_classifications),
            "unresolved_count": len(unresolved),
            "invalid_count": len(invalid),
            "ambiguous_count": len(ambiguous),
            "excluded_non_standard_count": len(excluded_non_standard),
            "inactive_excluded_count": len(inactive_excluded),
            "pending_verification_count": len(pending_verification),
            "alias_resolved_count": len(alias_resolved),
            "detected_changes_count": len(detected_changes),
            "verification_seq": classification_verifier.current_seq(),
        }
    )

    return {
        "registry_ready": readiness["registry_ready"],
        "registry_version": readiness["classification_version"],
        "verification_seq": classification_verifier.current_seq(),
        "all_resolved": all_resolved,
        "can_publish_verified": can_publish_verified,
        "can_publish_live": can_publish_live,
        "source": source_mode,
        "total_requested": len(seen) + len(invalid) + len(excluded_non_standard),
        "classified_count": len(classifications),
        "provisional_count": len(provisional_classifications),
        "alias_resolved_count": len(alias_resolved),
        "alias_resolved_train_numbers": alias_resolved,
        "unresolved_count": len(unresolved),
        "unresolved_train_numbers": unresolved,
        "ambiguous_train_numbers": ambiguous,
        "pending_verification_train_numbers": pending_verification,
        "excluded_non_standard_train_numbers": excluded_non_standard,
        "inactive_excluded_train_numbers": inactive_excluded,
        "invalid_train_numbers": invalid,
        "statuses": statuses,
        "detected_changes": detected_changes,
        "color_palette": readiness["color_palette"],
        "classifications": classifications,
        "provisional_classifications": provisional_classifications,
    }
