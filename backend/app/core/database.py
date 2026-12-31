from collections.abc import Generator
import logging
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


logger = logging.getLogger("traintrack.database")


class Base(DeclarativeBase):
    """Base declarative class for all TrainTrack SQLAlchemy ORM models."""


def normalize_database_url(database_url: str) -> str:
    """
    Normalize bare postgres:// and postgresql:// URLs to postgresql+psycopg://
    so SQLAlchemy 2.x always uses Psycopg 3 while preserving all TLS query params.
    """
    raw = (database_url or "").strip()
    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://"):]
    if raw.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw[len("postgresql://"):]
    return raw


def is_neon_pooler_url(database_url: str) -> bool:
    """Return True when DATABASE_URL points to a Neon transaction-pooler host."""
    try:
        hostname = (urlsplit(normalize_database_url(database_url)).hostname or "").lower()
    except ValueError:
        return False
    return "-pooler." in hostname and hostname.endswith(".neon.tech")


def build_connect_args(
    database_url: str,
    *,
    connect_timeout: int | None = None,
    prepare_threshold: int | None = None,
) -> dict[str, Any]:
    """
    Build Psycopg 3 connect_args without altering TLS query parameters in DATABASE_URL.

    - Uses configurable connect_timeout (default 10s for serverless cold starts).
    - Disables server-side prepared statements (prepare_threshold=0) automatically
      for Neon transaction-pooler hosts, or whenever explicitly configured via
      DB_PREPARE_THRESHOLD, while leaving direct/local connections at driver default.
    """
    normalized_url = normalize_database_url(database_url)
    timeout = (
        settings.DB_CONNECT_TIMEOUT if connect_timeout is None else connect_timeout
    )
    args: dict[str, Any] = {"connect_timeout": max(1, int(timeout))}

    # Only pass Psycopg-specific prepare_threshold for PostgreSQL URLs.
    if normalized_url.lower().startswith("postgresql"):
        resolved_threshold = (
            settings.DB_PREPARE_THRESHOLD
            if prepare_threshold is None
            else prepare_threshold
        )
        if resolved_threshold is not None:
            args["prepare_threshold"] = max(0, int(resolved_threshold))
        elif is_neon_pooler_url(normalized_url):
            args["prepare_threshold"] = 0

    return args


def create_database_engine(
    database_url: str | None = None,
    *,
    pool_size: int | None = None,
    max_overflow: int | None = None,
    pool_timeout: int | None = None,
    pool_recycle: int | None = None,
    pool_pre_ping: bool | None = None,
    connect_timeout: int | None = None,
    prepare_threshold: int | None = None,
) -> Engine:
    """Create a configured SQLAlchemy engine compatible with local, Neon direct, and Neon pooler."""
    url = normalize_database_url(database_url or settings.DATABASE_URL)
    return create_engine(
        url,
        pool_size=settings.DB_POOL_SIZE if pool_size is None else pool_size,
        max_overflow=settings.DB_MAX_OVERFLOW if max_overflow is None else max_overflow,
        pool_timeout=settings.DB_POOL_TIMEOUT if pool_timeout is None else pool_timeout,
        pool_recycle=settings.DB_POOL_RECYCLE if pool_recycle is None else pool_recycle,
        pool_pre_ping=settings.DB_POOL_PRE_PING if pool_pre_ping is None else pool_pre_ping,
        echo=False,
        connect_args=build_connect_args(
            url,
            connect_timeout=connect_timeout,
            prepare_threshold=prepare_threshold,
        ),
    )


engine: Engine = create_database_engine()

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    """Provide a transactional database session per FastAPI request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_database_connection(
    target_engine: Engine | None = None,
) -> dict[str, Any]:
    """
    Safely verify PostgreSQL connectivity, server version, database name,
    and PostGIS extension availability without exposing credentials.
    """
    active_engine = target_engine or engine
    status: dict[str, Any] = {
        "connected": False,
        "database": None,
        "postgres_version": None,
        "postgis_available": False,
        "postgis_version": None,
        "error": None,
    }

    try:
        with active_engine.connect() as connection:
            row = connection.execute(
                text("SELECT current_database(), version()")
            ).one()
            status["connected"] = True
            status["database"] = row[0]
            status["postgres_version"] = row[1]

            try:
                postgis_version = connection.execute(
                    text("SELECT PostGIS_Version()")
                ).scalar_one_or_none()
                if postgis_version:
                    status["postgis_available"] = True
                    status["postgis_version"] = postgis_version
            except SQLAlchemyError as postgis_error:
                logger.warning(
                    "PostGIS extension check failed: %s",
                    type(postgis_error).__name__,
                )

    except SQLAlchemyError as error:
        status["error"] = f"{type(error).__name__}: Database connection failed."
        logger.warning("Database connectivity check failed: %s", status["error"])
    except Exception as error:
        status["error"] = f"{type(error).__name__}: Unexpected database error."
        logger.warning("Database connectivity check failed: %s", status["error"])

    return status


def dispose_engine(target_engine: Engine | None = None) -> None:
    """Dispose the SQLAlchemy engine and release pooled connections."""
    active_engine = target_engine or engine
    active_engine.dispose()
