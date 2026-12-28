# TrainTrack — Estimated Train Position Engine

> **Important:** TrainTrack does **not** use live GPS telemetry. All in-transit coordinates are operational estimates derived from NTES station updates and verified station/route geometry.

## 1. Architecture

The estimation engine lives in [position_estimator.py](../backend/app/tracking/position_estimator.py) (`estimate_journey_position()`), persists snapshots via `persist_estimated_position()` in [position_service.py](../backend/app/services/position_service.py), runs after ingestion in [train_updater.py](../backend/app/workers/train_updater.py), and is exposed read-only via `GET /api/v1/trains/{train_number}/position` in [trains.py](../backend/app/api/routes/trains.py).

## 2. Interpolation Mathematics

1. **Segment Identification:** Resolves `departed_stop` (`last_departed_station_id`) and `upcoming_stop` (`upcoming_station_id`) in strict `stop_sequence` order, disambiguating repeated station visits using `current_distance_km`.
2. **Time Progress (`fraction`):**
   $$\text{fraction} = \text{clamp}\!\left(\frac{t_{\text{now}} - t_{\text{departed}}}{t_{\text{expected\_arrival}} - t_{\text{departed}}}, 0.0, 1.0\right)$$
   - `t_expected_arrival` prefers `upcoming_stop.actual_arrival_at` (NTES ETA), falling back to `scheduled_arrival_at + delay`, or `distance / observed_speed_kmh`.
3. **Spatial Calculation:**
   - **Verified Route Geometry (`ROUTE_GEOMETRY_INTERPOLATION`):** Uses PostGIS `ST_LineLocatePoint` and `ST_LineInterpolatePoint` along `routes.route_geometry` (`SRID 4326`).
   - **Station-to-Station Approximation (`STATION_TO_STATION_APPROXIMATION`):** Linear interpolation between `(lat1, lon1)` and `(lat2, lon2)` when track geometry is unavailable.
   - If station coordinates are missing, returns `POSITION_UNAVAILABLE` without fabricating coordinates.

## 3. Position States & Confidence

- `CONFIRMED_AT_STATION` — Confirmed at a station or `COMPLETED` at destination with valid coordinates.
- `ESTIMATED_IN_TRANSIT` — Interpolated between `last_departed_station` and `upcoming_station` with fresh source data.
- `POSITION_STALE` — `source_updated_at` exceeds `NTES_POSITION_STALE_MINUTES` (default `30`) or is in the future.
- `POSITION_UNAVAILABLE` — Missing coordinates, missing segment/timings, `YET_TO_START`, or `CANCELLED`.

Confidence (`0.0`–`1.0`, `HIGH` / `MEDIUM` / `LOW` / `NONE`) combines source freshness, confirmed departure timestamp, ETA quality, valid segment distance, and route-geometry availability. Stale positions are capped at `0.35` (`LOW`).

## 4. API Response Format

`GET /api/v1/trains/{train_number}/position?journey_date=YYYY-MM-DD` returns `train_number`, `train_name`, `journey_date`, `journey_status`, `position_status`, `latitude`, `longitude`, `last_departed_station`, `upcoming_station`, `segment_progress`, `source_updated_at`, `calculated_at`, `confidence_score`, `confidence_level`, `approximation_method`, `is_stale`, and `staleness`.
