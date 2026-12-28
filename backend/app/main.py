from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import analytics, infrastructure, monitoring, routes, stations, system, topology, trains, travel_tools
from app.config import settings
from app.core.database import check_database_connection, dispose_engine
from app.services.catalogue_verification_scheduler import catalogue_verification_scheduler
from app.workers.scheduler import ntes_scheduler


logger = logging.getLogger("traintrack.app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db_status = await run_in_threadpool(check_database_connection)
    app.state.db_status = db_status

    if db_status["connected"]:
        logger.info(
            "Connected to PostgreSQL database '%s' (PostGIS available: %s)",
            db_status["database"],
            db_status["postgis_available"],
        )
    else:
        logger.warning(
            "Starting TrainTrack without an active database connection: %s",
            db_status["error"],
        )

    if settings.NTES_SCHEDULER_ENABLED:
        await ntes_scheduler.start()
    await catalogue_verification_scheduler.start()

    try:
        yield
    finally:
        await catalogue_verification_scheduler.stop()
        await ntes_scheduler.stop()
        await run_in_threadpool(dispose_engine)
        logger.info("SQLAlchemy engine disposed.")


app = FastAPI(
    title=settings.APP_NAME,
    description="Indian Railway Tracking Platform",
    version=settings.APP_VERSION,
    debug=bool(settings.DEBUG and settings.APP_ENV.lower() == "development"),
    lifespan=lifespan,
)


@app.exception_handler(Exception)
async def safe_unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "success": False,
            "detail": "An internal server error occurred. Please try again later.",
        },
    )


# Frontend connection
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.get_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Register API routes
app.include_router(system.router, prefix="/api/v1")
app.include_router(stations.router, prefix="/api/v1")
app.include_router(routes.router, prefix="/api/v1")
app.include_router(infrastructure.router, prefix="/api/v1")
app.include_router(analytics.router, prefix="/api/v1")
app.include_router(monitoring.router, prefix="/api/v1")
app.include_router(topology.router, prefix="/api/v1")
app.include_router(topology.coverage_router, prefix="/api/v1")
app.include_router(topology.live_map_router, prefix="/api/v1")
app.include_router(
    trains.router,
    prefix="/api/v1"
)
app.include_router(
    travel_tools.router,
    prefix="/api/v1"
)


@app.get("/")
async def root():

    return {
        "application": "TrainTrack",
        "message": "TrainTrack Backend is running",
        "version": settings.APP_VERSION,
        "documentation": "/docs"
    }
