"""
Database-Driven Live Map service for TrainTrack (Falkenbeast Labs).

Provides:
1. Configurable freshness classification based strictly on observation_timestamp.
2. Reusable position upsert + deduplicated observation history.
3. Pipeline to convert eligible existing Journey/TrainPosition observations into
   lightweight LiveTrainPosition rows using the existing position estimator.
4. Read-only Live Map API queries (bbox, freshness, category, summary).
5. Inactive-by-default TrainCohortRegistry population from TrainCatalogue.train_type.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import logging
import math
from typing import Any

from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.models.journey import Journey
from app.models.live_map import (
    LivePositionObservation,
    LiveTrainPosition,
    TrainCohortRegistry,
)
from app.models.station import Station
from app.models.train import Train
from app.models.train_catalogue import TrainCatalogue
from app.models.train_position import TrainPosition
from app.tracking.position_estimator import estimate_journey_position

logger = logging.getLogger("traintrack.live_map")

INDIA_LAT_MIN = 5.0
INDIA_LAT_MAX = 38.0
INDIA_LON_MIN = 67.0
INDIA_LON_MAX = 98.5

VALID_COHORT_GROUPS = (
    "RAJDHANI_EXPRESS",
    "VANDE_BHARAT",
    "VANDE_BHARAT_EXPRESS",
    "TOP_100",
    "TOP_500",
    "TOP_1000",
    "BROADER_NETWORK",
)


def evaluate_journey_eligibility(
    journey_status: str | None,
    position_status: str | None,
) -> tuple[bool, str]:
    """
    Only RUNNING journeys with a defensible in-transit or confirmed-at-station
    position qualify for Live Map display. COMPLETED and YET_TO_START journeys
    are strictly ineligible.
    """
    j_stat = (journey_status or "").strip().upper()
    p_stat = (position_status or "").strip().upper()

    if j_stat == "COMPLETED" or p_stat == "COMPLETED":
        return False, "INELIGIBLE_COMPLETED"
    if j_stat == "YET_TO_START" or p_stat == "YET_TO_START":
        return False, "INELIGIBLE_YET_TO_START"
    if j_stat != "RUNNING":
        return False, f"INELIGIBLE_{j_stat or 'UNKNOWN'}"
    if p_stat in ("POSITION_UNAVAILABLE", ""):
        return False, "UNAVAILABLE_NO_COORDS"
    return True, "ELIGIBLE_RUNNING"


def is_valid_india_coordinate(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    try:
        la = float(lat)
        lo = float(lon)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(la) and math.isfinite(lo)):
        return False
    if la == 0.0 and lo == 0.0:
        return False
    return INDIA_LAT_MIN <= la <= INDIA_LAT_MAX and INDIA_LON_MIN <= lo <= INDIA_LON_MAX


def classify_freshness(
    observation_timestamp: datetime | None,
    *,
    now_utc: datetime | None = None,
    fresh_minutes: int | None = None,
    aging_minutes: int | None = None,
) -> str:
    """
    Classify freshness strictly from the underlying source observation timestamp.
    A recalculation of an old observation never turns it into FRESH.
    """
    if observation_timestamp is None:
        return "UNKNOWN"

    ref = now_utc or datetime.now(timezone.utc)
    obs = (
        observation_timestamp.replace(tzinfo=timezone.utc)
        if observation_timestamp.tzinfo is None
        else observation_timestamp.astimezone(timezone.utc)
    )
    fresh_lim = (
        fresh_minutes if fresh_minutes is not None else settings.LIVE_MAP_FRESH_MINUTES
    )
    aging_lim = (
        aging_minutes if aging_minutes is not None else settings.LIVE_MAP_AGING_MINUTES
    )

    age_min = max(0.0, (ref - obs).total_seconds() / 60.0)
    if age_min <= fresh_lim:
        return "FRESH"
    if age_min <= aging_lim:
        return "AGING"
    return "STALE"


def upsert_live_position_observation(
    db: Session,
    *,
    train_number: str,
    journey_date: date,
    latitude: float,
    longitude: float,
    source_identifier: str,
    calculation_method: str,
    observation_timestamp: datetime | None = None,
    source_updated_at: datetime | None = None,
    train_name: str | None = None,
    train_category: str | None = None,
    last_known_station_code: str | None = None,
    last_known_station_name: str | None = None,
    confidence_score: float | None = None,
    matched_to_catalogue: bool = False,
    is_estimated: bool = True,
    is_eligible: bool = True,
    eligibility_reason: str = "ELIGIBLE_RUNNING",
    source_journey_id: int | None = None,
    source_position_id: int | None = None,
    catalogue_id: int | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """
    Validate coordinates, compute freshness from observation_timestamp, upsert
    LiveTrainPosition, and append a deduplicated LivePositionObservation.
    """
    if not is_valid_india_coordinate(latitude, longitude):
        raise ValueError(
            f"Coordinates ({latitude}, {longitude}) are outside India bounds or invalid."
        )

    ref_now = now_utc or datetime.now(timezone.utc)
    lat = float(latitude)
    lon = float(longitude)
    freshness = classify_freshness(observation_timestamp, now_utc=ref_now)
    point_wkt = WKTElement(f"POINT({lon} {lat})", srid=4326)

    existing = db.execute(
        select(LiveTrainPosition).where(
            LiveTrainPosition.train_number == train_number,
            LiveTrainPosition.journey_date == journey_date,
        )
    ).scalar_one_or_none()

    if existing is not None:
        # Never overwrite a newer observation with an older one
        if (
            existing.observation_timestamp is not None
            and observation_timestamp is not None
            and observation_timestamp < existing.observation_timestamp
        ):
            existing.freshness_status = classify_freshness(
                existing.observation_timestamp, now_utc=ref_now
            )
            return {
                "action": "preserved_newer",
                "live_position": existing,
                "observation_appended": False,
            }

        existing.train_name = train_name or existing.train_name
        existing.train_category = train_category or existing.train_category
        existing.latitude = lat
        existing.longitude = lon
        existing.location = point_wkt
        existing.last_known_station_code = last_known_station_code
        existing.last_known_station_name = last_known_station_name
        existing.observation_timestamp = observation_timestamp
        existing.source_updated_at = source_updated_at
        existing.ingested_at = ref_now
        existing.source_identifier = source_identifier
        existing.calculation_method = calculation_method
        existing.confidence_score = confidence_score
        existing.freshness_status = freshness
        existing.matched_to_catalogue = matched_to_catalogue
        existing.is_estimated = is_estimated
        existing.is_eligible = is_eligible
        existing.eligibility_reason = eligibility_reason
        existing.source_journey_id = source_journey_id
        existing.source_position_id = source_position_id
        existing.catalogue_id = catalogue_id
        live_row = existing
        action = "updated"
    else:
        live_row = LiveTrainPosition(
            train_number=train_number,
            train_name=train_name,
            train_category=train_category,
            journey_date=journey_date,
            latitude=lat,
            longitude=lon,
            location=point_wkt,
            last_known_station_code=last_known_station_code,
            last_known_station_name=last_known_station_name,
            observation_timestamp=observation_timestamp,
            source_updated_at=source_updated_at,
            ingested_at=ref_now,
            source_identifier=source_identifier,
            calculation_method=calculation_method,
            confidence_score=confidence_score,
            freshness_status=freshness,
            matched_to_catalogue=matched_to_catalogue,
            is_estimated=is_estimated,
            is_eligible=is_eligible,
            eligibility_reason=eligibility_reason,
            source_journey_id=source_journey_id,
            source_position_id=source_position_id,
            catalogue_id=catalogue_id,
        )
        db.add(live_row)
        action = "inserted"

    # Deduplicate historical observations when observation_timestamp + coords + source unchanged
    latest_obs = db.execute(
        select(LivePositionObservation)
        .where(
            LivePositionObservation.train_number == train_number,
            LivePositionObservation.journey_date == journey_date,
        )
        .order_by(LivePositionObservation.id.desc())
        .limit(1)
    ).scalar_one_or_none()

    is_duplicate = False
    if latest_obs is not None:
        same_ts = latest_obs.observation_timestamp == observation_timestamp
        same_coords = (
            round(latest_obs.latitude, 5) == round(lat, 5)
            and round(latest_obs.longitude, 5) == round(lon, 5)
        )
        same_src = latest_obs.source_identifier == source_identifier
        if same_ts and same_coords and same_src:
            is_duplicate = True

    observation_appended = False
    if not is_duplicate:
        db.add(
            LivePositionObservation(
                train_number=train_number,
                journey_date=journey_date,
                latitude=lat,
                longitude=lon,
                observation_timestamp=observation_timestamp,
                ingested_at=ref_now,
                source_identifier=source_identifier,
                confidence_score=confidence_score,
                calculation_method=calculation_method,
                freshness_status=freshness,
            )
        )
        observation_appended = True

    db.flush()
    return {
        "action": action,
        "live_position": live_row,
        "observation_appended": observation_appended,
    }


def sync_live_map_from_existing_observations(
    db: Session,
    *,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """
    Convert eligible existing Journey + TrainPosition observations into
    lightweight LiveTrainPosition records using the existing position estimator.
    Never triggers NTES scraping and never fabricates coordinates.
    """
    ref_now = now_utc or datetime.now(timezone.utc)
    journeys = (
        db.execute(
            select(Journey)
            .options(selectinload(Journey.train))
            .order_by(Journey.id.asc())
        )
        .scalars()
        .all()
    )

    train_numbers = sorted(
        {j.train.train_number for j in journeys if j.train and j.train.train_number}
    )
    catalogue_by_num: dict[str, TrainCatalogue] = {}
    if train_numbers:
        cat_rows = (
            db.execute(
                select(TrainCatalogue).where(TrainCatalogue.train_number.in_(train_numbers))
            )
            .scalars()
            .all()
        )
        catalogue_by_num = {c.train_number: c for c in cat_rows}

    stats = {
        "journeys_inspected": len(journeys),
        "eligible_processed": 0,
        "ineligible_marked": 0,
        "unavailable_skipped": 0,
        "errors": 0,
        "observations_appended": 0,
    }

    for journey in journeys:
        try:
            train = journey.train
            if train is None or not train.train_number:
                stats["unavailable_skipped"] += 1
                continue

            j_stat = (journey.journey_status or "").strip().upper()
            if j_stat != "RUNNING":
                _, reason = evaluate_journey_eligibility(journey.journey_status, None)
                existing_row = db.execute(
                    select(LiveTrainPosition).where(
                        LiveTrainPosition.train_number == train.train_number,
                        LiveTrainPosition.journey_date == journey.journey_date,
                    )
                ).scalar_one_or_none()
                if existing_row is not None:
                    existing_row.is_eligible = False
                    existing_row.eligibility_reason = reason
                stats["ineligible_marked"] += 1
                continue

            est = estimate_journey_position(db, journey, now_utc=ref_now)
            eligible_est, reason_est = evaluate_journey_eligibility(
                journey.journey_status, est.get("position_status")
            )
            if not eligible_est:
                existing_row = db.execute(
                    select(LiveTrainPosition).where(
                        LiveTrainPosition.train_number == train.train_number,
                        LiveTrainPosition.journey_date == journey.journey_date,
                    )
                ).scalar_one_or_none()
                if existing_row is not None:
                    existing_row.is_eligible = False
                    existing_row.eligibility_reason = reason_est
                stats["ineligible_marked"] += 1
                continue

            lat = est.get("latitude")
            lon = est.get("longitude")
            if not is_valid_india_coordinate(lat, lon):
                stats["unavailable_skipped"] += 1
                continue

            cur_pos = db.execute(
                select(TrainPosition).where(
                    TrainPosition.journey_id == journey.id,
                    TrainPosition.is_current.is_(True),
                )
            ).scalar_one_or_none()

            obs_ts = est.get("source_updated_at")
            if isinstance(obs_ts, str):
                obs_ts = datetime.fromisoformat(obs_ts)
            if obs_ts is None and cur_pos is not None:
                obs_ts = cur_pos.source_updated_at or cur_pos.last_departed_at

            cat = catalogue_by_num.get(train.train_number)
            category = (cat.train_type if cat and cat.train_type else None) or train.train_type
            station_info = (
                est.get("last_departed_station")
                or est.get("upcoming_station")
                or {}
            )

            res = upsert_live_position_observation(
                db,
                train_number=train.train_number,
                journey_date=journey.journey_date,
                latitude=float(lat),
                longitude=float(lon),
                source_identifier="NTES_ESTIMATOR",
                calculation_method=str(est.get("estimation_method") or "ESTIMATED"),
                observation_timestamp=obs_ts,
                source_updated_at=obs_ts,
                train_name=train.train_name or (cat.train_name if cat else None),
                train_category=category,
                last_known_station_code=station_info.get("station_code"),
                last_known_station_name=station_info.get("station_name"),
                confidence_score=est.get("confidence_score"),
                matched_to_catalogue=cat is not None,
                is_estimated=est.get("position_status") != "CONFIRMED_AT_STATION",
                source_journey_id=journey.id,
                source_position_id=cur_pos.id if cur_pos else None,
                catalogue_id=cat.id if cat else None,
                now_utc=ref_now,
            )
            stats["eligible_processed"] += 1
            if res["observation_appended"]:
                stats["observations_appended"] += 1
        except Exception as exc:
            logger.warning(
                "Live map pipeline skipped journey %s: %s",
                journey.id,
                exc.__class__.__name__,
            )
            stats["errors"] += 1

    db.commit()
    return stats


def _serialize_live_position(
    row: LiveTrainPosition,
    *,
    now_utc: datetime,
) -> dict[str, Any]:
    freshness = classify_freshness(row.observation_timestamp, now_utc=now_utc)
    return {
        "train_number": row.train_number,
        "train_name": row.train_name,
        "train_category": row.train_category,
        "journey_date": row.journey_date.isoformat(),
        "latitude": row.latitude,
        "longitude": row.longitude,
        "last_known_station_code": row.last_known_station_code,
        "last_known_station_name": row.last_known_station_name,
        "observation_timestamp": (
            row.observation_timestamp.isoformat() if row.observation_timestamp else None
        ),
        "source_updated_at": (
            row.source_updated_at.isoformat() if row.source_updated_at else None
        ),
        "ingested_at": row.ingested_at.isoformat() if row.ingested_at else None,
        "freshness_status": freshness,
        "confidence_score": row.confidence_score,
        "is_estimated": row.is_estimated,
        "matched_to_catalogue": row.matched_to_catalogue,
        "source_identifier": row.source_identifier,
        "calculation_method": row.calculation_method,
    }


def get_live_map_trains(
    db: Session,
    *,
    min_lon: float | None = None,
    min_lat: float | None = None,
    max_lon: float | None = None,
    max_lat: float | None = None,
    freshness: str | None = None,
    category: str | None = None,
    limit: int = 200,
    offset: int = 0,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Read-only query for latest eligible Live Map train positions."""
    ref_now = now_utc or datetime.now(timezone.utc)
    stmt = (
        select(LiveTrainPosition)
        .where(LiveTrainPosition.is_eligible.is_(True))
        .order_by(
            LiveTrainPosition.ingested_at.desc(),
            LiveTrainPosition.train_number.asc(),
        )
    )

    if None not in (min_lon, min_lat, max_lon, max_lat):
        if float(min_lon) >= float(max_lon) or float(min_lat) >= float(max_lat):
            raise ValueError("Invalid bounding box coordinates.")
        stmt = stmt.where(
            LiveTrainPosition.longitude >= float(min_lon),
            LiveTrainPosition.longitude <= float(max_lon),
            LiveTrainPosition.latitude >= float(min_lat),
            LiveTrainPosition.latitude <= float(max_lat),
        )

    if category and category.strip().upper() != "ALL":
        stmt = stmt.where(func.lower(LiveTrainPosition.train_category) == category.strip().lower())

    rows = db.execute(stmt).scalars().all()
    serialized = [_serialize_live_position(r, now_utc=ref_now) for r in rows]

    counts = {"FRESH": 0, "AGING": 0, "STALE": 0, "UNKNOWN": 0}
    for item in serialized:
        counts[item["freshness_status"]] = counts.get(item["freshness_status"], 0) + 1

    fresh_filter = (freshness or "").strip().upper()
    if fresh_filter and fresh_filter != "ALL":
        if fresh_filter not in counts:
            raise ValueError("Invalid freshness filter.")
        serialized = [i for i in serialized if i["freshness_status"] == fresh_filter]

    total = len(serialized)
    sliced = serialized[offset : offset + limit]

    return {
        "count": len(sliced),
        "total": total,
        "limit": limit,
        "offset": offset,
        "summary": {
            "fresh": counts["FRESH"],
            "aging": counts["AGING"],
            "stale": counts["STALE"],
            "unknown": counts["UNKNOWN"],
        },
        "items": sliced,
    }


def get_live_map_summary(
    db: Session,
    *,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    ref_now = now_utc or datetime.now(timezone.utc)
    rows = db.execute(select(LiveTrainPosition)).scalars().all()
    counts = {"FRESH": 0, "AGING": 0, "STALE": 0, "UNKNOWN": 0}
    eligible_count = 0
    ineligible_count = 0
    last_ingested: datetime | None = None
    last_obs: datetime | None = None

    for r in rows:
        if r.is_eligible:
            eligible_count += 1
            st = classify_freshness(r.observation_timestamp, now_utc=ref_now)
            counts[st] = counts.get(st, 0) + 1
            if r.ingested_at and (last_ingested is None or r.ingested_at > last_ingested):
                last_ingested = r.ingested_at
            if r.observation_timestamp and (last_obs is None or r.observation_timestamp > last_obs):
                last_obs = r.observation_timestamp
        else:
            ineligible_count += 1

    # Count RUNNING journeys that lack a valid LiveTrainPosition (unavailable)
    total_journeys = int(db.scalar(select(func.count(Journey.id))) or 0)
    running_journeys = int(
        db.scalar(
            select(func.count(Journey.id)).where(Journey.journey_status == "RUNNING")
        )
        or 0
    )
    ineligible_journeys = max(total_journeys - running_journeys, 0)
    unavailable_running = max(running_journeys - eligible_count, 0)

    return {
        "total_positions": eligible_count,
        "eligible_running_positions": eligible_count,
        "ineligible_journey_positions": max(ineligible_count, ineligible_journeys),
        "unavailable_positions": unavailable_running,
        "fresh": counts["FRESH"],
        "aging": counts["AGING"],
        "stale": counts["STALE"],
        "unknown": counts["UNKNOWN"],
        "last_pipeline_execution": last_ingested.isoformat() if last_ingested else None,
        "last_source_observation": last_obs.isoformat() if last_obs else None,
        "freshness_thresholds": {
            "fresh_minutes": settings.LIVE_MAP_FRESH_MINUTES,
            "aging_minutes": settings.LIVE_MAP_AGING_MINUTES,
        },
    }


def classify_catalogue_cohort(train_type: str | None) -> tuple[str, list[str], int]:
    """
    Classify a TrainCatalogue entry using explicit train_type metadata only.
    Never invents Top 100 / Top 500 rankings or Vande Bharat classifications
    when absent from catalogue metadata.
    """
    ttype = (train_type or "").strip()
    t_upper = ttype.upper()
    if t_upper in ("RAJ", "RAJDHANI"):
        return "RAJDHANI_EXPRESS", ["RAJDHANI_EXPRESS"], 10
    if t_upper in ("VB", "VB SLEEPER", "VANDE BHARAT"):
        return "VANDE_BHARAT", ["VANDE_BHARAT", "VANDE_BHARAT_EXPRESS"], 20
    if t_upper in (
        "SHTB", "SHATABDI",
        "JSHTB", "JAN SHATABDI",
        "DRNT", "DURONTO",
        "GR", "GARIB RATH",
        "SF", "SUPERFAST",
        "SKR", "SAMPARK KRANTI",
    ):
        return "TOP_1000", ["TOP_1000"], 100
    return "BROADER_NETWORK", ["BROADER_NETWORK"], 1000


def sync_train_cohort_registry(db: Session) -> dict[str, int]:
    """
    Populate or update TrainCohortRegistry from TrainCatalogue.train_type
    with is_active=False so no automated polling is activated.
    """
    cats = (
        db.execute(select(TrainCatalogue).where(TrainCatalogue.is_active.is_(True)))
        .scalars()
        .all()
    )
    existing_by_num = {
        r.train_number: r
        for r in db.execute(select(TrainCohortRegistry)).scalars().all()
    }

    inserted = 0
    updated = 0
    for c in cats:
        cohort, groups, prio = classify_catalogue_cohort(c.train_type)
        existing = existing_by_num.get(c.train_number)
        if existing is not None:
            if not existing.cohort_groups:
                existing.cohort_groups = groups
                existing.cohort_group = cohort
                existing.priority_rank = prio
                updated += 1
            continue

        db.add(
            TrainCohortRegistry(
                catalogue_id=c.id,
                train_number=c.train_number,
                cohort_group=cohort,
                cohort_groups=groups,
                priority_rank=prio,
                category=(c.train_type or "").strip() or None,
                is_active=False,
            )
        )
        inserted += 1

    db.commit()
    return {"total_catalogue": len(cats), "inserted": inserted, "updated": updated}
