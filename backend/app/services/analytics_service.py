import csv
from datetime import date
import io
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.models.journey import Journey, JourneyStop
from app.models.route import Route
from app.models.station import Station
from app.models.train import Train


ON_TIME_THRESHOLD_MINUTES = 15


def _validate_date_range(start_date: date | None, end_date: date | None) -> None:
    if start_date is not None and end_date is not None and start_date > end_date:
        raise ValueError("start_date must be on or before end_date.")


def _apply_journey_date_filters(
    stmt,
    start_date: date | None,
    end_date: date | None,
):
    if start_date is not None:
        stmt = stmt.where(Journey.journey_date >= start_date)
    if end_date is not None:
        stmt = stmt.where(Journey.journey_date <= end_date)
    return stmt


def get_overview_stats(
    db: Session,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, Any]:
    """Compute SQL-aggregated overview metrics without fabricating missing delays."""
    _validate_date_range(start_date, end_date)

    stmt = select(
        func.count(Journey.id).label("total_journeys"),
        func.count(Journey.id)
        .filter(Journey.journey_status == "COMPLETED")
        .label("completed_journeys"),
        func.count(Journey.id)
        .filter(Journey.journey_status == "CANCELLED")
        .label("cancelled_journeys"),
        func.count(Journey.id)
        .filter(Journey.journey_status == "RUNNING")
        .label("running_journeys"),
        func.count(func.distinct(Journey.train_id)).label("distinct_trains"),
        func.sum(Journey.total_distance_km).label("total_recorded_distance_km"),
        func.count(Journey.overall_delay_minutes).label("delay_sample_count"),
        func.avg(Journey.overall_delay_minutes).label("avg_delay_minutes"),
        func.count(Journey.id)
        .filter(
            Journey.overall_delay_minutes.is_not(None),
            Journey.overall_delay_minutes <= ON_TIME_THRESHOLD_MINUTES,
        )
        .label("on_time_count"),
        func.min(Journey.journey_date).label("earliest_date"),
        func.max(Journey.journey_date).label("latest_date"),
    )
    stmt = _apply_journey_date_filters(stmt, start_date, end_date)
    row = db.execute(stmt).one()

    delay_samples = int(row.delay_sample_count or 0)
    on_time_pct = (
        round((int(row.on_time_count or 0) / delay_samples) * 100.0, 1)
        if delay_samples > 0
        else None
    )
    avg_delay = (
        round(float(row.avg_delay_minutes), 1)
        if row.avg_delay_minutes is not None
        else None
    )

    return {
        "total_journeys": int(row.total_journeys or 0),
        "completed_journeys": int(row.completed_journeys or 0),
        "cancelled_journeys": int(row.cancelled_journeys or 0),
        "running_journeys": int(row.running_journeys or 0),
        "distinct_trains": int(row.distinct_trains or 0),
        "total_recorded_distance_km": (
            int(row.total_recorded_distance_km)
            if row.total_recorded_distance_km is not None
            else None
        ),
        "delay_sample_count": delay_samples,
        "average_delay_minutes": avg_delay,
        "on_time_threshold_minutes": ON_TIME_THRESHOLD_MINUTES,
        "on_time_percentage": on_time_pct,
        "earliest_date": row.earliest_date.isoformat() if row.earliest_date else None,
        "latest_date": row.latest_date.isoformat() if row.latest_date else None,
    }


def get_journey_trends(
    db: Session,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> list[dict[str, Any]]:
    """Aggregate daily journey counts by status."""
    _validate_date_range(start_date, end_date)

    stmt = (
        select(
            Journey.journey_date,
            func.count(Journey.id).label("total"),
            func.count(Journey.id)
            .filter(Journey.journey_status == "COMPLETED")
            .label("completed"),
            func.count(Journey.id)
            .filter(Journey.journey_status == "CANCELLED")
            .label("cancelled"),
            func.count(Journey.id)
            .filter(Journey.journey_status == "RUNNING")
            .label("running"),
        )
        .group_by(Journey.journey_date)
        .order_by(Journey.journey_date.asc())
    )
    stmt = _apply_journey_date_filters(stmt, start_date, end_date)
    rows = db.execute(stmt).all()

    return [
        {
            "date": r.journey_date.isoformat(),
            "total": int(r.total),
            "completed": int(r.completed),
            "cancelled": int(r.cancelled),
            "running": int(r.running),
        }
        for r in rows
    ]


def get_delay_analytics(
    db: Session,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    min_samples: int = 1,
    limit: int = 10,
) -> dict[str, Any]:
    """Compute delay summary, distribution buckets, daily trends, and top delayed trains."""
    _validate_date_range(start_date, end_date)

    summary_stmt = select(
        func.count(Journey.overall_delay_minutes).label("sample_count"),
        func.avg(Journey.overall_delay_minutes).label("avg_delay"),
        func.max(Journey.overall_delay_minutes).label("max_delay"),
        func.min(Journey.overall_delay_minutes).label("min_delay"),
    ).where(Journey.overall_delay_minutes.is_not(None))
    summary_stmt = _apply_journey_date_filters(summary_stmt, start_date, end_date)
    s_row = db.execute(summary_stmt).one()

    bucket_expr = case(
        (Journey.overall_delay_minutes <= 0, "On Time (0m)"),
        (Journey.overall_delay_minutes <= 15, "1-15m"),
        (Journey.overall_delay_minutes <= 30, "16-30m"),
        (Journey.overall_delay_minutes <= 60, "31-60m"),
        (Journey.overall_delay_minutes <= 120, "61-120m"),
        else_=">120m",
    ).label("bucket")

    dist_stmt = (
        select(bucket_expr, func.count(Journey.id).label("count"))
        .where(Journey.overall_delay_minutes.is_not(None))
        .group_by(bucket_expr)
    )
    dist_stmt = _apply_journey_date_filters(dist_stmt, start_date, end_date)
    dist_rows = {r.bucket: int(r.count) for r in db.execute(dist_stmt).all()}

    ordered_buckets = [
        "On Time (0m)",
        "1-15m",
        "16-30m",
        "31-60m",
        "61-120m",
        ">120m",
    ]
    distribution = [
        {"range": label, "count": dist_rows.get(label, 0)}
        for label in ordered_buckets
    ]

    trend_stmt = (
        select(
            Journey.journey_date,
            func.avg(Journey.overall_delay_minutes).label("avg_delay"),
            func.count(Journey.overall_delay_minutes).label("sample_count"),
        )
        .where(Journey.overall_delay_minutes.is_not(None))
        .group_by(Journey.journey_date)
        .order_by(Journey.journey_date.asc())
    )
    trend_stmt = _apply_journey_date_filters(trend_stmt, start_date, end_date)
    trends = [
        {
            "date": r.journey_date.isoformat(),
            "average_delay_minutes": round(float(r.avg_delay), 1),
            "sample_count": int(r.sample_count),
        }
        for r in db.execute(trend_stmt).all()
    ]

    top_stmt = (
        select(
            Train.train_number,
            Train.train_name,
            func.count(Journey.overall_delay_minutes).label("sample_count"),
            func.avg(Journey.overall_delay_minutes).label("avg_delay"),
            func.max(Journey.overall_delay_minutes).label("max_delay"),
        )
        .join(Train, Journey.train_id == Train.id)
        .where(Journey.overall_delay_minutes.is_not(None))
        .group_by(Train.id, Train.train_number, Train.train_name)
        .having(func.count(Journey.overall_delay_minutes) >= min_samples)
        .order_by(func.avg(Journey.overall_delay_minutes).desc())
        .limit(limit)
    )
    top_stmt = _apply_journey_date_filters(top_stmt, start_date, end_date)
    top_delayed_trains = [
        {
            "train_number": r.train_number,
            "train_name": r.train_name,
            "sample_count": int(r.sample_count),
            "average_delay_minutes": round(float(r.avg_delay), 1),
            "max_delay_minutes": int(r.max_delay),
        }
        for r in db.execute(top_stmt).all()
    ]

    return {
        "sample_count": int(s_row.sample_count or 0),
        "average_delay_minutes": (
            round(float(s_row.avg_delay), 1)
            if s_row.avg_delay is not None
            else None
        ),
        "max_delay_minutes": (
            int(s_row.max_delay) if s_row.max_delay is not None else None
        ),
        "min_delay_minutes": (
            int(s_row.min_delay) if s_row.min_delay is not None else None
        ),
        "min_samples_applied": min_samples,
        "distribution": distribution,
        "trends": trends,
        "top_delayed_trains": top_delayed_trains,
    }


def get_train_performance_list(
    db: Session,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    min_samples: int = 1,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """Paginated per-train performance summary."""
    _validate_date_range(start_date, end_date)

    base_stmt = (
        select(
            Train.train_number,
            Train.train_name,
            func.count(Journey.id).label("total_journeys"),
            func.count(Journey.id)
            .filter(Journey.journey_status == "COMPLETED")
            .label("completed_journeys"),
            func.count(Journey.overall_delay_minutes).label("delay_samples"),
            func.avg(Journey.overall_delay_minutes).label("avg_delay"),
            func.max(Journey.overall_delay_minutes).label("max_delay"),
            func.count(Journey.id)
            .filter(
                Journey.overall_delay_minutes.is_not(None),
                Journey.overall_delay_minutes <= ON_TIME_THRESHOLD_MINUTES,
            )
            .label("on_time_count"),
            func.avg(Journey.progress_percentage).label("avg_progress"),
        )
        .join(Train, Journey.train_id == Train.id)
        .group_by(Train.id, Train.train_number, Train.train_name)
        .having(func.count(Journey.id) >= min_samples)
        .order_by(func.count(Journey.id).desc(), Train.train_number.asc())
    )
    base_stmt = _apply_journey_date_filters(base_stmt, start_date, end_date)

    total = db.execute(
        select(func.count()).select_from(base_stmt.subquery())
    ).scalar_one()
    rows = db.execute(
        base_stmt.offset((page - 1) * page_size).limit(page_size)
    ).all()

    items = []
    for r in rows:
        samples = int(r.delay_samples or 0)
        items.append(
            {
                "train_number": r.train_number,
                "train_name": r.train_name,
                "total_journeys": int(r.total_journeys),
                "completed_journeys": int(r.completed_journeys),
                "delay_sample_count": samples,
                "average_delay_minutes": (
                    round(float(r.avg_delay), 1)
                    if r.avg_delay is not None
                    else None
                ),
                "max_delay_minutes": (
                    int(r.max_delay) if r.max_delay is not None else None
                ),
                "on_time_percentage": (
                    round((int(r.on_time_count or 0) / samples) * 100.0, 1)
                    if samples > 0
                    else None
                ),
                "average_progress_percentage": (
                    round(float(r.avg_progress), 1)
                    if r.avg_progress is not None
                    else None
                ),
            }
        )

    return {
        "total": int(total),
        "page": page,
        "page_size": page_size,
        "items": items,
    }


def get_single_train_performance(
    db: Session,
    train_number: str,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, Any] | None:
    """Detailed performance and historical journeys for a single train."""
    _validate_date_range(start_date, end_date)
    train = db.execute(
        select(Train).where(Train.train_number == train_number)
    ).scalar_one_or_none()
    if train is None:
        return None

    agg_stmt = (
        select(
            func.count(Journey.id).label("total_journeys"),
            func.count(Journey.id)
            .filter(Journey.journey_status == "COMPLETED")
            .label("completed_journeys"),
            func.count(Journey.overall_delay_minutes).label("delay_samples"),
            func.avg(Journey.overall_delay_minutes).label("avg_delay"),
            func.max(Journey.overall_delay_minutes).label("max_delay"),
            func.count(Journey.id)
            .filter(
                Journey.overall_delay_minutes.is_not(None),
                Journey.overall_delay_minutes <= ON_TIME_THRESHOLD_MINUTES,
            )
            .label("on_time_count"),
        )
        .where(Journey.train_id == train.id)
    )
    agg_stmt = _apply_journey_date_filters(agg_stmt, start_date, end_date)
    agg = db.execute(agg_stmt).one()

    total_j = int(agg.total_journeys or 0)
    completed_j = int(agg.completed_journeys or 0)
    samples = int(agg.delay_samples or 0)

    hist_stmt = (
        select(Journey)
        .where(Journey.train_id == train.id)
        .order_by(Journey.journey_date.desc())
        .limit(60)
    )
    hist_stmt = _apply_journey_date_filters(hist_stmt, start_date, end_date)
    journeys = db.execute(hist_stmt).scalars().all()

    return {
        "train_number": train.train_number,
        "train_name": train.train_name,
        "train_type": train.train_type,
        "total_journeys": total_j,
        "completed_journeys": completed_j,
        "completion_percentage": (
            round((completed_j / total_j) * 100.0, 1) if total_j > 0 else None
        ),
        "delay_sample_count": samples,
        "average_delay_minutes": (
            round(float(agg.avg_delay), 1) if agg.avg_delay is not None else None
        ),
        "max_delay_minutes": (
            int(agg.max_delay) if agg.max_delay is not None else None
        ),
        "on_time_percentage": (
            round((int(agg.on_time_count or 0) / samples) * 100.0, 1)
            if samples > 0
            else None
        ),
        "on_time_threshold_minutes": ON_TIME_THRESHOLD_MINUTES,
        "journeys": [
            {
                "journey_date": j.journey_date.isoformat(),
                "journey_status": j.journey_status,
                "total_distance_km": j.total_distance_km,
                "progress_percentage": j.progress_percentage,
                "overall_delay_minutes": j.overall_delay_minutes,
                "completed_at": j.completed_at.isoformat() if j.completed_at else None,
            }
            for j in journeys
        ],
    }


def get_route_analytics(
    db: Session,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Aggregate usage, completion rate, and delay statistics by Route."""
    _validate_date_range(start_date, end_date)

    stmt = (
        select(
            Route.id.label("route_id"),
            Route.route_name,
            Train.train_number,
            Route.total_distance_km,
            func.count(Journey.id).label("journey_count"),
            func.count(Journey.id)
            .filter(Journey.journey_status == "COMPLETED")
            .label("completed_count"),
            func.avg(Journey.overall_delay_minutes).label("avg_delay"),
            func.count(Journey.overall_delay_minutes).label("delay_samples"),
        )
        .join(Journey, Journey.route_id == Route.id)
        .join(Train, Route.train_id == Train.id)
        .group_by(Route.id, Route.route_name, Train.train_number, Route.total_distance_km)
        .order_by(func.count(Journey.id).desc())
        .limit(limit)
    )
    stmt = _apply_journey_date_filters(stmt, start_date, end_date)

    rows = db.execute(stmt).all()
    return [
        {
            "route_id": r.route_id,
            "route_name": r.route_name,
            "train_number": r.train_number,
            "total_distance_km": r.total_distance_km,
            "journey_count": int(r.journey_count),
            "completed_count": int(r.completed_count),
            "completion_rate": round(
                (int(r.completed_count) / int(r.journey_count)) * 100.0, 1
            ),
            "delay_sample_count": int(r.delay_samples or 0),
            "average_delay_minutes": (
                round(float(r.avg_delay), 1) if r.avg_delay is not None else None
            ),
        }
        for r in rows
    ]


def _build_historical_journeys_query(
    *,
    start_date: date | None,
    end_date: date | None,
    status: str | None,
    search: str | None,
    sort_dir: str,
):
    origin_station = aliased(Station)
    dest_station = aliased(Station)

    stmt = (
        select(
            Train.train_number,
            Train.train_name,
            Journey.journey_date,
            Journey.journey_status,
            Journey.total_distance_km,
            Journey.progress_percentage,
            Journey.overall_delay_minutes,
            Journey.completed_at,
            Route.route_name,
            origin_station.station_name.label("origin_name"),
            origin_station.station_code.label("origin_code"),
            dest_station.station_name.label("dest_name"),
            dest_station.station_code.label("dest_code"),
        )
        .join(Train, Journey.train_id == Train.id)
        .outerjoin(Route, Journey.route_id == Route.id)
        .outerjoin(origin_station, Route.origin_station_id == origin_station.id)
        .outerjoin(dest_station, Route.destination_station_id == dest_station.id)
    )
    stmt = _apply_journey_date_filters(stmt, start_date, end_date)

    if status and status.upper() != "ALL":
        stmt = stmt.where(Journey.journey_status == status.upper())

    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Train.train_number.ilike(term),
                Train.train_name.ilike(term),
            )
        )

    order_col = (
        Journey.journey_date.asc()
        if sort_dir.lower() == "asc"
        else Journey.journey_date.desc()
    )
    return stmt.order_by(order_col, Train.train_number.asc())


def get_historical_journeys(
    db: Session,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    status: str | None = None,
    search: str | None = None,
    sort_dir: str = "desc",
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """Paginated historical journey records."""
    _validate_date_range(start_date, end_date)
    stmt = _build_historical_journeys_query(
        start_date=start_date,
        end_date=end_date,
        status=status,
        search=search,
        sort_dir=sort_dir,
    )

    total = db.execute(
        select(func.count()).select_from(stmt.subquery())
    ).scalar_one()
    rows = db.execute(stmt.offset((page - 1) * page_size).limit(page_size)).all()

    items = [
        {
            "train_number": r.train_number,
            "train_name": r.train_name,
            "journey_date": r.journey_date.isoformat(),
            "origin": (
                f"{r.origin_name} ({r.origin_code})"
                if r.origin_name
                else None
            ),
            "destination": (
                f"{r.dest_name} ({r.dest_code})"
                if r.dest_name
                else None
            ),
            "route_name": r.route_name,
            "journey_status": r.journey_status,
            "total_distance_km": r.total_distance_km,
            "progress_percentage": r.progress_percentage,
            "overall_delay_minutes": r.overall_delay_minutes,
            "completed_at": r.completed_at.isoformat() if r.completed_at else None,
        }
        for r in rows
    ]

    return {
        "total": int(total),
        "page": page,
        "page_size": page_size,
        "items": items,
    }


def get_historical_journey_stops(
    db: Session,
    train_number: str,
    journey_date: date,
) -> dict[str, Any] | None:
    """Retrieve station-level arrival, departure, and delay records for a journey."""
    train = db.execute(
        select(Train).where(Train.train_number == train_number)
    ).scalar_one_or_none()
    if train is None:
        return None

    journey = db.execute(
        select(Journey).where(
            Journey.train_id == train.id,
            Journey.journey_date == journey_date,
        )
    ).scalar_one_or_none()
    if journey is None:
        return None

    stops = db.execute(
        select(JourneyStop)
        .where(JourneyStop.journey_id == journey.id)
        .order_by(JourneyStop.stop_sequence.asc())
    ).scalars().all()

    return {
        "train_number": train.train_number,
        "train_name": train.train_name,
        "journey_date": journey.journey_date.isoformat(),
        "journey_status": journey.journey_status,
        "overall_delay_minutes": journey.overall_delay_minutes,
        "total_distance_km": journey.total_distance_km,
        "stops": [
            {
                "stop_sequence": s.stop_sequence,
                "station_name": s.raw_station_name,
                "station_code": s.raw_station_code,
                "is_stopping": s.is_stopping,
                "platform": s.platform,
                "distance_km": s.distance_km,
                "scheduled_arrival_at": (
                    s.scheduled_arrival_at.isoformat()
                    if s.scheduled_arrival_at
                    else None
                ),
                "actual_arrival_at": (
                    s.actual_arrival_at.isoformat()
                    if s.actual_arrival_at
                    else None
                ),
                "arrival_delay_minutes": s.arrival_delay_minutes,
                "scheduled_departure_at": (
                    s.scheduled_departure_at.isoformat()
                    if s.scheduled_departure_at
                    else None
                ),
                "actual_departure_at": (
                    s.actual_departure_at.isoformat()
                    if s.actual_departure_at
                    else None
                ),
                "departure_delay_minutes": s.departure_delay_minutes,
            }
            for s in stops
        ],
    }


def export_historical_journeys_csv(
    db: Session,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    status: str | None = None,
    search: str | None = None,
    sort_dir: str = "desc",
    max_rows: int = 5000,
) -> str:
    """Export filtered historical journeys as CSV (excluding internal DB IDs)."""
    _validate_date_range(start_date, end_date)
    stmt = _build_historical_journeys_query(
        start_date=start_date,
        end_date=end_date,
        status=status,
        search=search,
        sort_dir=sort_dir,
    ).limit(max_rows)
    rows = db.execute(stmt).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Train Number",
        "Train Name",
        "Journey Date",
        "Origin",
        "Destination",
        "Status",
        "Total Distance (km)",
        "Progress (%)",
        "Overall Delay (min)",
        "Completed At (UTC)",
    ])
    for r in rows:
        origin = f"{r.origin_name} ({r.origin_code})" if r.origin_name else ""
        dest = f"{r.dest_name} ({r.dest_code})" if r.dest_name else ""
        writer.writerow([
            r.train_number,
            r.train_name or "",
            r.journey_date.isoformat(),
            origin,
            dest,
            r.journey_status,
            r.total_distance_km if r.total_distance_km is not None else "",
            r.progress_percentage if r.progress_percentage is not None else "",
            r.overall_delay_minutes if r.overall_delay_minutes is not None else "",
            r.completed_at.isoformat() if r.completed_at else "",
        ])
    return buf.getvalue()
