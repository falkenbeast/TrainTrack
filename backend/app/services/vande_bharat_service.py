"""
Stage 22.2.1 — Vande Bharat Fleet Catalogue, NTES Readiness & Dry-Run Queue.

Uses the official PIB Ministry of Railways list (PRID=2288381, 23 Jul 2026):
- 81 Chair Car pairs (162 directional train numbers)
- 1 Sleeper pair (2 directional train numbers: 27575/27576)

Never overwrites conflicting existing TrainCatalogue timetables, never enables
bulk NTES polling, and keeps all cohort rows inactive by default.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.journey import Journey
from app.models.live_map import TrainCohortRegistry
from app.models.scrape_log import ScrapeExecutionLog
from app.models.train_catalogue import TrainCatalogue
from app.scrapers.ntes_scraper import NTES_URL
from app.services.fleet_source_adapters import check_request_governance

MASTER_JSON_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "data"
    / "vande_bharat_official_2026.json"
)


def load_official_vande_bharat_master() -> dict[str, Any]:
    with open(MASTER_JSON_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def reconcile_vande_bharat_catalogue_and_cohorts(db: Session) -> dict[str, Any]:
    """
    Reconcile all 164 official Vande Bharat train numbers against TrainCatalogue
    and register validated non-conflicting entries in TrainCohortRegistry under
    VANDE_BHARAT (with is_active=False).
    """
    master = load_official_vande_bharat_master()
    services = master["services"]
    now_utc = datetime.now(timezone.utc)
    pib_dt = datetime(2026, 7, 23, 11, 46, tzinfo=timezone.utc)  # 17:16 IST

    existing_cat = {
        c.train_number: c
        for c in db.execute(select(TrainCatalogue)).scalars().all()
    }
    existing_cohort = {
        r.train_number: r
        for r in db.execute(select(TrainCohortRegistry)).scalars().all()
    }

    already_vb: list[str] = []
    conflicts: list[dict[str, Any]] = []
    inserted_catalogue: list[str] = []
    registered_cohort: list[str] = []

    for svc in services:
        tn = svc["train_number"]
        variant = svc["variant"]
        vb_type = "VB Sleeper" if variant == "SLEEPER" else "VB"
        cat_row = existing_cat.get(tn)

        if cat_row is not None:
            is_vb_name = "vande bharat" in (cat_row.train_name or "").lower()
            is_vb_type = (cat_row.train_type or "").upper().startswith("VB")
            if is_vb_name or is_vb_type:
                cat_row.last_verified_at = now_utc
                already_vb.append(tn)
            else:
                # Preserve existing legacy timetable/name without overwriting
                conflicts.append(
                    {
                        "train_number": tn,
                        "existing_name": cat_row.train_name,
                        "existing_type": cat_row.train_type,
                        "existing_source": cat_row.source_name,
                        "official_vb_name": svc["train_name"],
                        "resolution": "PRESERVED_EXISTING_CONFLICT",
                    }
                )
                continue
        else:
            cat_row = TrainCatalogue(
                train_number=tn,
                train_name=svc["train_name"],
                train_type=vb_type,
                source_station_name=svc.get("origin_name"),
                destination_station_name=svc.get("destination_name"),
                source_name="PIB_RAILWAY_MINISTRY_PRID_2288381",
                source_updated_at=pib_dt,
                last_verified_at=now_utc,
                is_active=True,
            )
            db.add(cat_row)
            db.flush()
            existing_cat[tn] = cat_row
            inserted_catalogue.append(tn)

        # Register validated Vande Bharat service under VANDE_BHARAT cohort (inactive)
        reg = existing_cohort.get(tn)
        if reg is None:
            reg = TrainCohortRegistry(
                catalogue_id=cat_row.id,
                train_number=tn,
                cohort_group="VANDE_BHARAT",
                cohort_groups=["VANDE_BHARAT", "VANDE_BHARAT_EXPRESS"],
                priority_rank=20,
                category=vb_type,
                is_active=False,
            )
            db.add(reg)
            existing_cohort[tn] = reg
            registered_cohort.append(tn)
        else:
            groups = list(reg.cohort_groups or [])
            changed = False
            for g in ("VANDE_BHARAT", "VANDE_BHARAT_EXPRESS"):
                if g not in groups:
                    groups.append(g)
                    changed = True
            if reg.cohort_group != "VANDE_BHARAT":
                reg.cohort_group = "VANDE_BHARAT"
                reg.priority_rank = 20
                changed = True
            if changed:
                reg.cohort_groups = groups
                registered_cohort.append(tn)

    db.commit()

    return {
        "source": master["source"],
        "source_url": master["source_url"],
        "release_date": master["release_date"],
        "total_official_services": len(services),
        "chair_car_services": sum(1 for s in services if s["variant"] == "CHAIR_CAR"),
        "sleeper_services": sum(1 for s in services if s["variant"] == "SLEEPER"),
        "already_vande_bharat_in_catalogue": len(already_vb),
        "newly_inserted_into_catalogue": len(inserted_catalogue),
        "conflicting_legacy_entries": conflicts,
        "registered_in_vande_bharat_cohort": len(registered_cohort),
        "bulk_polling_active": False,
    }


def inspect_ntes_readiness(db: Session) -> dict[str, Any]:
    """
    Validate NTES readiness without initiating bulk scraping or bypassing
    any NTES session/WAF protections.
    """
    total_logs = int(db.scalar(select(func.count(ScrapeExecutionLog.id))) or 0)
    success_logs = int(
        db.scalar(
            select(func.count(ScrapeExecutionLog.id)).where(
                ScrapeExecutionLog.status == "SUCCESS"
            )
        )
        or 0
    )
    latest_log = db.execute(
        select(ScrapeExecutionLog).order_by(ScrapeExecutionLog.id.desc()).limit(1)
    ).scalar_one_or_none()

    total_journeys = int(db.scalar(select(func.count(Journey.id))) or 0)

    return {
        "individual_ntes_scheduler_enabled": bool(settings.NTES_SCHEDULER_ENABLED),
        "individual_ntes_interval_seconds": settings.NTES_REFRESH_INTERVAL_SECONDS,
        "ntes_endpoint_url": NTES_URL,
        "ntes_scraper_mechanism": "Playwright headless Chromium (on-demand individual train search + 8m single-train refresh)",
        "bulk_fleet_ingestion_enabled": bool(settings.FLEET_INGESTION_ENABLED),
        "bulk_ntes_authorized": False,
        "historical_scrape_logs_total": total_logs,
        "historical_scrape_logs_success": success_logs,
        "latest_scrape_status": latest_log.status if latest_log else None,
        "latest_scrape_at": (
            latest_log.executed_at.isoformat()
            if latest_log and latest_log.executed_at
            else None
        ),
        "ingested_journeys_count": total_journeys,
        "position_estimation_ready": True,
        "vande_bharat_readiness": _compute_vande_bharat_readiness(db),
        "limitations": [
            "NTES is a session/WAF-protected individual-train web enquiry portal with no authorized bulk endpoint.",
            "Community-verified CC BY-SA 4.0 timetables are populated where available; remaining PIB-only Vande Bharat services await authorized official timetables or individual NTES search.",
            "Bulk automated NTES polling remains strictly disabled.",
        ],
    }


TIMETABLES_JSON_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "vande_bharat_timetables_2026.json"
)

CONFLICT_RESOLUTION_NOTES: dict[str, dict[str, Any]] = {
    "22447": {
        "legacy_name": "Khajuraho Nizamuddin Express",
        "legacy_source": "indian_railway_data_mit",
        "official_pib_name": "New Delhi - Amb Andaura Vande Bharat Express",
        "resolution": "PRESERVED_FOR_MANUAL_REVIEW",
        "evidence": "Indian Railways reassigned 22447/22448 to New Delhi - Amb Andaura Vande Bharat Express; legacy 63-stop Khajuraho-NZM timetable preserved untouched to avoid destructive overwrite.",
    },
    "12461": {
        "legacy_name": "Mandore Express",
        "legacy_source": "indian_railway_data_mit",
        "official_pib_name": "Jodhpur - Sabarmati Vande Bharat Express",
        "resolution": "PRESERVED_FOR_MANUAL_REVIEW",
        "evidence": "Indian Railways reassigned 12461/12462 to Jodhpur - Sabarmati Vande Bharat Express (Mandore Express renumbered to 22995/22996); legacy 85-stop timetable preserved untouched.",
    },
    "12462": {
        "legacy_name": "Mandore Express",
        "legacy_source": "indian_railway_data_mit",
        "official_pib_name": "Jodhpur - Sabarmati Vande Bharat Express",
        "resolution": "PRESERVED_FOR_MANUAL_REVIEW",
        "evidence": "Reverse direction of 12461; legacy 85-stop Mandore Express timetable preserved untouched and flagged for manual review.",
    },
    "22926": {
        "legacy_name": "Paschim Express",
        "legacy_source": "indian_railway_data_mit",
        "official_pib_name": "Okha - Sabarmati Vande Bharat Express",
        "resolution": "PRESERVED_FOR_MANUAL_REVIEW",
        "evidence": "Indian Railways reassigned 22926 to Okha - Sabarmati Vande Bharat Express (Paschim Express is 12925/12926); legacy 236-stop timetable preserved untouched.",
    },
}

STATION_CODE_ALIASES: dict[str, str] = {
    "CSMT": "CSTM",
}

STATION_NAME_ALIASES: dict[str, str] = {
    "MUMBAI CSMT": "CSTM",
    "VARANASI JN": "BSB",
    "LUCKNOW CHARBAGH": "LKO",
    "BAREILLY JN": "BE",
    "PANDIT DEEN DAYAL UPADHYAYA JN": "DDU",
    "RAMPURHAT JN": "RPH",
    "KATWA JN": "KWAE",
    "AZIMGANJ JN": "AZ",
    "NEW JALPAIGURI JN": "NJP",
    "BAPUDHAM MOTIHARI": "BMKI",
    "NARKATIAGANJ JN": "NKE",
    "NEW ALIPURDUAR": "NOQ",
    "DAURAM MADHPURA": "DMH",
    "BARAHAT JN": "BHLE",
    "BHAGALPUR JN": "BGP",
    "ARA JN": "ARA",
    "MORADABAD JN": "MB",
    "HAPUR JN": "HPU",
    "MEERUT CITY JN": "MTC",
    "FORBESGANJ JN": "FBG",
    "ARARIYA COURT JN": "ARQ",
    "BANDEL JN": "BDC",
    "ALUABARI ROAD JN": "AUB",
    "NEW COOCH BEHAR JN": "NCB",
    "NEW BONGAIGAON JN": "NBQ",
    "KAMAKHYA JN": "KYQ",
}


def _normalize_station_name(name: str) -> str:
    import re

    n = re.sub(r"\([^)]*\)", "", name or "").upper()
    n = re.sub(r"\bRAILWAY STATION\b", "", n)
    n = re.sub(r"\bJUNCTION\b", "JN", n)
    n = re.sub(r"\bCANTONMENT\b", "CANTT", n)
    n = re.sub(r"\bTERMINAL\b", "T", n)
    n = re.sub(r"[^A-Z0-9 ]", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def _build_station_lookup(db: Session) -> tuple[dict[str, Any], dict[str, list[Any]]]:
    from app.models.station import Station

    stns = db.execute(select(Station)).scalars().all()
    by_code: dict[str, Station] = {s.station_code.upper(): s for s in stns if s.station_code}
    by_name: dict[str, list[Station]] = {}
    for s in stns:
        if s.station_name:
            by_name.setdefault(_normalize_station_name(s.station_name), []).append(s)
    return by_code, by_name


def _resolve_station_for_stop(
    stop: dict[str, Any],
    by_code: dict[str, Any],
    by_name: dict[str, list[Any]],
) -> Any | None:
    raw_code = (stop.get("station_code") or "").strip().upper()
    if raw_code:
        mapped_code = STATION_CODE_ALIASES.get(raw_code, raw_code)
        if mapped_code in by_code:
            return by_code[mapped_code]

    norm_name = _normalize_station_name(stop.get("station_name") or "")
    if norm_name in STATION_NAME_ALIASES:
        alias_code = STATION_NAME_ALIASES[norm_name]
        if alias_code in by_code:
            return by_code[alias_code]

    cands = by_name.get(norm_name, [])
    if len(cands) == 1:
        return cands[0]
    if len(cands) > 1:
        with_coords = [c for c in cands if c.latitude is not None and c.longitude is not None]
        if len(with_coords) == 1:
            return with_coords[0]
    return None


def enrich_vande_bharat_timetables(
    db: Session,
    *,
    timetables_path: Path | None = None,
) -> dict[str, Any]:
    """Idempotently populate TrainCatalogueStop for verified Vande Bharat timetables.

    Never overwrites conflicting legacy records (22447, 12461, 12462, 22926) and
    never fabricates station coordinates for unmatched stations.
    """
    from app.models.train_catalogue import TrainCatalogueStop

    path = timetables_path or TIMETABLES_JSON_PATH
    payload = json.loads(path.read_text(encoding="utf-8"))
    trains_data: dict[str, dict[str, Any]] = payload.get("trains", {})
    by_code, by_name = _build_station_lookup(db)
    now_utc = datetime.now(timezone.utc)

    enriched_trains: list[str] = []
    skipped_conflicts: list[str] = []
    stops_inserted = 0
    stops_updated = 0
    unmatched_stations: list[dict[str, Any]] = []
    missing_coord_stations: list[dict[str, Any]] = []

    for train_number, entry in sorted(trains_data.items()):
        if train_number in CONFLICT_RESOLUTION_NOTES:
            skipped_conflicts.append(train_number)
            continue

        cat = db.execute(
            select(TrainCatalogue).where(TrainCatalogue.train_number == train_number)
        ).scalar_one_or_none()
        if cat is None:
            continue

        raw_stops = sorted(entry.get("stops") or [], key=lambda s: int(s["sequence"]))
        if len(raw_stops) < 2:
            continue

        existing_stops = {
            s.sequence: s
            for s in db.execute(
                select(TrainCatalogueStop).where(
                    TrainCatalogueStop.train_number == train_number
                )
            )
            .scalars()
            .all()
        }

        resolved_codes: list[tuple[str | None, str]] = []
        for st in raw_stops:
            seq = int(st["sequence"])
            station_obj = _resolve_station_for_stop(st, by_code, by_name)
            if station_obj is not None:
                scode = station_obj.station_code.upper()
                sname = station_obj.station_name
                if station_obj.latitude is None or station_obj.longitude is None:
                    missing_coord_stations.append(
                        {"train_number": train_number, "station_code": scode, "station_name": sname}
                    )
            else:
                scode = (st.get("station_code") or "").strip().upper() or f"UNM_{seq}"
                sname = (st.get("station_name") or "").strip()
                unmatched_stations.append(
                    {"train_number": train_number, "sequence": seq, "station_code": st.get("station_code"), "station_name": sname}
                )

            resolved_codes.append((scode if not scode.startswith("UNM_") else None, sname))
            arr = st.get("scheduled_arrival")
            dep = st.get("scheduled_departure")
            day = int(st.get("journey_day") or 1)
            dist = st.get("distance_km")

            existing = existing_stops.get(seq)
            if existing is None:
                db.add(
                    TrainCatalogueStop(
                        catalogue_id=cat.id,
                        train_number=train_number,
                        sequence=seq,
                        station_code=scode,
                        station_name=sname,
                        scheduled_arrival=arr,
                        scheduled_departure=dep,
                        journey_day=day,
                        distance_km=dist,
                    )
                )
                stops_inserted += 1
            else:
                existing.catalogue_id = cat.id
                existing.station_code = scode
                existing.station_name = sname
                existing.scheduled_arrival = arr
                existing.scheduled_departure = dep
                existing.journey_day = day
                existing.distance_km = dist
                stops_updated += 1

        orig_code, orig_name = resolved_codes[0]
        dest_code, dest_name = resolved_codes[-1]
        if orig_code:
            cat.source_station_code = orig_code
        if orig_name:
            cat.source_station_name = orig_name
        if dest_code:
            cat.destination_station_code = dest_code
        if dest_name:
            cat.destination_station_name = dest_name

        last_dist = raw_stops[-1].get("distance_km")
        if last_dist is not None:
            cat.total_distance_km = float(last_dist)
        cat.source_name = "PIB_RAILWAY_MINISTRY_PRID_2288381"
        cat.source_updated_at = now_utc
        cat.last_verified_at = now_utc
        enriched_trains.append(train_number)

    db.commit()
    return {
        "enriched_trains_count": len(enriched_trains),
        "enriched_trains": enriched_trains,
        "skipped_conflicts": skipped_conflicts,
        "stops_inserted": stops_inserted,
        "stops_updated": stops_updated,
        "unmatched_stations_count": len(unmatched_stations),
        "unmatched_stations": unmatched_stations,
        "missing_coord_stations_count": len(missing_coord_stations),
        "missing_coord_stations": missing_coord_stations,
    }


def _compute_vande_bharat_readiness(db: Session) -> dict[str, Any]:
    from app.models.station import Station
    from app.models.train_catalogue import TrainCatalogueStop

    master = load_official_vande_bharat_master()
    official_nums = [s["train_number"] for s in master["services"]]
    cats = {
        c.train_number: c
        for c in db.execute(
            select(TrainCatalogue).where(TrainCatalogue.train_number.in_(official_nums))
        )
        .scalars()
        .all()
    }
    stops_rows = db.execute(
        select(TrainCatalogueStop).where(TrainCatalogueStop.train_number.in_(official_nums))
    ).scalars().all()
    stops_by_train: dict[str, list[Any]] = {}
    for st in stops_rows:
        stops_by_train.setdefault(st.train_number, []).append(st)

    coord_codes = {
        code.upper()
        for (code,) in db.execute(
            select(Station.station_code).where(
                Station.latitude.is_not(None),
                Station.longitude.is_not(None),
            )
        ).all()
        if code
    }

    active_vb_cohorts = int(
        db.scalar(
            select(func.count(TrainCohortRegistry.id)).where(
                TrainCohortRegistry.cohort_group == "VANDE_BHARAT",
                TrainCohortRegistry.is_active.is_(True),
            )
        )
        or 0
    )

    verified_timetable_ready: list[str] = []
    full_coord_ready: list[str] = []
    partial_station_flagged: list[dict[str, Any]] = []
    conflicts_flagged: list[str] = []
    missing_timetable: list[str] = []

    for num in official_nums:
        if num in CONFLICT_RESOLUTION_NOTES:
            conflicts_flagged.append(num)
            continue
        t_stops = stops_by_train.get(num, [])
        if len(t_stops) < 2:
            missing_timetable.append(num)
            continue
        verified_timetable_ready.append(num)
        missing_coords = [
            st.station_code
            for st in t_stops
            if st.station_code.upper() not in coord_codes
        ]
        if not missing_coords:
            full_coord_ready.append(num)
        else:
            partial_station_flagged.append(
                {"train_number": num, "unmapped_or_ungeocoded": missing_coords}
            )

    return {
        "official_services_total": len(official_nums),
        "catalogue_ready_count": len(cats),
        "verified_timetable_ready_count": len(verified_timetable_ready),
        "full_station_coord_ready_count": len(full_coord_ready),
        "position_estimation_ready_count": len(verified_timetable_ready),
        "individually_ntes_testable_count": len(official_nums) - len(conflicts_flagged),
        "conflicts_flagged_count": len(conflicts_flagged),
        "conflicts_flagged": conflicts_flagged,
        "partial_station_flagged": partial_station_flagged,
        "missing_timetable_count": len(missing_timetable),
        "active_vande_bharat_cohorts": active_vb_cohorts,
    }


def run_vande_bharat_dry_run_queue(
    db: Session,
    *,
    limit: int = 20,
    pause: bool = False,
    interval_seconds: float = 5.0,
    source_authorized: bool = False,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """
    Sequential dry-run queue demonstration for the VANDE_BHARAT cohort.
    Never triggers external NTES requests.
    """
    ref_now = now_utc or datetime.now(timezone.utc)
    if pause:
        return {
            "queue_state": "PAUSED",
            "external_requests_made": 0,
            "processed": 0,
            "items": [],
        }

    rows = (
        db.execute(
            select(TrainCohortRegistry)
            .where(TrainCohortRegistry.cohort_group == "VANDE_BHARAT")
            .order_by(
                TrainCohortRegistry.priority_rank.asc(),
                TrainCohortRegistry.train_number.asc(),
            )
            .limit(limit * 2)
        )
        .scalars()
        .all()
    )

    seen: set[str] = set()
    queue_items: list[dict[str, Any]] = []
    for idx, r in enumerate(rows):
        if r.train_number in seen:
            continue
        seen.add(r.train_number)

        decision = check_request_governance(
            source_identifier="NTES_INDIVIDUAL",
            access_method="BULK_LIVE_MAP",
            cohort_row=r,
            dry_run=False,
            fleet_enabled=source_authorized,
            now_utc=ref_now,
        )
        scheduled_ts = ref_now + timedelta(seconds=idx * interval_seconds)
        queue_items.append(
            {
                "queue_position": len(queue_items) + 1,
                "train_number": r.train_number,
                "cohort_group": r.cohort_group,
                "category": r.category,
                "priority_rank": r.priority_rank,
                "scheduled_request_at": scheduled_ts.isoformat(),
                "live_ntes_governance": decision.reason,
                "dry_run_status": "DRY_RUN_QUEUED",
                "retry_count": r.retry_count,
            }
        )
        if len(queue_items) >= limit:
            break

    total_vb_cohort = int(
        db.scalar(
            select(func.count(TrainCohortRegistry.id)).where(
                TrainCohortRegistry.cohort_group == "VANDE_BHARAT"
            )
        )
        or 0
    )

    return {
        "queue_state": "DRY_RUN_READY",
        "total_vande_bharat_cohort": total_vb_cohort,
        "interval_seconds": interval_seconds,
        "external_requests_made": 0,
        "live_ntes_worker_enabled": False,
        "processed": len(queue_items),
        "items": queue_items,
    }
