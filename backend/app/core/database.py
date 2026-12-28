from collections.abc import Generator
import logging
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


logger = logging.getLogger("traintrack.database")


class Base(DeclarativeBase):
    """Base declarative class for all TrainTrack SQLAlchemy ORM models."""


engine: Engine = create_engine(
    settings.DATABASE_URL,
    pool_size=5,
    max_overflow=10,
    pool_timeout=30,
    pool_recycle=1800,
    pool_pre_ping=True,
    echo=False,
    connect_args={"connect_timeout": 5},
)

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
