# TrainTrack — Geospatial Railway Network Architecture

## 1. Overview

TrainTrack uses **PostgreSQL 16 + PostGIS 3.4** (`SRID 4326`, WGS 84 `Geography` types) via `GeoAlchemy2` to store station coordinates, route geometries, and train positions:

- `stations.location`: `Geography(POINT, 4326)` with GiST index `ix_stations_location`
- `routes.route_geometry`: `Geography(LINESTRING, 4326)` with GiST index `ix_routes_route_geometry`
- `train_positions.location`: `Geography(POINT, 4326)` with GiST index `ix_train_positions_location`

All coordinate fields remain nullable because NTES does not provide geographical coordinates.

## 2. Evaluated Data Sources & Licensing

| Source | Format | Coverage | License | Notes |
|---|---|---|---|---|
| **OpenStreetMap (Overpass / Geofabrik India)** | GeoJSON / PBF | Pan-India stations & track ways | `ODbL 1.0` (attribution required) | Community-maintained; best source for actual railway track geometry |
| **DataMeet Indian Railways Dataset** | GeoJSON / CSV | Major & minor Indian stations | `CC-BY-4.0` | Good station-code mapping; some minor halts may be missing |
| **data.gov.in (Indian Railways Open Data)** | CSV / JSON | Official station lists & zones | `NDSAP` Open Data | Official metadata; often lacks track polylines |
| **NTES (Live Scraper)** | HTML | Live train schedules & stops | Operational source | Supplies station codes, sequences, distances; **no coordinates** |

TrainTrack never fabricates station coordinates or presents station-to-station straight lines as verified railway track geometry. Routes built from ordered `RouteStop` coordinates are explicitly tagged `STATION_SEQUENCE_APPROXIMATION`.

## 3. Station Coordinate Import Procedure

Use [scripts/import_stations.py](../scripts/import_stations.py) with verified CSV or GeoJSON datasets:

```powershell
# Dry-run validation first
.\backend\venv\Scripts\python.exe .\scripts\import_stations.py --file .\backend\data\stations.geojson --dry-run

# Apply verified coordinates to existing stations (preserves existing coordinates by default)
.\backend\venv\Scripts\python.exe .\scripts\import_stations.py --file .\backend\data\stations.geojson --source "DataMeet"
```

Add `--create-missing` to create new `Station` rows for codes not yet in PostgreSQL, or `--overwrite` to replace existing coordinates.

## 4. Route Geometry Generation

[route_geometry_service.py](../backend/app/services/route_geometry_service.py) provides `build_route_geometry_from_stops(db, route_id)`:
- Orders `RouteStop` records by `stop_sequence` (preserving repeated station visits).
- Requires at least 2 distinct located stops; otherwise leaves `route_geometry` as `NULL` (`INSUFFICIENT_COORDINATES`).
- Validates geometry with `ST_IsValid` before persisting `SRID 4326` `LineString`.

## 5. Geospatial API Endpoints

- `GET /api/v1/stations/nearby?lat=28.6419&lon=77.2194&radius_km=25&limit=50`
- `GET /api/v1/stations/bounds?min_lon=77.0&min_lat=28.5&max_lon=77.5&max_lat=28.8&limit=200`
- `GET /api/v1/routes/bounds?min_lon=77.0&min_lat=28.5&max_lon=77.5&max_lat=28.8&limit=100`
- `GET /api/v1/routes/{route_id}/geometry`

## 6. Testing

Run the geospatial test suite from `D:\Study_material\react\TrainTrack\backend`:

```powershell
.\venv\Scripts\python.exe -m unittest tests/test_geospatial.py -v
```
