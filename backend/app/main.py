from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import analytics, infrastructure, monitoring, routes, stations, system, topology, trains, travel_tools
from app.config import settings
from app.core.database import check_database_connection, dispose_engine
from app.core.logging_config import configure_logging
from app.core.security import get_client_ip, rate_limiter
from app.services.catalogue_verification_scheduler import catalogue_verification_scheduler
from app.workers.classification_verifier import classification_verifier
from app.workers.scheduler import ntes_scheduler


configure_logging(level=settings.LOG_LEVEL, log_format=settings.LOG_FORMAT)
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
    if settings.CATALOGUE_VERIFY_SCHEDULER_ENABLED:
        await catalogue_verification_scheduler.start()
    else:
        logger.info("Catalogue verification scheduler disabled by configuration.")
    if settings.CLASSIFICATION_VERIFY_SCHEDULER_ENABLED:
        await classification_verifier.start()

    try:
        yield
    finally:
        await classification_verifier.stop()
        await catalogue_verification_scheduler.stop()
        await ntes_scheduler.stop()
        await run_in_threadpool(dispose_engine)
        logger.info("SQLAlchemy engine disposed.")


_is_prod = settings.is_production

app = FastAPI(
    title=settings.APP_NAME,
    description="Indian Railway Tracking Platform",
    version=settings.APP_VERSION,
    debug=bool(settings.DEBUG and not _is_prod),
    docs_url=None if _is_prod else "/docs",
    redoc_url=None if _is_prod else "/redoc",
    openapi_url=None if _is_prod else "/openapi.json",
    lifespan=lifespan,
)


@app.middleware("http")
async def security_and_rate_limit_middleware(request: Request, call_next):
    path = request.url.path
    if (
        settings.RATE_LIMIT_ENABLED
        and request.method != "OPTIONS"
        and path.startswith("/api/v1/")
        and not path.startswith("/api/v1/system/health")
    ):
        allowed, retry_after = rate_limiter.check(
            scope="api_global",
            client_ip=get_client_ip(request),
            limit=settings.RATE_LIMIT_API_PER_MINUTE,
            window_seconds=60,
        )
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "success": False,
                    "detail": "Rate limit exceeded. Please try again shortly.",
                },
                headers={"Retry-After": str(retry_after)},
            )

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Frame-Options", "DENY")
    return response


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


# Compress responses >= 1 KiB (drastically reduces Cloud Run -> Cloudflare origin egress).
# Registered before CORSMiddleware so CORS runs outermost on both preflight and compressed responses.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)

# Frontend connection (explicit origins only, credentials disabled)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.get_cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Admin-Key"],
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
    payload = {
        "application": "TrainTrack",
        "message": "TrainTrack Backend is running",
        "version": settings.APP_VERSION,
    }
    if not _is_prod:
        payload["documentation"] = "/docs"
    return payload
