"""
Centralized Punctuality & Network Coverage Collector (TrainTrack).

Uses ONLY authorized, documented data sources:
1. Transit Radar daily historical Parquet files
   (https://gtfs-ir.transit.bengawalk.com/rt/feed/YYYY-MM-DD.parquet)
   for verified nationwide active-train position coverage (~7,600+ trains/day).
2. Transit Radar live GTFS-RT feed (rt.pb, >= 60s central poll) for real
   running/arrival/departure delay observations (trip_updates).
3. Existing TrainTrack PostgreSQL `journeys` table for completed journey
   arrival delays and on-time percentage (<= 15 min).

STRICT INTEGRITY RULES:
- Never fabricates zero-minute delay from missing observations or GPS points.
- Cleanly separates `network_coverage` (GPS position observations) from
  `delay_statistics` (actual observed delays).
- Persists compact rolling summary in backend/data/punctuality_store.json
  (no database migration required).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import io
import json
import logging
from pathlib import Path
import threading
from typing import Any
import urllib.request

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.gtfs_rt_service import TRANSIT_RADAR_ATTRIBUTION, gtfs_rt_consumer

logger = logging.getLogger("traintrack.services.punctuality_collector")

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
STORE_PATH = DATA_DIR / "punctuality_store.json"
PARQUET_URL_TEMPLATE = "https://gtfs-ir.transit.bengawalk.com/rt/feed/{day}.parquet"

_STORE_LOCK = threading.Lock()


def _load_store() -> dict[str, Any]:
    if not STORE_PATH.exists():
        return {}
    try:
        return json.loads(STORE_PATH.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def _save_store(data: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STORE_PATH.write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def collect_transit_radar_parquet_coverage(
    db: Session,
    *,
    days_back: int = 8,
    end_date: date | None = None,
) -> dict[str, Any]:
    """
    Download and aggregate authorized Transit Radar daily Parquet files
    to measure genuine active-train coverage against TrainTrack's catalogue.
    """
    import pyarrow.parquet as pq

    target_end = end_date or (date.today() - timedelta(days=1))
    cat_trains = {
        str(r[0]).strip()
        for r in db.execute(
            text("SELECT train_number FROM train_catalogue WHERE is_active IS TRUE")
        ).all()
    }
    total_cat = len(cat_trains)

    observed_days: dict[str, int] = {}
    unique_provider_trains: set[str] = set()
    matched_catalogue_trains: set[str] = set()
    total_observations = 0
    failed_days: list[str] = []

    for offset in range(days_back):
        d_str = (target_end - timedelta(days=offset)).isoformat()
        url = PARQUET_URL_TEMPLATE.format(day=d_str)
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "TrainTrack-FalkenbeastLabs/1.0 (+transit-analytics)"},
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                if resp.status != 200:
                    failed_days.append(d_str)
                    continue
                raw = resp.read()
            tbl = pq.read_table(io.BytesIO(raw), columns=["routeid", "timestamp"])
            route_ids = tbl["routeid"].to_pylist()
            day_trains = {
                str(r).strip() for r in route_ids if r is not None and str(r).strip()
            }
            observed_days[d_str] = len(day_trains)
            total_observations += tbl.num_rows
            unique_provider_trains.update(day_trains)
            matched_catalogue_trains.update(day_trains & cat_trains)
        except Exception as err:
            logger.warning("Transit Radar Parquet %s skipped: %s", d_str, type(err).__name__)
            failed_days.append(d_str)

    # Also inspect latest cached GTFS-RT live snapshot for real delay observations
    env = gtfs_rt_consumer.get_snapshot(allow_fetch=True)
    snap = env.get("snapshot")
    rt_delay_samples: list[int] = []
    rt_delay_trains: set[str] = set()
    if snap:
        for tn, ulist in snap.get("updates_by_train", {}).items():
            for u in ulist:
                ds = u.get("delay_seconds")
                if ds is None:
                    for stu in u.get("stop_time_updates") or []:
                        ds = (stu.get("departure") or {}).get("delay_seconds")
                        if ds is None:
                            ds = (stu.get("arrival") or {}).get("delay_seconds")
                        if ds is not None:
                            break
                if ds is not None:
                    rt_delay_samples.append(round(ds / 60))
                    rt_delay_trains.add(tn)

    sorted_days = sorted(observed_days.keys())
    coverage_pct = (
        round((len(matched_catalogue_trains) / total_cat) * 100.0, 1)
        if total_cat > 0
        else 0.0
    )

    store = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "source": TRANSIT_RADAR_ATTRIBUTION,
        "parquet_days_processed": len(sorted_days),
        "parquet_failed_days": failed_days,
        "observation_period_start": sorted_days[0] if sorted_days else None,
        "observation_period_end": sorted_days[-1] if sorted_days else None,
        "catalogue_active_trains": total_cat,
        "matched_catalogue_trains": len(matched_catalogue_trains),
        "catalogue_coverage_percentage": coverage_pct,
        "unique_provider_trains_observed": len(unique_provider_trains),
        "total_position_observations": total_observations,
        "daily_unique_train_counts": observed_days,
        "rt_delay_snapshot_trains": len(rt_delay_trains),
        "rt_delay_snapshot_samples": len(rt_delay_samples),
        "rt_delay_snapshot_avg_minutes": (
            round(sum(rt_delay_samples) / len(rt_delay_samples), 1)
            if rt_delay_samples
            else None
        ),
        "note": (
            "Position observations measure active-train network coverage ONLY — "
            "GPS positions are never treated as zero-minute delay observations."
        ),
    }
    with _STORE_LOCK:
        _save_store(store)
    return store


def get_punctuality_overview(db: Session) -> dict[str, Any]:
    """Combine verified PostgreSQL journey delays with stored Transit Radar coverage."""
    from app.services.analytics_service import get_delay_analytics, get_overview_stats

    overview = get_overview_stats(db)
    delays = get_delay_analytics(db, min_samples=1, limit=10)
    with _STORE_LOCK:
        coverage = _load_store()

    total_cat = int(
        db.execute(
            text("SELECT COUNT(*) FROM train_catalogue WHERE is_active IS TRUE")
        ).scalar()
        or 0
    )
    median_delay = db.execute(
        text(
            "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY overall_delay_minutes) "
            "FROM journeys WHERE overall_delay_minutes IS NOT NULL"
        )
    ).scalar()

    return {
        "delay_statistics": {
            "recorded_trips": overview.get("total_journeys", 0),
            "delay_sample_count": overview.get("delay_sample_count", 0),
            "distinct_trains": overview.get("distinct_trains", 0),
            "average_delay_minutes": overview.get("average_delay_minutes"),
            "median_delay_minutes": round(float(median_delay), 1) if median_delay is not None else None,
            "on_time_percentage": overview.get("on_time_percentage"),
            "on_time_threshold_minutes": overview.get("on_time_threshold_minutes", 15),
            "earliest_date": overview.get("earliest_date"),
            "latest_date": overview.get("latest_date"),
            "distribution": delays.get("distribution", []),
        },
        "network_coverage": {
            "catalogue_active_trains": coverage.get("catalogue_active_trains", total_cat),
            "matched_catalogue_trains": coverage.get("matched_catalogue_trains", 0),
            "catalogue_coverage_percentage": coverage.get("catalogue_coverage_percentage", 0.0),
            "unique_provider_trains_observed": coverage.get("unique_provider_trains_observed", 0),
            "total_position_observations": coverage.get("total_position_observations", 0),
            "parquet_days_processed": coverage.get("parquet_days_processed", 0),
            "observation_period_start": coverage.get("observation_period_start"),
            "observation_period_end": coverage.get("observation_period_end"),
            "rt_delay_snapshot_trains": coverage.get("rt_delay_snapshot_trains", 0),
            "updated_at": coverage.get("updated_at"),
            "source": TRANSIT_RADAR_ATTRIBUTION,
        },
        "methodology": (
            "On time means arrival within 15 minutes of schedule. "
            "On-time rates and average delays use only completed trips with recorded delays; "
            "missing delay observations are never counted as zero delay."
        ),
    }
