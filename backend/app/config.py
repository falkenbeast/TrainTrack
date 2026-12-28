from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


ENV_FILE_PATH = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):

    APP_NAME: str = "TrainTrack"
    APP_VERSION: str = "0.1.0"
    APP_ENV: str = "development"

    HOST: str = "127.0.0.1"
    PORT: int = 8000

    FRONTEND_URL: str = "http://localhost:5173"
    CORS_ORIGINS: str = ""

    DATABASE_URL: str = (
        "postgresql+psycopg://postgres:password@localhost:5432/traintrack"
    )

    DEBUG: bool = True

    NTES_SCHEDULER_ENABLED: bool = True
    NTES_REFRESH_INTERVAL_SECONDS: int = 480
    NTES_REQUEST_DELAY_SECONDS: float = 2.0
    NTES_MAX_JOURNEYS_PER_CYCLE: int = 50
    NTES_UPCOMING_DEPARTURE_WINDOW_HOURS: int = 2
    NTES_POSITION_STALE_MINUTES: int = 30
    LIVE_MAP_FRESH_MINUTES: int = 15
    LIVE_MAP_AGING_MINUTES: int = 30

    # Stage 22.2: Progressive Fleet Ingestion Scheduler (disabled & dry-run by default)
    FLEET_INGESTION_ENABLED: bool = False
    FLEET_DRY_RUN: bool = True
    FLEET_REFRESH_INTERVAL_MINUTES: int = 15
    FLEET_MAX_CONCURRENT_REQUESTS: int = 2
    FLEET_MAX_REQUESTS_PER_MINUTE: int = 20
    FLEET_MAX_REQUESTS_PER_HOUR: int = 200
    FLEET_RETRY_LIMIT: int = 3
    FLEET_RETRY_BACKOFF_SECONDS: int = 60
    FLEET_ACTIVE_SOURCE: str = "DRY_RUN_SIMULATOR"

    # Explicit source authorization flags (never infer permission from public URL)
    LOKO_SERVER_AUTHORIZED: bool = False
    LOKO_API_KEY: str = ""
    LOKO_PUBLIC_DISPLAY_PERMITTED: bool = False
    LOKO_STORAGE_PERMITTED: bool = False
    BENGAWALK_AUTHORIZED: bool = False
    BENGAWALK_PUBLIC_DISPLAY_PERMITTED: bool = False
    BENGAWALK_STORAGE_PERMITTED: bool = False

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE_PATH),
        env_file_encoding="utf-8",
        extra="ignore"
    )

    def get_cors_origins(self) -> list[str]:
        """Return explicit, deduplicated CORS origins (never wildcard with credentials)."""
        origins: list[str] = []
        candidates: list[str] = [self.FRONTEND_URL]

        if self.APP_ENV.lower() == "development":
            candidates.extend([
                "http://localhost:5173",
                "http://127.0.0.1:5173",
                "http://localhost:4173",
                "http://127.0.0.1:4173",
            ])

        if self.CORS_ORIGINS:
            candidates.extend(self.CORS_ORIGINS.split(","))

        for raw in candidates:
            cleaned = raw.strip().rstrip("/")
            if cleaned and cleaned != "*" and cleaned not in origins:
                origins.append(cleaned)

        return origins


settings = Settings()