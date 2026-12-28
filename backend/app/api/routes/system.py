from datetime import datetime, timezone

from fastapi import APIRouter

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