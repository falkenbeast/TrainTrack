import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from typing import Any

import httpx
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert


PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal, dispose_engine  # noqa: E402
from app.models.train_catalogue import TrainCatalogue, TrainCatalogueStop  # noqa: E402
from app.utils.ntes_normalizer import (  # noqa: E402
    normalize_station_code,
    normalize_station_name,
    normalize_whitespace,
)


DEFAULT_DATASET_URL = (
    "https://raw.githubusercontent.com/prasenjit-27/Indian-Railway-Data/main/trains.json"
)
DEFAULT_SOURCE_NAME = "indian_railway_data_mit"
DEFAULT_SOURCE_UPDATED_AT = datetime(2026, 8, 30, 3, 31, 17, tzinfo=timezone.utc)
DAY_ORDER = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


def download_catalogue_dataset(dest_path: Path, url: str = DEFAULT_DATASET_URL) -> Path:
    """Download the MIT-licensed Indian-Railway-Data trains.json file automatically."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with httpx.stream("GET", url, follow_redirects=True, timeout=120.0) as resp:
        resp.raise_for_status()
        with dest_path.open("wb") as handle:
            for chunk in resp.iter_bytes(chunk_size=65536):
                handle.write(chunk)
    return dest_path


def normalize_catalogue_train_number(raw: Any) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip().upper()
    if not text or not re.fullmatch(r"\d{4,6}", text):
        return None
    return text


def format_running_days(raw: Any) -> str | None:
    if not isinstance(raw, dict):
        if isinstance(raw, str) and raw.strip():
            return raw.strip()[:40]
        return None
    active = [d for d in DAY_ORDER if raw.get(d) is True]
    if not active:
        return None
    if len(active) == 7:
        return "Daily"
    return ",".join(d.title() for d in active)


def _safe_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        num = float(val)
        return num if num >= 0 else None
    except (TypeError, ValueError):
        return None


def _safe_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def run_catalogue_import(
    input_path: Path,
    *,
    dataset_url: str = DEFAULT_DATASET_URL,
    source_name: str = DEFAULT_SOURCE_NAME,
    source_updated_at: datetime | None = DEFAULT_SOURCE_UPDATED_AT,
    dry_run: bool = False,
    batch_size: int = 500,
    limit: int | None = None,
) -> dict[str, Any]:
    if not input_path.exists():
        download_catalogue_dataset(input_path, url=dataset_url)

    raw_records = json.loads(input_path.read_text(encoding="utf-8"))
    if not isinstance(raw_records, list):
        raise ValueError("Expected trains.json root to be a JSON array.")

    summary: dict[str, Any] = {
        "dry_run": dry_run,
        "source_name": source_name,
        "total_raw_records": len(raw_records),
        "valid_trains": 0,
        "duplicate_trains_skipped": 0,
        "invalid_trains_skipped": 0,
        "total_stops": 0,
        "invalid_stops_skipped": 0,
        "unique_station_codes": 0,
    }

    seen_trains: set[str] = set()
    unique_stations: set[str] = set()
    train_batch: list[dict[str, Any]] = []
    stops_by_train: dict[str, list[dict[str, Any]]] = {}

    db = SessionLocal()
    try:
        def flush_batch() -> None:
            if not train_batch or dry_run:
                train_batch.clear()
                stops_by_train.clear()
                return

            stmt = pg_insert(TrainCatalogue).values(train_batch)
            upsert_stmt = stmt.on_conflict_do_update(
                index_elements=["train_number"],
                set_={
                    "train_name": stmt.excluded.train_name,
                    "train_type": stmt.excluded.train_type,
                    "source_station_code": stmt.excluded.source_station_code,
                    "source_station_name": stmt.excluded.source_station_name,
                    "destination_station_code": stmt.excluded.destination_station_code,
                    "destination_station_name": stmt.excluded.destination_station_name,
                    "total_distance_km": stmt.excluded.total_distance_km,
                    "running_days": stmt.excluded.running_days,
                    "source_name": stmt.excluded.source_name,
                    "source_updated_at": stmt.excluded.source_updated_at,
                    "last_verified_at": func.now(),
                    "is_active": True,
                },
            ).returning(TrainCatalogue.id, TrainCatalogue.train_number)

            id_rows = db.execute(upsert_stmt).all()
            id_map = {tn: cid for cid, tn in id_rows}

            stop_rows: list[dict[str, Any]] = []
            for tn, s_list in stops_by_train.items():
                cid = id_map.get(tn)
                if cid is None:
                    continue
                for s in s_list:
                    s["catalogue_id"] = cid
                    stop_rows.append(s)

            if stop_rows:
                # Chunk stop upserts to stay well within PostgreSQL bind parameter limits
                for i in range(0, len(stop_rows), 2500):
                    chunk = stop_rows[i : i + 2500]
                    s_stmt = pg_insert(TrainCatalogueStop).values(chunk)
                    s_upsert = s_stmt.on_conflict_do_update(
                        constraint="uq_train_catalogue_stops_num_seq",
                        set_={
                            "catalogue_id": s_stmt.excluded.catalogue_id,
                            "station_code": s_stmt.excluded.station_code,
                            "station_name": s_stmt.excluded.station_name,
                            "scheduled_arrival": s_stmt.excluded.scheduled_arrival,
                            "scheduled_departure": s_stmt.excluded.scheduled_departure,
                            "journey_day": s_stmt.excluded.journey_day,
                            "distance_km": s_stmt.excluded.distance_km,
                            "halt_information": s_stmt.excluded.halt_information,
                        },
                    )
                    db.execute(s_upsert)

            db.commit()
            train_batch.clear()
            stops_by_train.clear()

        for idx, item in enumerate(raw_records):
            if limit is not None and idx >= limit:
                break
            if not isinstance(item, dict):
                summary["invalid_trains_skipped"] += 1
                continue

            tn = normalize_catalogue_train_number(item.get("trainNumber"))
            tname = normalize_whitespace(item.get("trainName"))
            if not tn or not tname:
                summary["invalid_trains_skipped"] += 1
                continue

            if tn in seen_trains:
                summary["duplicate_trains_skipped"] += 1
                continue
            seen_trains.add(tn)

            src_obj = item.get("source") or {}
            dst_obj = item.get("destination") or {}
            src_code = normalize_station_code(src_obj.get("code"))
            src_name = normalize_station_name(src_obj.get("name"))
            dst_code = normalize_station_code(dst_obj.get("code"))
            dst_name = normalize_station_name(dst_obj.get("name"))

            if src_code:
                unique_stations.add(src_code)
            if dst_code:
                unique_stations.add(dst_code)

            train_batch.append(
                {
                    "train_number": tn,
                    "train_name": tname[:200],
                    "train_type": (
                        normalize_whitespace(item.get("type"))[:60]
                        if item.get("type")
                        else None
                    ),
                    "source_station_code": src_code[:15] if src_code else None,
                    "source_station_name": src_name[:150] if src_name else None,
                    "destination_station_code": dst_code[:15] if dst_code else None,
                    "destination_station_name": dst_name[:150] if dst_name else None,
                    "total_distance_km": _safe_float(item.get("overallDistanceKm")),
                    "running_days": format_running_days(item.get("runningDays")),
                    "source_name": source_name,
                    "source_updated_at": source_updated_at,
                    "last_verified_at": datetime.now(timezone.utc),
                    "is_active": True,
                }
            )

            seen_seqs: set[int] = set()
            parsed_stops: list[dict[str, Any]] = []
            for s_idx, stop in enumerate(item.get("completeOrderedRoute") or [], start=1):
                if not isinstance(stop, dict):
                    summary["invalid_stops_skipped"] += 1
                    continue
                seq = _safe_int(stop.get("sequence")) or s_idx
                if seq in seen_seqs or seq <= 0:
                    summary["invalid_stops_skipped"] += 1
                    continue
                st_name = normalize_station_name(stop.get("stationName"))
                if not st_name:
                    summary["invalid_stops_skipped"] += 1
                    continue
                st_code = normalize_station_code(stop.get("stationCode"))
                if st_code:
                    unique_stations.add(st_code)
                seen_seqs.add(seq)

                arr = stop.get("arrivalTime")
                dep = stop.get("departureTime")
                parsed_stops.append(
                    {
                        "train_number": tn,
                        "sequence": seq,
                        "station_code": st_code[:15] if st_code else None,
                        "station_name": st_name[:150],
                        "scheduled_arrival": str(arr)[:20] if arr else None,
                        "scheduled_departure": str(dep)[:20] if dep else None,
                        "journey_day": _safe_int(stop.get("journeyDay")),
                        "distance_km": _safe_float(stop.get("distance")),
                        "halt_information": None,
                    }
                )
                summary["total_stops"] += 1

            stops_by_train[tn] = parsed_stops
            summary["valid_trains"] += 1

            if len(train_batch) >= batch_size:
                flush_batch()

        flush_batch()
        summary["unique_station_codes"] = len(unique_stations)
        return summary
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Download and import Indian Railways train catalogue into PostgreSQL."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=BACKEND_DIR / "data" / "indian_railway_trains.json",
        help="Path to trains.json (downloaded automatically if missing).",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    try:
        res = run_catalogue_import(
            args.input,
            dry_run=args.dry_run,
            batch_size=args.batch_size,
            limit=args.limit,
        )
        print(json.dumps(res, indent=2))
        return 0
    finally:
        dispose_engine()


if __name__ == "__main__":
    raise SystemExit(main())
