from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path
import threading
from typing import Any

from shapely.geometry import Point, shape
from shapely.strtree import STRtree
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.infrastructure import RailwayInfrastructureFeature
from app.models.station import Station

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
INDIA_STATES_GEOJSON = DATA_DIR / "india_states.geojson"

_STATE_NAME_NORMALIZATION = {
    "Orissa": "Odisha",
    "Uttaranchal": "Uttarakhand",
    "Andaman and Nicobar": "Andaman and Nicobar Islands",
}

# Authoritative railway zones for principal terminals/hubs where DataMeet omitted zone
VERIFIED_HUB_ZONES: dict[str, str] = {
    "LKO": "NR",
    "LJN": "NER",
    "NDLS": "NR",
    "DLI": "NR",
    "NZM": "NR",
    "ANVT": "NR",
    "DEE": "NR",
    "HWH": "ER",
    "SDAH": "ER",
    "KOAA": "ER",
    "SHM": "SER",
    "CSTM": "CR",
    "LTT": "CR",
    "DR": "CR",
    "MMCT": "WR",
    "BCT": "WR",
    "BDTS": "WR",
    "MAS": "SR",
    "MS": "SR",
    "MSB": "SR",
    "TBM": "SR",
    "SBC": "SWR",
    "YPR": "SWR",
    "SMVB": "SWR",
    "SC": "SCR",
    "HYB": "SCR",
    "KCG": "SCR",
    "BZA": "SCR",
    "PNBE": "ECR",
    "RJPB": "ECR",
    "DNR": "ECR",
    "MGS": "ECR",
    "JP": "NWR",
    "BPL": "WCR",
    "RKMP": "WCR",
    "JBP": "WCR",
    "BBS": "ECoR",
    "TVC": "SR",
    "KCVL": "SR",
    "CDG": "NR",
    "GHY": "NFR",
    "KYQ": "NFR",
    "RNC": "SER",
    "HTE": "SER",
    "R": "SECR",
    "DDN": "NR",
    "CNB": "NCR",
    "ALD": "NCR",
    "PRYJ": "NCR",
    "AGC": "NCR",
    "ADI": "WR",
    "BRC": "WR",
    "ST": "WR",
    "PUNE": "CR",
    "NGP": "CR",
    "BSL": "CR",
    "GKP": "NER",
    "BSB": "NR",
    "ASN": "ER",
    "ET": "WCR",
    "JAT": "NR",
    "MAO": "KR",
}

_BOUNDARY_LOCK = threading.Lock()
_BOUNDARY_INDEX: tuple[STRtree, list[Any], list[str]] | None = None

_ENRICHMENT_LOCK = threading.Lock()
_ENRICHMENT_CACHE: dict[str, dict[str, Any]] | None = None

# Canonical Indian Railways zone normalization map (abbreviations and official/variant names).
# Deliberately excludes generic "IR" / "Indian Railways", metro operators, foreign railways,
# and noisy multi-entity tags so ambiguous values are never forced into a zone.
_ZONE_NORMALIZATION_MAP: dict[str, str] = {
    "CR": "CR",
    "CENTRAL RAILWAY": "CR",
    "CENTRAL RAILWAYS": "CR",
    "ER": "ER",
    "EASTERN RAILWAY": "ER",
    "EASTERN RAILWAYS": "ER",
    "ECR": "ECR",
    "EAST CENTRAL RAILWAY": "ECR",
    "EAST CENTRAL RAILWAYS": "ECR",
    "ECOR": "ECoR",
    "EAST COAST RAILWAY": "ECoR",
    "NR": "NR",
    "NORTHERN RAILWAY": "NR",
    "NCR": "NCR",
    "NORTH CENTRAL RAILWAY": "NCR",
    "NER": "NER",
    "NORTH EASTERN RAILWAY": "NER",
    "NORTH EAST RAILWAY": "NER",
    "NFR": "NFR",
    "NORTHEAST FRONTIER RAILWAY": "NFR",
    "DARJEELING HIMALAYAN RAILWAY": "NFR",
    "NWR": "NWR",
    "NORTH WESTERN RAILWAY": "NWR",
    "SR": "SR",
    "SOUTHERN RAILWAY": "SR",
    "SCR": "SCR",
    "SOUTH CENTRAL RAILWAY": "SCR",
    "SOUTH CENTRAL RAILWAYS": "SCR",
    "SER": "SER",
    "SOUTH EASTERN RAILWAY": "SER",
    "SECR": "SECR",
    "SOUTH EAST CENTRAL RAILWAY": "SECR",
    "SWR": "SWR",
    "SOUTH WESTERN RAILWAY": "SWR",
    "WR": "WR",
    "WESTERN RAILWAY": "WR",
    "WCR": "WCR",
    "WEST CENTRAL RAILWAY": "WCR",
    "KR": "KR",
    "KRCL": "KR",
    "KONKAN RAILWAY": "KR",
    "KONKAN RAILWAY CORPORATION LIMITED": "KR",
    "SCOR": "SCoR",
    "SOUTH COAST RAILWAY": "SCoR",
}


def normalize_railway_zone(raw_zone: str | None) -> str | None:
    """Normalize a zone abbreviation or official railway zone name, rejecting placeholders like '?'."""
    if not raw_zone:
        return None
    cleaned = " ".join(str(raw_zone).strip().split())
    if not cleaned or cleaned in {"?", "-", "N/A", "NA", "NULL", "NONE", "UNKNOWN"}:
        return None
    return _ZONE_NORMALIZATION_MAP.get(cleaned.upper())


def invalidate_enrichment_cache() -> None:
    global _ENRICHMENT_CACHE
    with _ENRICHMENT_LOCK:
        _ENRICHMENT_CACHE = None


def _load_state_boundary_index() -> tuple[STRtree, list[Any], list[str]] | None:
    global _BOUNDARY_INDEX
    if _BOUNDARY_INDEX is not None:
        return _BOUNDARY_INDEX
    with _BOUNDARY_LOCK:
        if _BOUNDARY_INDEX is not None:
            return _BOUNDARY_INDEX
        if not INDIA_STATES_GEOJSON.exists():
            return None
        raw = json.loads(INDIA_STATES_GEOJSON.read_text(encoding="utf-8"))
        geoms: list[Any] = []
        names: list[str] = []
        for feat in raw.get("features", []):
            geom_dict = feat.get("geometry")
            props = feat.get("properties") or {}
            raw_name = str(props.get("NAME_1") or props.get("name") or "").strip()
            if not geom_dict or not raw_name:
                continue
            geom = shape(geom_dict)
            if not geom.is_valid:
                geom = geom.buffer(0)
            norm_name = _STATE_NAME_NORMALIZATION.get(raw_name, raw_name)
            geoms.append(geom)
            names.append(norm_name)
        if not geoms:
            return None
        tree = STRtree(geoms)
        _BOUNDARY_INDEX = (tree, geoms, names)
        return _BOUNDARY_INDEX


def lookup_state_by_point_in_polygon(
    latitude: float | None,
    longitude: float | None,
    *,
    boundary_ambiguous_deg: float = 0.015,
) -> dict[str, Any]:
    """
    Determine Indian state/UT using Shapely STRtree point-in-polygon against
    local India administrative boundaries.
    - Returns state=None if coordinates are invalid or outside India boundaries.
    - Flags near_boundary=True if the point lies within ~1.6 km of another state boundary.
    """
    if latitude is None or longitude is None:
        return {"state": None, "source": "NO_COORDS", "near_boundary": False}
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError):
        return {"state": None, "source": "INVALID_COORDS", "near_boundary": False}
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return {"state": None, "source": "INVALID_COORDS", "near_boundary": False}

    idx = _load_state_boundary_index()
    if idx is None:
        return {"state": None, "source": "NO_BOUNDARY_DATA", "near_boundary": False}

    tree, geoms, names = idx
    pt = Point(lon, lat)
    candidate_indices = tree.query(pt)
    containing = [i for i in candidate_indices if geoms[i].contains(pt)]

    if len(containing) != 1:
        # Either outside all polygons or on an overlapping/ambiguous seam
        return {
            "state": None,
            "source": "OUTSIDE_OR_AMBIGUOUS" if len(containing) == 0 else "AMBIGUOUS_OVERLAP",
            "near_boundary": len(containing) > 1,
        }

    matched_idx = containing[0]
    matched_state = names[matched_idx]

    # Check proximity to neighbouring state boundaries (~1.6 km)
    dist_to_own_boundary = geoms[matched_idx].boundary.distance(pt)
    near_boundary = dist_to_own_boundary < boundary_ambiguous_deg

    return {
        "state": matched_state,
        "source": "POINT_IN_POLYGON",
        "near_boundary": bool(near_boundary),
    }


def _load_osm_station_operator_zones(db: Session) -> dict[int, set[str]]:
    """
    Collect normalized Indian Railways zone codes from OSM station-linked
    RailwayInfrastructureFeature metadata_json->>'operator'.
    """
    rows = db.execute(
        text(
            """
            SELECT station_id, metadata_json->>'operator' AS op
            FROM railway_infrastructure_features
            WHERE station_id IS NOT NULL
              AND metadata_json IS NOT NULL
              AND metadata_json ? 'operator'
              AND COALESCE(metadata_json->>'subway', '') <> 'yes'
              AND COALESCE(metadata_json->>'station', '') NOT IN ('subway', 'light_rail', 'monorail')
            """
        )
    ).all()
    by_station_id: dict[int, set[str]] = defaultdict(set)
    for station_id, op in rows:
        nz = normalize_railway_zone(op)
        if nz and station_id is not None:
            by_station_id[int(station_id)].add(nz)
    return by_station_id


def _build_enrichment_cache(db: Session) -> dict[str, dict[str, Any]]:
    """
    Build an in-memory map of station_code -> {state, zone, state_source, zone_source,
    zone_confidence, zone_conflict, near_boundary}.
    - Never overwrites valid stored Station.state or Station.zone.
    - Rejects placeholder stored zones such as '?'.
    - Uses point-in-polygon against india_states.geojson for missing states.
    - Resolves missing zones from VERIFIED_HUB_ZONES and unanimous OSM station operator tags.
    - Never infers zone from state boundaries or geographical proximity, and leaves conflicts unresolved.
    """
    rows = db.execute(
        select(
            Station.id,
            Station.station_code,
            Station.latitude,
            Station.longitude,
            Station.state,
            Station.zone,
        )
    ).all()
    osm_zones_by_id = _load_osm_station_operator_zones(db)

    cache: dict[str, dict[str, Any]] = {}
    for station_id, code_raw, lat, lon, stored_state, stored_zone_raw in rows:
        code = str(code_raw or "").strip().upper()
        if not code:
            continue

        if stored_state:
            eff_state = stored_state
            state_source = "STORED_VERIFIED"
            near_boundary = False
        else:
            pip = lookup_state_by_point_in_polygon(lat, lon)
            eff_state = pip["state"]
            state_source = pip["source"]
            near_boundary = pip["near_boundary"]

        stored_zone = normalize_railway_zone(stored_zone_raw)
        osm_candidates = osm_zones_by_id.get(int(station_id), set())
        osm_unanimous = next(iter(osm_candidates)) if len(osm_candidates) == 1 else None
        osm_has_conflict = len(osm_candidates) > 1
        zone_conflict = False

        if stored_zone:
            eff_zone = stored_zone
            zone_source = "STORED_VERIFIED"
            zone_confidence = "HIGH"
            if osm_has_conflict or (osm_unanimous and osm_unanimous != stored_zone):
                zone_conflict = True
        elif code in VERIFIED_HUB_ZONES:
            eff_zone = VERIFIED_HUB_ZONES[code]
            zone_source = "VERIFIED_HUB_REGISTRY"
            zone_confidence = "HIGH"
            if osm_has_conflict or (osm_unanimous and osm_unanimous != eff_zone):
                zone_conflict = True
        elif osm_unanimous:
            eff_zone = osm_unanimous
            zone_source = "OSM_STATION_OPERATOR"
            zone_confidence = "MEDIUM"
        elif osm_has_conflict:
            eff_zone = None
            zone_source = "CONFLICTING_OSM_OPERATOR"
            zone_confidence = "NONE"
            zone_conflict = True
        else:
            eff_zone = None
            zone_source = "UNRESOLVED"
            zone_confidence = "NONE"

        cache[code] = {
            "state": eff_state,
            "zone": eff_zone,
            "state_source": state_source,
            "zone_source": zone_source,
            "zone_confidence": zone_confidence,
            "zone_conflict": zone_conflict,
            "near_boundary": near_boundary,
        }
    return cache


def get_station_enrichment_map(db: Session) -> dict[str, dict[str, Any]]:
    global _ENRICHMENT_CACHE
    if _ENRICHMENT_CACHE is not None:
        return _ENRICHMENT_CACHE
    with _ENRICHMENT_LOCK:
        if _ENRICHMENT_CACHE is None:
            _ENRICHMENT_CACHE = _build_enrichment_cache(db)
        return _ENRICHMENT_CACHE


def resolve_station_state_zone(
    db: Session,
    *,
    station_code: str,
    stored_state: str | None,
    stored_zone: str | None,
    latitude: float | None = None,
    longitude: float | None = None,
) -> tuple[str | None, str | None]:
    code = str(station_code or "").strip().upper()
    norm_stored_zone = normalize_railway_zone(stored_zone)
    if stored_state and norm_stored_zone:
        return stored_state, norm_stored_zone
    enrichment = get_station_enrichment_map(db).get(code)
    if enrichment is None and latitude is not None and longitude is not None and not stored_state:
        pip = lookup_state_by_point_in_polygon(latitude, longitude)
        return (
            pip["state"],
            norm_stored_zone or VERIFIED_HUB_ZONES.get(code),
        )
    enr = enrichment or {}
    return (
        stored_state or enr.get("state"),
        norm_stored_zone or enr.get("zone") or VERIFIED_HUB_ZONES.get(code),
    )


def audit_station_enrichment_coverage(db: Session) -> dict[str, Any]:
    """
    Produce an exact before/after coverage audit across all stations in the database,
    including zone source distribution, confidence distribution, and conflict counts.
    """
    rows = db.execute(
        select(
            Station.station_code,
            Station.station_name,
            Station.latitude,
            Station.longitude,
            Station.state,
            Station.zone,
        )
    ).all()

    enrichment_map = get_station_enrichment_map(db)
    total = len(rows)
    valid_coords = 0
    before_state = 0
    before_zone_raw = 0
    before_zone_valid = 0
    before_both = 0
    after_state = 0
    after_zone = 0
    after_both = 0
    newly_enriched_state = 0
    newly_enriched_zone = 0
    near_boundary_stations: list[dict[str, Any]] = []
    conflicting_zone_stations: list[dict[str, Any]] = []
    zone_source_counts: Counter[str] = Counter()
    zone_confidence_counts: Counter[str] = Counter()

    for code_raw, name, lat, lon, stored_state, stored_zone_raw in rows:
        code = str(code_raw or "").strip().upper()
        norm_stored_zone = normalize_railway_zone(stored_zone_raw)
        if lat is not None and lon is not None:
            valid_coords += 1
        if stored_state:
            before_state += 1
        if stored_zone_raw:
            before_zone_raw += 1
        if norm_stored_zone:
            before_zone_valid += 1
        if stored_state and norm_stored_zone:
            before_both += 1

        enr = enrichment_map.get(code, {})
        eff_state = stored_state or enr.get("state")
        eff_zone = norm_stored_zone or enr.get("zone")
        z_source = enr.get("zone_source", "STORED_VERIFIED" if norm_stored_zone else "UNRESOLVED")
        z_conf = enr.get("zone_confidence", "HIGH" if norm_stored_zone else "NONE")
        zone_source_counts[z_source] += 1
        zone_confidence_counts[z_conf] += 1

        if eff_state:
            after_state += 1
            if not stored_state:
                newly_enriched_state += 1
        if eff_zone:
            after_zone += 1
            if not norm_stored_zone:
                newly_enriched_zone += 1
        if eff_state and eff_zone:
            after_both += 1
        if enr.get("near_boundary"):
            near_boundary_stations.append(
                {
                    "station_code": code,
                    "station_name": name,
                    "assigned_state": eff_state,
                    "latitude": lat,
                    "longitude": lon,
                }
            )
        if enr.get("zone_conflict"):
            conflicting_zone_stations.append(
                {
                    "station_code": code,
                    "station_name": name,
                    "resolved_zone": eff_zone,
                    "zone_source": z_source,
                }
            )

    return {
        "total_stations": total,
        "valid_coordinates": valid_coords,
        "before": {
            "has_state": before_state,
            "missing_state": total - before_state,
            "has_zone_raw": before_zone_raw,
            "has_zone_valid": before_zone_valid,
            "placeholder_zone_count": before_zone_raw - before_zone_valid,
            "missing_zone": total - before_zone_valid,
            "has_both": before_both,
        },
        "after": {
            "has_state": after_state,
            "missing_state": total - after_state,
            "has_zone": after_zone,
            "missing_zone": total - after_zone,
            "zone_coverage_pct": round((after_zone / total) * 100.0, 2) if total else 0.0,
            "has_both": after_both,
        },
        "newly_enriched_state": newly_enriched_state,
        "newly_enriched_zone": newly_enriched_zone,
        "zone_source_distribution": dict(zone_source_counts),
        "zone_confidence_distribution": dict(zone_confidence_counts),
        "conflicting_zone_count": len(conflicting_zone_stations),
        "conflicting_zone_sample": conflicting_zone_stations[:25],
        "manual_verification_count": len(near_boundary_stations),
        "manual_verification_sample": near_boundary_stations[:15],
    }


def get_station_platform_info(db: Session, station: Station) -> dict[str, Any]:
    """
    Return strictly verified platform count (linked via station_id) and optional
    unverified OSM-mapped platform feature count within 350m.
    Never counts tracks as platforms and never fabricates counts.
    """
    verified_count = int(
        db.execute(
            select(func.count(RailwayInfrastructureFeature.id)).where(
                RailwayInfrastructureFeature.station_id == station.id,
                RailwayInfrastructureFeature.feature_type == "platform",
            )
        ).scalar_one()
        or 0
    )
    if verified_count > 0:
        return {
            "platform_count": verified_count,
            "platform_count_verified": True,
            "mapped_osm_platform_count": verified_count,
            "platform_source": "VERIFIED_LINKED_OSM",
        }

    osm_nearby = 0
    if station.location is not None:
        osm_nearby = int(
            db.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM railway_infrastructure_features rif
                    WHERE rif.feature_type = 'platform'
                      AND ST_DWithin(rif.geometry::geography, (SELECT location FROM stations WHERE id = :sid), 350)
                    """
                ),
                {"sid": station.id},
            ).scalar_one()
            or 0
        )

    return {
        "platform_count": None,
        "platform_count_verified": False,
        "mapped_osm_platform_count": osm_nearby,
        "platform_source": "OSM_INCOMPLETE" if osm_nearby > 0 else "UNAVAILABLE",
    }
