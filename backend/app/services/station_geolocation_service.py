from collections.abc import Iterable
import math
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.infrastructure import RailwayInfrastructureFeature
from app.models.station import Station
from app.services.station_service import get_station_by_code, sync_station_location
from app.utils.ntes_normalizer import normalize_station_code, normalize_station_name

VERIFIED_STATION_CODE_ALIASES: dict[str, str] = {
    "DDU": "MGS",     # Pt. Deen Dayal Upadhyaya Jn (formerly Mughalsarai)
    "PRYJ": "ALD",    # Prayagraj Jn (formerly Allahabad Jn)
    "PCOI": "COI",    # Prayagraj Chheoki (formerly Chheoki)
    "AYC": "FD",      # Ayodhya Cantt (formerly Faizabad Jn)
    "MCDA": "ANTU",   # Maa Chandika Devi Dham Antu (formerly Antu)
}

_INFRA_STATION_TYPES = ("station", "halt", "junction")


def validate_coordinates(latitude: Any, longitude: Any) -> tuple[float, float]:
    """
    Validate WGS 84 latitude [-90, 90] and longitude [-180, 180].
    Rejects booleans, non-numeric values, NaN, and infinity.
    """
    if isinstance(latitude, bool) or isinstance(longitude, bool):
        raise ValueError("Coordinates cannot be boolean values.")

    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError) as error:
        raise ValueError("Latitude and longitude must be numeric.") from error

    if not (math.isfinite(lat) and math.isfinite(lon)):
        raise ValueError("Latitude and longitude must be finite numbers.")
    if not (-90.0 <= lat <= 90.0):
        raise ValueError(f"Latitude {lat} is out of valid range [-90, 90].")
    if not (-180.0 <= lon <= 180.0):
        raise ValueError(f"Longitude {lon} is out of valid range [-180, 180].")

    return lat, lon


def is_within_india_bounds(latitude: float, longitude: float) -> bool:
    """Soft bounding check for Indian railway network coordinates."""
    return 6.0 <= latitude <= 37.6 and 68.0 <= longitude <= 97.5


def update_station_coordinates(
    db: Session,
    station_code: str | None,
    latitude: Any,
    longitude: Any,
    *,
    station_name: str | None = None,
    zone: str | None = None,
    state: str | None = None,
    overwrite_existing: bool = False,
    create_if_missing: bool = True,
    source: str | None = None,
) -> dict[str, Any]:
    """
    Validate and persist station coordinates matched strictly by station_code.
    Never infers coordinates from station_name alone.
    """
    code = normalize_station_code(station_code)
    if not code:
        raise ValueError("A valid station_code is required for geolocation updates.")

    lat, lon = validate_coordinates(latitude, longitude)
    station = get_station_by_code(db, code)

    if station is None:
        if not create_if_missing:
            return {
                "status": "SKIPPED_MISSING",
                "station_code": code,
                "source": source,
            }
        clean_name = normalize_station_name(station_name) or code
        station = Station(
            station_code=code,
            station_name=clean_name,
            zone=zone,
            state=state,
        )
        sync_station_location(station, lat, lon)
        db.add(station)
        db.flush()
        return {
            "status": "CREATED",
            "station_id": station.id,
            "station_code": station.station_code,
            "within_india_bounds": is_within_india_bounds(lat, lon),
            "source": source,
        }

    has_existing = (
        station.latitude is not None
        and station.longitude is not None
        and station.location is not None
    )
    if has_existing and not overwrite_existing:
        return {
            "status": "SKIPPED_EXISTING",
            "station_id": station.id,
            "station_code": station.station_code,
            "source": source,
        }

    sync_station_location(station, lat, lon)
    if zone and not station.zone:
        station.zone = zone
    if state and not station.state:
        station.state = state
    db.flush()

    return {
        "status": "UPDATED",
        "station_id": station.id,
        "station_code": station.station_code,
        "within_india_bounds": is_within_india_bounds(lat, lon),
        "source": source,
    }


def bulk_import_station_coordinates(
    db: Session,
    records: Iterable[dict[str, Any]],
    *,
    dry_run: bool = False,
    overwrite_existing: bool = False,
    create_if_missing: bool = True,
    default_source: str | None = None,
    commit: bool = True,
) -> dict[str, Any]:
    """
    Safely bulk-import verified station coordinates with duplicate detection,
    validation, dry-run support, and transaction safety.
    """
    summary: dict[str, Any] = {
        "dry_run": dry_run,
        "total_rows": 0,
        "created": 0,
        "updated": 0,
        "skipped_existing": 0,
        "skipped_missing": 0,
        "skipped_duplicate": 0,
        "conflicting": 0,
        "invalid": 0,
        "suspicious": [],
        "conflicts": [],
        "errors": [],
    }
    seen_coords: dict[str, tuple[float, float]] = {}

    savepoint = db.begin_nested() if dry_run else None
    try:
        for idx, row in enumerate(records, start=1):
            summary["total_rows"] += 1
            if not isinstance(row, dict):
                summary["invalid"] += 1
                summary["errors"].append(f"Row {idx}: expected object/dict.")
                continue

            code = normalize_station_code(row.get("station_code"))
            if not code:
                summary["invalid"] += 1
                summary["errors"].append(f"Row {idx}: missing station_code.")
                continue

            try:
                lat, lon = validate_coordinates(row.get("latitude"), row.get("longitude"))
            except ValueError as error:
                summary["invalid"] += 1
                summary["errors"].append(f"Row {idx} ({code}): {error}")
                continue

            if code in seen_coords:
                prev_lat, prev_lon = seen_coords[code]
                if abs(prev_lat - lat) > 1e-4 or abs(prev_lon - lon) > 1e-4:
                    summary["conflicting"] += 1
                    summary["conflicts"].append(
                        f"{code}: ({prev_lat}, {prev_lon}) vs ({lat}, {lon})"
                    )
                else:
                    summary["skipped_duplicate"] += 1
                continue
            seen_coords[code] = (lat, lon)

            if not is_within_india_bounds(lat, lon):
                summary["suspicious"].append(f"{code}: ({lat}, {lon})")

            try:
                outcome = update_station_coordinates(
                    db,
                    code,
                    lat,
                    lon,
                    station_name=row.get("station_name"),
                    zone=row.get("zone"),
                    state=row.get("state"),
                    overwrite_existing=overwrite_existing,
                    create_if_missing=create_if_missing,
                    source=row.get("source") or default_source,
                )
            except ValueError as error:
                summary["invalid"] += 1
                summary["errors"].append(f"Row {idx} ({code}): {error}")
                continue

            status = outcome["status"]
            if status == "CREATED":
                summary["created"] += 1
            elif status == "UPDATED":
                summary["updated"] += 1
            elif status == "SKIPPED_EXISTING":
                summary["skipped_existing"] += 1
            elif status == "SKIPPED_MISSING":
                summary["skipped_missing"] += 1

        if dry_run:
            if savepoint is not None:
                savepoint.rollback()
        elif commit:
            db.commit()
    except SQLAlchemyError:
        if savepoint is not None:
            savepoint.rollback()
        else:
            db.rollback()
        raise

    return summary


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in kilometers between two WGS 84 points."""
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    )
    return r * 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _are_coordinates_clustered(
    coords: list[tuple[float, float]],
    max_distance_km: float = 2.0,
) -> bool:
    """Return True if all candidate coordinates lie within max_distance_km of the first."""
    if len(coords) <= 1:
        return True
    ref_lat, ref_lon = coords[0]
    return all(
        _haversine_km(ref_lat, ref_lon, lat, lon) <= max_distance_km
        for lat, lon in coords[1:]
    )


def _valid_india_pair(lat: Any, lon: Any) -> tuple[float, float] | None:
    if lat is None or lon is None:
        return None
    try:
        vlat, vlon = validate_coordinates(lat, lon)
    except ValueError:
        return None
    if not is_within_india_bounds(vlat, vlon):
        return None
    return vlat, vlon


def audit_station_coordinates(db: Session) -> dict[str, Any]:
    """Audit all Station records for coordinate completeness, validity, and duplicates."""
    stations = db.execute(select(Station).order_by(Station.id)).scalars().all()
    total = len(stations)
    valid_count = 0
    missing: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    seen_codes: dict[str, int] = {}

    for st in stations:
        code = normalize_station_code(st.station_code) or ""
        if code:
            seen_codes[code] = seen_codes.get(code, 0) + 1

        if st.latitude is None or st.longitude is None:
            missing.append(
                {
                    "id": st.id,
                    "station_code": st.station_code,
                    "station_name": st.station_name,
                }
            )
            continue

        if _valid_india_pair(st.latitude, st.longitude) is None:
            invalid.append(
                {
                    "id": st.id,
                    "station_code": st.station_code,
                    "station_name": st.station_name,
                    "latitude": st.latitude,
                    "longitude": st.longitude,
                }
            )
        else:
            valid_count += 1

    duplicates = [code for code, count in seen_codes.items() if count > 1]
    return {
        "total_stations": total,
        "valid_coordinates_count": valid_count,
        "missing_coordinates_count": len(missing),
        "invalid_coordinates_count": len(invalid),
        "duplicate_station_codes": duplicates,
        "missing_stations": missing,
        "invalid_stations": invalid,
    }


def resolve_station_coordinates(db: Session, station: Station) -> dict[str, Any]:
    """
    Resolve coordinates for a Station using a 6-tier verified hierarchy:
    1. Station's own valid coordinates.
    2. Normalized station code / VERIFIED_STATION_CODE_ALIASES in Station master.
    3. Unambiguous Station name match in Station master (within 2 km).
    4. RailwayInfrastructureFeature by station_code (or verified alias).
    5. RailwayInfrastructureFeature by unambiguous station name (within 2 km).
    6. RailwayInfrastructureFeature already linked by station_id.
    """
    unresolved = {
        "status": "UNRESOLVED",
        "latitude": None,
        "longitude": None,
        "source": None,
        "matched_infra_id": None,
        "candidates_count": 0,
    }

    # Tier 1: Station master's own coordinates
    own_pair = _valid_india_pair(station.latitude, station.longitude)
    if own_pair is not None:
        return {
            "status": "RESOLVED",
            "latitude": own_pair[0],
            "longitude": own_pair[1],
            "source": "STATION_MASTER",
            "matched_infra_id": None,
            "candidates_count": 1,
        }

    norm_code = normalize_station_code(station.station_code)
    candidate_codes: list[str] = []
    if norm_code:
        candidate_codes.append(norm_code)
        alias = VERIFIED_STATION_CODE_ALIASES.get(norm_code)
        if alias and alias not in candidate_codes:
            candidate_codes.append(alias)

    # Tier 2: Normalized / alias station code in Station master
    for code in candidate_codes:
        matched_st = db.execute(
            select(Station).where(
                func.upper(func.trim(Station.station_code)) == code,
                Station.id != station.id,
                Station.latitude.is_not(None),
                Station.longitude.is_not(None),
            )
        ).scalars().first()
        if matched_st is not None:
            pair = _valid_india_pair(matched_st.latitude, matched_st.longitude)
            if pair is not None:
                return {
                    "status": "RESOLVED",
                    "latitude": pair[0],
                    "longitude": pair[1],
                    "source": "STATION_CODE_ALIAS",
                    "matched_infra_id": None,
                    "candidates_count": 1,
                }

    # Tier 3: RailwayInfrastructureFeature by station_code (or alias)
    if candidate_codes:
        infra_code_rows = db.execute(
            select(RailwayInfrastructureFeature).where(
                RailwayInfrastructureFeature.feature_type.in_(_INFRA_STATION_TYPES),
                func.upper(func.trim(RailwayInfrastructureFeature.station_code)).in_(
                    candidate_codes
                ),
                RailwayInfrastructureFeature.centroid_lat.is_not(None),
                RailwayInfrastructureFeature.centroid_lon.is_not(None),
            )
        ).scalars().all()
        valid_infra = [
            (row, pair)
            for row in infra_code_rows
            if (pair := _valid_india_pair(row.centroid_lat, row.centroid_lon)) is not None
        ]
        if valid_infra:
            pairs = [pair for _, pair in valid_infra]
            if _are_coordinates_clustered(pairs):
                return {
                    "status": "RESOLVED",
                    "latitude": pairs[0][0],
                    "longitude": pairs[0][1],
                    "source": "OSM_INFRA_CODE",
                    "matched_infra_id": valid_infra[0][0].id,
                    "candidates_count": len(pairs),
                }
            return {
                "status": "AMBIGUOUS",
                "latitude": None,
                "longitude": None,
                "source": "OSM_INFRA_CODE",
                "matched_infra_id": None,
                "candidates_count": len(pairs),
            }

    # Tier 4: RailwayInfrastructureFeature by unambiguous name (when OSM lacks a conflicting code)
    norm_name = normalize_station_name(station.station_name)
    if norm_name and norm_name != "UNKNOWN":
        infra_name_rows = db.execute(
            select(RailwayInfrastructureFeature).where(
                RailwayInfrastructureFeature.feature_type.in_(_INFRA_STATION_TYPES),
                func.upper(func.trim(RailwayInfrastructureFeature.name)) == norm_name,
                RailwayInfrastructureFeature.centroid_lat.is_not(None),
                RailwayInfrastructureFeature.centroid_lon.is_not(None),
            )
        ).scalars().all()
        valid_infra = [
            (row, pair)
            for row in infra_name_rows
            if (pair := _valid_india_pair(row.centroid_lat, row.centroid_lon)) is not None
            and (
                not row.station_code
                or normalize_station_code(row.station_code) in candidate_codes
            )
        ]
        if valid_infra:
            pairs = [pair for _, pair in valid_infra]
            if _are_coordinates_clustered(pairs):
                return {
                    "status": "RESOLVED",
                    "latitude": pairs[0][0],
                    "longitude": pairs[0][1],
                    "source": "OSM_INFRA_NAME",
                    "matched_infra_id": valid_infra[0][0].id,
                    "candidates_count": len(pairs),
                }
            return {
                "status": "AMBIGUOUS",
                "latitude": None,
                "longitude": None,
                "source": "OSM_INFRA_NAME",
                "matched_infra_id": None,
                "candidates_count": len(pairs),
            }

    # Tier 6: Linked RailwayInfrastructureFeature by station_id
    if station.id is not None:
        linked_rows = db.execute(
            select(RailwayInfrastructureFeature).where(
                RailwayInfrastructureFeature.station_id == station.id,
                RailwayInfrastructureFeature.centroid_lat.is_not(None),
                RailwayInfrastructureFeature.centroid_lon.is_not(None),
            )
        ).scalars().all()
        valid_infra = [
            (row, pair)
            for row in linked_rows
            if (pair := _valid_india_pair(row.centroid_lat, row.centroid_lon)) is not None
        ]
        if valid_infra:
            pairs = [pair for _, pair in valid_infra]
            if _are_coordinates_clustered(pairs):
                return {
                    "status": "RESOLVED",
                    "latitude": pairs[0][0],
                    "longitude": pairs[0][1],
                    "source": "OSM_INFRA_LINKED",
                    "matched_infra_id": valid_infra[0][0].id,
                    "candidates_count": len(pairs),
                }

    return unresolved


def enrich_missing_station_coordinates(
    db: Session,
    *,
    dry_run: bool = False,
    commit: bool = True,
) -> dict[str, Any]:
    """
    Resolve and persist coordinates for all Station rows currently missing
    latitude or longitude. Links matched RailwayInfrastructureFeature.station_id
    when unlinked.
    """
    missing_stations = db.execute(
        select(Station)
        .where(Station.latitude.is_(None) | Station.longitude.is_(None))
        .order_by(Station.id)
    ).scalars().all()

    report: dict[str, Any] = {
        "dry_run": dry_run,
        "total_missing_checked": len(missing_stations),
        "resolved_count": 0,
        "ambiguous_count": 0,
        "unresolved_count": 0,
        "linked_infra_count": 0,
        "by_source": {},
        "resolved_stations": [],
        "ambiguous_stations": [],
        "unresolved_stations": [],
    }

    savepoint = db.begin_nested() if dry_run else None
    try:
        for st in missing_stations:
            res = resolve_station_coordinates(db, st)
            status = res["status"]
            if status == "RESOLVED":
                lat = res["latitude"]
                lon = res["longitude"]
                src = res["source"] or "UNKNOWN"
                sync_station_location(st, lat, lon)

                infra_id = res.get("matched_infra_id")
                if infra_id is not None:
                    infra_row = db.get(RailwayInfrastructureFeature, infra_id)
                    if infra_row is not None and infra_row.station_id is None:
                        infra_row.station_id = st.id
                        report["linked_infra_count"] += 1

                report["resolved_count"] += 1
                report["by_source"][src] = report["by_source"].get(src, 0) + 1
                report["resolved_stations"].append(
                    {
                        "id": st.id,
                        "station_code": st.station_code,
                        "station_name": st.station_name,
                        "latitude": lat,
                        "longitude": lon,
                        "source": src,
                        "matched_infra_id": infra_id,
                    }
                )
            elif status == "AMBIGUOUS":
                report["ambiguous_count"] += 1
                report["ambiguous_stations"].append(
                    {
                        "id": st.id,
                        "station_code": st.station_code,
                        "station_name": st.station_name,
                        "source": res.get("source"),
                        "candidates_count": res.get("candidates_count"),
                    }
                )
            else:
                report["unresolved_count"] += 1
                report["unresolved_stations"].append(
                    {
                        "id": st.id,
                        "station_code": st.station_code,
                        "station_name": st.station_name,
                    }
                )

        if dry_run:
            if savepoint is not None:
                savepoint.rollback()
        elif commit:
            db.commit()
    except SQLAlchemyError:
        if savepoint is not None:
            savepoint.rollback()
        else:
            db.rollback()
        raise

    return report
