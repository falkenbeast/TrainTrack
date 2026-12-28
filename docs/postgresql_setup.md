# TrainTrack PostgreSQL + PostGIS Setup (Docker)

This guide covers running the local PostgreSQL + PostGIS database for TrainTrack using Docker Compose on Windows (PowerShell).

## Prerequisites

1. **Docker Desktop** installed on Windows.
2. **`backend/.env`** configured with matching `DATABASE_URL`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `POSTGRES_DB` values (see [backend/.env.example](../backend/.env.example)).

## 1. Start Docker Desktop

Launch **Docker Desktop** from the Windows Start Menu and wait until the engine status shows **Running**, or verify from PowerShell:

```powershell
docker info
```

## 2. Start the Database Container

From the project root (`D:\Study_material\react\TrainTrack`), run:

```powershell
docker-compose.exe up -d
```

This pulls `postgis/postgis:16-3.4` (on first run), creates the persistent volume `traintrack_pgdata`, initializes the `traintrack` database, and exposes PostgreSQL on `127.0.0.1:5433` (mapped to container port `5432`).

## 3. Check Container Health

```powershell
docker-compose.exe ps
```

Wait until the `traintrack-db` service reports `(healthy)`. You can also inspect the health check directly:

```powershell
docker inspect --format "{{.State.Health.Status}}" traintrack-db
```

## 4. Verify PostgreSQL Connectivity

```powershell
docker-compose.exe exec db pg_isready -U postgres -d traintrack
```

Expected output: `/var/run/postgresql:5432 - accepting connections`.

## 5. Verify PostGIS Extension

```powershell
docker-compose.exe exec db psql -U postgres -d traintrack -c "SELECT PostGIS_Full_Version();"
```

## 6. Stop the Database Safely

To stop the container without removing data:

```powershell
docker-compose.exe stop
```

Or to stop and remove the container while keeping the persistent volume intact:

```powershell
docker-compose.exe down
```

> **WARNING — Persistent Data Protection:**
> Never run `docker-compose.exe down -v` or `docker volume rm traintrack_pgdata` unless you intentionally want to **permanently delete all database data**. The `traintrack_pgdata` volume preserves your data across container restarts, container recreations, and Docker Desktop restarts.

## 7. SQLAlchemy Database Architecture

The foundational database layer lives in [backend/app/core/database.py](../backend/app/core/database.py) and integrates with [backend/app/config.py](../backend/app/config.py):

- **Environment Configuration:** `Settings` loads `DATABASE_URL` from `backend/.env` using an absolute path (`backend/.env`), so configuration resolves consistently regardless of working directory.
- **Engine & Connection Pooling:** A single synchronous SQLAlchemy 2.x `engine` (`postgresql+psycopg`) is created at module level with `pool_size=5`, `max_overflow=10`, `pool_timeout=30`, `pool_recycle=1800`, `pool_pre_ping=True`, and `connect_timeout=5`.
- **Session Management:** `SessionLocal` (`sessionmaker`) creates request-scoped sessions (`autocommit=False`, `autoflush=False`, `expire_on_commit=False`). FastAPI routes receive a session via `Depends(get_db)`, which yields a session and guarantees `db.close()` in `finally`.
- **Declarative Base:** `Base` (`DeclarativeBase`) serves as the base class for upcoming ORM models.
- **FastAPI Lifecycle:** [backend/app/main.py](../backend/app/main.py) uses `lifespan` to run `check_database_connection()` on startup (without crashing if the DB is temporarily unavailable) and `dispose_engine()` on shutdown.

## 8. Verifying Connectivity & Running Database Tests

Verify Python-to-PostgreSQL connectivity from `D:\Study_material\react\TrainTrack\backend`:

```powershell
.\venv\Scripts\python.exe -c "from app.core.database import check_database_connection; print(check_database_connection())"
```

Run the database infrastructure test suite from `D:\Study_material\react\TrainTrack\backend`:

```powershell
.\venv\Scripts\python.exe -m unittest tests/test_database.py tests/test_models.py -v
```

## 9. ORM Model Architecture

All seven ORM models are registered under the single `Base` (`DeclarativeBase`) from [backend/app/core/database.py](../backend/app/core/database.py) and exported via [backend/app/models/__init__.py](../backend/app/models/__init__.py):

- **`trains`** ([train.py](../backend/app/models/train.py)): Master train catalog keyed by unique `train_number`.
- **`stations`** ([station.py](../backend/app/models/station.py)): Master station catalog keyed by unique `station_code`, with nullable `latitude`, `longitude`, and `Geography(POINT, 4326)` `location`. Application services and seed scripts must keep `latitude`/`longitude` and `location` synchronized.
- **`routes` & `route_stops`** ([route.py](../backend/app/models/route.py)): Route versions (`is_active`) and ordered stops (`uq_route_stops_route_sequence` on `(route_id, stop_sequence)`), preserving repeated station visits.
- **`journeys` & `journey_stops`** ([journey.py](../backend/app/models/journey.py)): Single source of truth for both active and historical journeys (`uq_journeys_train_date` on `(train_id, journey_date)`). `journey_stops` preserves `raw_station_name` and `raw_station_code` with nullable `station_id` so incomplete NTES records are never lost.
- **`train_positions`** ([train_position.py](../backend/app/models/train_position.py)): Tracks `CONFIRMED_AT_STATION`, `ESTIMATED_IN_TRANSIT`, `STALE`, `YET_TO_START`, and `COMPLETED` snapshots. A partial unique index (`uq_train_positions_current_per_journey`) enforces at most one `is_current = TRUE` row per journey, and `ix_train_positions_location` provides a GiST spatial index. All timestamps use `DateTime(timezone=True)` (`TIMESTAMPTZ`).

## 10. Alembic Migrations

Alembic is configured inside [backend/](file:///D:/Study_material/react/TrainTrack/backend):

- **`backend/alembic.ini`**: Leaves `sqlalchemy.url` blank; `env.py` loads `DATABASE_URL` dynamically from `app.config.settings`.
- **`backend/alembic/env.py`**: Binds `target_metadata = Base.metadata` (via `app.models`), supports both offline and online modes, and uses `geoalchemy2.alembic_helpers` plus `public`-schema filtering so PostGIS/TIGER/Topology system tables are never dropped or recreated.
- **`backend/alembic/versions/`**: Contains migration revisions (starting with `b86cbb2cf651_initial_traintrack_schema.py`, which runs `CREATE EXTENSION IF NOT EXISTS postgis` before creating the seven application tables).

### Common Migration Commands (run from `D:\Study_material\react\TrainTrack\backend`)

```powershell
# Generate a new migration after model changes
.\venv\Scripts\python.exe -m alembic revision --autogenerate -m "description"

# Apply all pending migrations
.\venv\Scripts\python.exe -m alembic upgrade head

# Check current applied revision
.\venv\Scripts\python.exe -m alembic current

# View migration history
.\venv\Scripts\python.exe -m alembic history

# Safely roll back one revision (inspect downgrade() first; never drop PostGIS extension)
.\venv\Scripts\python.exe -m alembic downgrade -1
```

## 11. Timezone Policy & NTES Normalization

Date/time parsing and NTES normalization live in [date_utils.py](../backend/app/utils/date_utils.py) and [ntes_normalizer.py](../backend/app/utils/ntes_normalizer.py):

- **Operational Timezone & Storage:** All NTES timestamps are parsed in `Asia/Kolkata` (`ZoneInfo("Asia/Kolkata")`) and converted to UTC-aware `datetime` objects (`TIMESTAMPTZ`) before persistence. Naive `datetime` objects are never used for database fields.
- **Year Rollover & Multi-Day Journeys:** `resolve_ntes_day_month_datetime()` resolves `DD-Mon HH:MM` strings against `journey_date` and the previous stop's resolved timestamp (`reference_dt`), selecting the closest valid calendar date across `(year - 1, year, year + 1)`. This handles midnight, month, and Dec→Jan year rollovers without misinterpreting multi-day journeys.
- **Delay Normalization:** `parse_delay_minutes()` preserves the scraper's validated delay parsing (`On Time` → `0`, `45 min` → `45`, `01:13 Hr` → `73`, `1 Hr 13 Min` → `73`).
- **Incomplete NTES Records:** `normalize_ntes_payload()` preserves `raw_station_name` and `raw_station_code`, keeps missing `station_code` values as `None` without discarding stops, preserves repeated station visits by `stop_sequence`, retains `is_dynamic` ETA/ETD flags, and never infers `CANCELLED` from missing data.

## 12. Persistence Service Architecture

Transactional persistence lives under `backend/app/services/`:

- **`train_service.py`:** Upserts `Train` by `train_number` while preserving enrichment fields (`train_type`, `operator_zone`, `runs_on_days`).
- **`station_service.py`:** Resolves/upserts `Station` by `station_code` and synchronizes `latitude`/`longitude` with PostGIS `location` (`SRID 4326`). Missing `station_code` values return `None` without fabricating identifiers.
- **`route_service.py`:** Compares normalized `(stop_sequence, station_id, stop_type)` signatures against the active `Route` so repeated scrapes reuse the active route while genuine structural changes create a new active version.
- **`journey_service.py`:** Upserts `Journey` by `(train_id, journey_date)` and `JourneyStop` by `(journey_id, stop_sequence)`, preserving historical records, `completed_at`, and non-null timings/delays if later scrapes are incomplete.
- **`position_service.py`:** Records confirmed/in-transit NTES position snapshots without fabricating coordinates or classifying a departed station as current physical location, maintaining a single `is_current = TRUE` row per journey.
- **`ntes_ingestion_service.py`:** Owns the main transaction boundary via `ingest_ntes_payload(db, payload, commit=True)`, coordinating normalization and all persistence services with automatic rollback on error.

## 13. Train-Search API Integration

`POST /api/v1/trains/search` in [trains.py](../backend/app/api/routes/trains.py) integrates PostgreSQL persistence while keeping the original response contract unchanged:

- **Database Dependency:** Injects `db: Session = Depends(get_db)` backed by the shared `SessionLocal` factory and closes the session in `finally`.
- **Workflow:** Validates `train_number` (`4–6` digits) → runs `scrape_train()` in `run_in_threadpool` → runs `ingest_ntes_payload(db, result)` in `run_in_threadpool` → returns `{"success": True, "message": "Train information retrieved.", "data": result}` with the original NTES payload (no ORM objects or database IDs exposed).
- **Error Handling:** Returns `422` for invalid train numbers, `400`/`502` for scraper or empty/invalid NTES payloads, `503` if database persistence fails (without exposing credentials, SQL, or stack traces), and `500` for unexpected errors.
- **API Tests:**
  ```powershell
  .\venv\Scripts\python.exe -m unittest tests/test_train_api.py -v
  ```

## 14. Historical Journey Collection

Historical collection is implemented in [historical_collection_service.py](../backend/app/services/historical_collection_service.py) and exposed via [scripts/collect_historical_journeys.py](../scripts/collect_historical_journeys.py):

- **NTES Historical Access Window:** Real-world verification showed NTES returns `COMPLETED` records with full station timings for recent past dates (e.g. yesterday), while older dates outside NTES's rolling window return no journey panel (`NO_DATA_AVAILABLE`). Unavailable dates are never converted to `CANCELLED` and never create fake `Journey` rows.
- **Collection Statuses:** `COLLECTED`, `ALREADY_COLLECTED`, `NO_DATA_AVAILABLE`, `SOURCE_UNAVAILABLE`, and `COLLECTION_FAILED`.
- **Sequential Throttling & Resume:** `collect_historical_date_range()` iterates sequentially with a configurable `--delay` (default `5.0s`) between actual NTES requests, skips already-collected dates on re-run/resume, and handles `KeyboardInterrupt` gracefully.
- **CLI Usage (from `D:\Study_material\react\TrainTrack`):**
  ```powershell
  .\backend\venv\Scripts\python.exe .\scripts\collect_historical_journeys.py --train 12301 --start 2026-12-21 --end 2026-12-23 --delay 5
  ```
- **Dry-Run Mode:** Add `--dry-run` to preview which dates would be scraped vs. skipped without querying NTES or writing to PostgreSQL.

## 15. Automated 8-Minute NTES Scheduler

Centralized periodic refreshing is implemented in [train_updater.py](../backend/app/workers/train_updater.py) and [scheduler.py](../backend/app/workers/scheduler.py), integrated into FastAPI's `lifespan` in [main.py](../backend/app/main.py):

- **Refresh Interval:** Defaults to `480` seconds (`8` minutes) via `NTES_REFRESH_INTERVAL_SECONDS=480`.
- **Environment Configuration:**
  - `NTES_SCHEDULER_ENABLED=true` (set to `false` to disable the scheduler)
  - `NTES_REFRESH_INTERVAL_SECONDS=480`
  - `NTES_REQUEST_DELAY_SECONDS=2`
  - `NTES_MAX_JOURNEYS_PER_CYCLE=50`
- **Active Journey Selection:** Queries PostgreSQL using `Asia/Kolkata` operational dates (`[today - 2d, today + 1d]`), prioritizing `RUNNING` journeys, then journeys approaching scheduled departure, while excluding `COMPLETED` and `CANCELLED` journeys.
- **Session & Failure Isolation:** Each refresh creates and closes its own independent `SessionLocal()` session. Individual NTES or DB errors are logged (without exposing credentials) and never stop remaining journeys. Unchanged source position data does not create duplicate `train_positions` rows.
- **Monitoring:** Inspect live scheduler status and last-cycle metrics via `GET /api/v1/system/scheduler`.
- **Single-Instance Deployment Note:** Run FastAPI with a single worker (`--workers 1`) when `NTES_SCHEDULER_ENABLED=true`. If multiple Uvicorn/Gunicorn workers are used, each worker process would start its own scheduler; in multi-worker deployments, disable the in-process scheduler (`NTES_SCHEDULER_ENABLED=false`) and run a dedicated single-instance worker.
