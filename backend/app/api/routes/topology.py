from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.http_cache import json_response_with_cache
from app.core.security import require_admin_key
from app.services.fleet_scheduler_service import (
    get_fleet_scheduler_summary,
    run_fleet_dry_run_simulation,
)
from app.services.live_map_service import get_live_map_summary, get_live_map_trains
from app.services.network_coverage_service import get_network_coverage_summary
from app.services.vande_bharat_service import (
    inspect_ntes_readiness,
    run_vande_bharat_dry_run_queue,
)
from app.services.topology_service import (
    get_station_topology,
    get_topology_quality,
    get_topology_summary,
    query_topology_components,
    query_topology_edges,
    query_topology_nodes,
)


router = APIRouter(prefix="/network/topology", tags=["Railway Network Topology"])
coverage_router = APIRouter(prefix="/network/coverage", tags=["Network Coverage Intelligence"])
live_map_router = APIRouter(prefix="/network", tags=["Live Map"])


@live_map_router.get("/live-trains")
def read_live_map_trains(
    min_lon: float | None = Query(None, ge=-180.0, le=180.0),
    min_lat: float | None = Query(None, ge=-90.0, le=90.0),
    max_lon: float | None = Query(None, ge=-180.0, le=180.0),
    max_lat: float | None = Query(None, ge=-90.0, le=90.0),
    freshness: str | None = Query(None),
    category: str | None = Query(None),
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    try:
        data = get_live_map_trains(
            db,
            min_lon=min_lon,
            min_lat=min_lat,
            max_lon=max_lon,
            max_lat=max_lat,
            freshness=freshness,
            category=category,
            limit=limit,
            offset=offset,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))

    return {"success": True, "data": data}


@live_map_router.get("/live-trains/summary")
def read_live_map_summary(db: Session = Depends(get_db)):
    return {"success": True, "data": get_live_map_summary(db)}


@live_map_router.get("/fleet/summary", dependencies=[Depends(require_admin_key)])
def read_fleet_scheduler_summary(db: Session = Depends(get_db)):
    return {"success": True, "data": get_fleet_scheduler_summary(db)}


@live_map_router.post("/fleet/dry-run", dependencies=[Depends(require_admin_key)])
def execute_fleet_dry_run_simulation(db: Session = Depends(get_db)):
    return {"success": True, "data": run_fleet_dry_run_simulation(db)}


@live_map_router.get("/fleet/vande-bharat/readiness", dependencies=[Depends(require_admin_key)])
def read_vande_bharat_ntes_readiness(db: Session = Depends(get_db)):
    return {"success": True, "data": inspect_ntes_readiness(db)}


@live_map_router.post("/fleet/vande-bharat/dry-run-queue", dependencies=[Depends(require_admin_key)])
def execute_vande_bharat_dry_run_queue(
    limit: int = Query(20, ge=1, le=200),
    pause: bool = Query(False),
    interval_seconds: float = Query(5.0, ge=1.0, le=60.0),
    db: Session = Depends(get_db),
):
    return {
        "success": True,
        "data": run_vande_bharat_dry_run_queue(
            db,
            limit=limit,
            pause=pause,
            interval_seconds=interval_seconds,
        ),
    }


@coverage_router.get("/summary")
def network_coverage_summary(request: Request, db: Session = Depends(get_db)):
    return json_response_with_cache(
        {"success": True, "data": get_network_coverage_summary(db)},
        request=request,
        max_age=300,
        s_maxage=3600,
        stale_while_revalidate=3600,
    )


@router.get("/summary")
def topology_summary(request: Request, db: Session = Depends(get_db)):
    return json_response_with_cache(
        {"success": True, "data": get_topology_summary(db)},
        request=request,
        max_age=300,
        s_maxage=3600,
        stale_while_revalidate=3600,
    )


@router.get("/nodes")
def topology_nodes(
    min_lon: float | None = Query(None, ge=-180, le=180),
    min_lat: float | None = Query(None, ge=-90, le=90),
    max_lon: float | None = Query(None, ge=-180, le=180),
    max_lat: float | None = Query(None, ge=-90, le=90),
    node_type: str | None = Query(None),
    connection_status: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    return {
        "success": True,
        "data": query_topology_nodes(
            db,
            min_lon=min_lon,
            min_lat=min_lat,
            max_lon=max_lon,
            max_lat=max_lat,
            node_type=node_type,
            connection_status=connection_status,
            page=page,
            page_size=page_size,
        ),
    }


@router.get("/edges")
def topology_edges(
    min_lon: float | None = Query(None, ge=-180, le=180),
    min_lat: float | None = Query(None, ge=-90, le=90),
    max_lon: float | None = Query(None, ge=-180, le=180),
    max_lat: float | None = Query(None, ge=-90, le=90),
    connection_status: str | None = Query(None),
    component_id: int | None = Query(None, ge=1),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    return {
        "success": True,
        "data": query_topology_edges(
            db,
            min_lon=min_lon,
            min_lat=min_lat,
            max_lon=max_lon,
            max_lat=max_lat,
            connection_status=connection_status,
            component_id=component_id,
            page=page,
            page_size=page_size,
        ),
    }


@router.get("/stations/{station_code}")
def topology_station(station_code: str, db: Session = Depends(get_db)):
    data = get_station_topology(db, station_code)
    if data is None:
        raise HTTPException(status_code=404, detail="Station not found.")
    return {"success": True, "data": data}


@router.get("/components")
def topology_components(
    classification: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return {
        "success": True,
        "data": query_topology_components(
            db,
            classification=classification,
            page=page,
            page_size=page_size,
        ),
    }


@router.get("/quality")
def topology_quality(db: Session = Depends(get_db)):
    return {"success": True, "data": get_topology_quality(db)}
