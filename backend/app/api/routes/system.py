from datetime import datetime, timezone

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from app.core.database import check_database_connection
from app.workers.scheduler import ntes_scheduler

router = APIRouter(
    prefix="/system",
    tags=["System"]
)


@router.get("/health")
async def health_check():
    return {
        "success": True,
        "application": "TrainTrack",
        "version": "0.1.0",
        "status": "operational",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


@router.get("/health/ready")
async def readiness_check():
    """Verify live database connectivity without exposing credentials or host details."""
    db_status = await run_in_threadpool(check_database_connection)
    is_ready = bool(db_status.get("connected"))
    payload = {
        "success": is_ready,
        "application": "TrainTrack",
        "status": "ready" if is_ready else "unavailable",
        "database": {
            "connected": is_ready,
            "postgis_available": bool(db_status.get("postgis_available")),
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if not is_ready:
        payload["database"]["error"] = "Database connection unavailable."
        return JSONResponse(status_code=503, content=payload)
    return payload


@router.get("/info")
async def system_info():
    return {
        "name": "TrainTrack",
        "organization": "Falkenbeast Labs",
        "description": "Indian Railway Tracking Platform",
        "version": "0.1.0",
        "modules": {
            "train_tracking": "Under Development",
            "historical_tracking": "Under Development",
            "station_database": "Under Development",
            "railway_network": "Under Development",
            "live_map": "Planned"
        }
    }


@router.get("/scheduler")
async def scheduler_status():
    return {
        "success": True,
        "scheduler": ntes_scheduler.get_status(),
    }