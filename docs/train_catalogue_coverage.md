# TrainTrack — Indian Railways Train Catalogue Coverage & Provenance

**Acquisition & Import Date:** 2026-12-24  
**Database:** PostgreSQL 16 + PostGIS 3.4 + `pg_trgm` (`traintrack`, Alembic revision `9e6d444910d1`)

---

## 1. Data Sources & Licensing

| Source | Details | Licence | Freshness / Provenance |
| :--- | :--- | :--- | :--- |
| **Indian-Railway-Data** (`prasenjit-27/Indian-Railway-Data/trains.json`) | Primary bootstrap catalogue downloaded programmatically (`96.67 MB`). | **MIT Licence** | Repository updated `2026-08-30T03:31:17Z`. |
| **railpull** (`shwetankg07/railpull`) | Investigated for NTES timetable extraction architecture. | `NOASSERTION` (code repo only, no pre-packaged JSON dataset). | Not used for automated bulk crawling; retained MIT bootstrap catalogue instead. |
| **Open Government Data (OGD) India Timetable** | Official government reference dataset. | Government Open Data | Listed update date is **24 January 2018**; documented as historical reference only, not used as primary current source. |

---

## 2. Import Validation & Coverage

- **Total Raw Records in `trains.json`:** `5,208`
- **Valid Train Records Imported (`train_catalogue`):** `5,138`
- **Invalid Train Records Skipped:** `70` (missing valid train number or train name)
- **Duplicate Trains Skipped:** `0`
- **Valid Ordered Route Stops Imported (`train_catalogue_stops`):** `406,878`
- **Invalid Stops Skipped:** `2`
- **Unique Station Codes Referenced:** `8,538`

---

## 3. Architecture & Limitations

1. **Separation of Concerns:** `train_catalogue` and `train_catalogue_stops` are strictly separated from operational `trains`, `journeys`, and `searchHistory`. Autocomplete queries (`/api/v1/trains/catalogue/search`) never trigger NTES scraping.
2. **Freshness Limitation:** While `Indian-Railway-Data` was updated in August 2026, individual train schedules, special trains, or recent timetable revisions may differ from live NTES data. Live operational lookup still uses NTES when the user explicitly initiates tracking.
3. **Incompleteness:** `5,138` trains represents a substantial bootstrap catalogue but not every temporary/special or newly introduced Indian Railways service.
