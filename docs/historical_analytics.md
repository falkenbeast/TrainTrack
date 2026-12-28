# TrainTrack — Historical Analytics & Journey Intelligence

## 1. Architecture

Analytics are computed directly in PostgreSQL via SQLAlchemy aggregate queries in [analytics_service.py](../backend/app/services/analytics_service.py) and exposed read-only through [analytics.py](../backend/app/api/routes/analytics.py). No NTES scraping or record mutation occurs during analytics requests.

## 2. Metrics & Calculation Formulas

- **On-Time Performance (`ON_TIME_THRESHOLD_MINUTES = 15`):**
  $$\text{On-Time \%} = \frac{\text{Journeys with } \text{overall\_delay\_minutes} \le 15}{\text{Journeys with } \text{overall\_delay\_minutes IS NOT NULL}} \times 100$$
- **Average / Min / Max Delay:** Computed strictly over `overall_delay_minutes IS NOT NULL`.
- **Missing-Data Handling:** Missing delay values (`NULL`) are never counted as `0` delay. Unavailable historical dates are never inferred as `CANCELLED`.

## 3. API Endpoints

- `GET /api/v1/analytics/overview?start_date=&end_date=`
- `GET /api/v1/analytics/journey-trends?start_date=&end_date=`
- `GET /api/v1/analytics/delays?start_date=&end_date=&min_samples=1&limit=10`
- `GET /api/v1/analytics/trains?start_date=&end_date=&min_samples=1&page=1&page_size=20`
- `GET /api/v1/analytics/trains/{train_number}?start_date=&end_date=`
- `GET /api/v1/analytics/trains/{train_number}/journeys/{journey_date}`
- `GET /api/v1/analytics/routes?start_date=&end_date=&limit=25`
- `GET /api/v1/analytics/journeys?start_date=&end_date=&status=&search=&sort_dir=desc&page=1&page_size=20`
- `GET /api/v1/analytics/journeys/export?...` (CSV export capped at `5000` rows, excluding internal DB IDs)
