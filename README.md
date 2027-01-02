<p align="center">
  <img src="./frontend/public/assets/traintrack-logo.png" alt="TrainTrack — Your Interface to Indian Railways, by Falkenbeast Labs" width="220" />
</p>

<h1 align="center">TrainTrack</h1>

<p align="center">
  <strong>Your Interface to Indian Railways.</strong><br />
  An independent Indian Railways information, mapping, and journey-planning platform built by <strong>Falkenbeast Labs</strong>.
</p>

<p align="center">
  <a href="https://falkenbeast.in/traintrack/"><strong>Live Website: falkenbeast.in/traintrack/</strong></a> ·
  <a href="https://falkenbeast.in/traintrack/station-explorer">Station Explorer</a> ·
  <a href="https://falkenbeast.in/traintrack/travel-tools">Travel Tools</a> ·
  <a href="https://falkenbeast.in/traintrack/about">About</a> ·
  <a href="https://falkenbeast.in/">Falkenbeast Portfolio</a>
</p>

---

## Overview

**TrainTrack** brings Indian Railways schedules, station connectivity, route geometry, indicative live-train mapping, and recorded delay/punctuality insights together in a single, calm web interface designed for both everyday travellers and railway enthusiasts.

- **Official Website:** [https://falkenbeast.in/traintrack/](https://falkenbeast.in/traintrack/)
- **Publisher / Organization:** Falkenbeast Labs
- **Developer:** Ayush Srivastava (`Falkenbeast`)
- **Repository:** [https://github.com/falkenbeast/TrainTrack](https://github.com/falkenbeast/TrainTrack)

> **Data accuracy note:** TrainTrack does **not** use direct live GPS telemetry. Displayed in-transit train positions are indicative operational estimates derived from external provider updates and verified station/route geometry. Always confirm time-critical travel decisions with official Indian Railways announcements and portals.

---

## Main Features

### Interactive Live Map
- WebGL vector atlas powered by **MapLibre GL JS** and **OpenFreeMap** (OpenStreetMap-derived tiles).
- Verified train-category classification and color coding across 9 service categories (*Vande Bharat*, *Rajdhani*, *Shatabdi*, *Duronto*, *Jan Shatabdi*, *Sampark Kranti*, *Superfast Express*, *Express*, and *Others*).
- Date-based journey instances (`train_number` + originating service date), pre-departure and cancellation lifecycle states, and station-level actual arrival/departure timing reconciliation.
- Layered atlas controls for railway tracks, stations, and zone context.

### Station Explorer
- Search and explore Indian Railways stations by code or name.
- Inspect state/zone metadata, scheduled station boards, regional hubs, and nearby connectivity.

### Travel Tools
- **Trains Between Stations** — direct train search with timings, operating days, and overnight handling.
- **Train Schedule** — ordered stopping stations, halts, timings, and route distances.
- **Journey Planner** — direct and multi-train connecting itineraries.
- **PNR Status** — 10-digit PNR lookup via external provider without storing or logging full PNR numbers.
- **Arrivals & Departures Board** — scheduled chronological station boards.
- **Train Comparison** — side-by-side comparison of timings, distance, stops, and recorded punctuality.
- **Delay History & Punctuality Statistics** — transparent summaries built from genuinely captured observations.
- **Route Explorer** — interactive route stop lists and map alignments.

---

## Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React 18, Vite 6, React Router 7, Tailwind CSS 4, MapLibre GL JS, Recharts, Axios, Lucide React |
| **Backend** | Python, FastAPI, Uvicorn, Pydantic / Pydantic Settings, SQLAlchemy, Alembic |
| **Database & Geospatial** | PostgreSQL, PostGIS, GeoAlchemy2, Shapely, Osmium |
| **Scraping / Data Jobs** | HTTPX, Playwright, BeautifulSoup4 |
| **Maps & Open Data** | OpenFreeMap vector tiles, OpenStreetMap (`ODbL`), DataMeet Indian Railways (`CC BY 4.0`) |
| **Delivery & Edge** | Cloudflare Workers (frontend hosting with static prerendered SEO routes & API proxy) |
| **Cloud Backend & DB** | Google Cloud Run (containerized API), Neon PostgreSQL + PostGIS |

---

## Architecture Overview

```text
TrainTrack/
├── frontend/               # React + Vite web app, MapLibre atlas, SEO prerendering & Cloudflare Worker
│   ├── public/assets/      # Official TrainTrack brand, favicon, PWA & Open Graph assets
│   ├── scripts/            # Static route SEO prerender script (sitemap.xml, robots.txt, JSON-LD)
│   ├── src/                # Components, pages, hooks, API clients, and utils
│   └── tests/              # Frontend and Cloudflare Worker unit tests
├── backend/                # FastAPI API, classification services, lifecycle & timing engines
│   ├── app/api/routes/     # REST endpoints (/api/v1/*)
│   ├── app/services/       # Classification, identity, lifecycle, timing & travel tools services
│   ├── app/tracking/       # Operational position estimation engine
│   ├── app/workers/        # Background verification and refresh workers
│   └── tests/              # Backend unit and integration tests
├── cloudflare/api-proxy/   # Cloudflare Worker selective caching & CORS proxy for the API
├── database/               # Database scripts and schema assets
├── deploy/                 # Deployment configurations
├── docs/                   # Architecture, GIS, coverage & PostgreSQL documentation
└── docker-compose.yml      # Local PostgreSQL + PostGIS database service
```

### Data Providers & Attribution

- **Loko** ([loko.devh.in](https://loko.devh.in/)) — primary Live Map positions, schedules, running status, routes, delays, PNR status, and coach information.
- **Indian Railways / NTES** ([enquiry.indianrail.gov.in/mntes/](https://enquiry.indianrail.gov.in/mntes/)) — actual arrival/departure timing fallback.
- **Transit Radar / Bengawalk** ([transit.bengawalk.com](https://transit.bengawalk.com/)) — GTFS-RT feed, Travel Tools, and punctuality analytics *(not the main Live Map provider)*.
- **OpenFreeMap** ([openfreemap.org](https://openfreemap.org/)) & **OpenStreetMap** ([copyright](https://www.openstreetmap.org/copyright)) — vector basemap, railway tracks, and boundaries (`ODbL`).
- **DataMeet** ([github.com/datameet/railways](https://github.com/datameet/railways)) — Indian Railways station coordinates (`CC BY 4.0`).

---

## Local Development

### Prerequisites

- **Node.js** (with `npm`)
- **Python 3** (with `venv`)
- **PostgreSQL + PostGIS** (local install or Docker via `docker-compose.yml`)

### 1. Database (Optional via Docker)

Copy the backend environment template and configure your local database credentials before starting PostgreSQL/PostGIS:

```powershell
# Windows (PowerShell)
Copy-Item backend\.env.example backend\.env
docker compose up -d db
```

*(See [`docs/postgresql_setup.md`](./docs/postgresql_setup.md) for full PostgreSQL/PostGIS setup details.)*

### 2. Backend Setup

```powershell
# Windows (PowerShell)
cd backend
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

On macOS / Linux:

```bash
cd backend
source venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

By default the backend runs at `http://127.0.0.1:8000` (API prefix `/api/v1`).

### 3. Frontend Setup

```bash
cd frontend
npm install
npm run dev
```

By default the Vite dev server runs at `http://localhost:5173` and connects to `http://127.0.0.1:8000/api/v1`.

### Running Tests & Production Build

```bash
# Frontend & Worker unit tests
cd frontend
node --test tests/*.test.js

# Production build (includes SEO prerendering for all 13 public routes)
npm run build
```

---

## Environment Configuration

Do **not** commit real `.env` files, API keys, database passwords, or admin keys.

Use the provided templates as references:

- **Backend (development):** [`backend/.env.example`](./backend/.env.example) — defines `APP_ENV`, `DATABASE_URL`, `POSTGRES_*`, `FRONTEND_URL`, `CORS_ORIGINS`, `ADMIN_API_KEY`, rate-limit, and scheduler settings.
- **Backend (production):** [`backend/.env.production.example`](./backend/.env.production.example) — template for production deployments.
- **Frontend (production):** [`frontend/.env.production.example`](./frontend/.env.production.example) — defines public Vite build-time variables (`VITE_SITE_URL`, `VITE_APP_BASE_PATH`, `VITE_API_BASE_URL`, `VITE_ENABLE_LIVE_MAP`). Note that Vite exposes all `VITE_*` values to the browser bundle, so never store secrets in them.

---

## Documentation

- [Geospatial Network](./docs/geospatial_network.md)
- [Railway Atlas Architecture](./docs/railway_atlas_architecture.md)
- [Position Estimation Engine](./docs/position_estimation.md)
- [Indian Railway Network Coverage](./docs/indian_railway_network_coverage.md)
- [Station Coordinate Integration](./docs/station_coordinate_integration.md)
- [Train Catalogue Coverage](./docs/train_catalogue_coverage.md)
- [Historical Analytics](./docs/historical_analytics.md)
- [PostgreSQL + PostGIS Setup](./docs/postgresql_setup.md)
- [Deployment & Migration Guide](./docs/vps_deployment_and_migration_guide.md)
- [Frontend Deployment Checklist](./frontend/DEPLOYMENT_CHECKLIST.md)

---

## Organization & Developer

- **Organization:** Falkenbeast Labs
- **Developer:** Ayush Srivastava (`Falkenbeast`)
- **Portfolio:** [https://falkenbeast.in/](https://falkenbeast.in/)
- **TrainTrack Production:** [https://falkenbeast.in/traintrack/](https://falkenbeast.in/traintrack/)
- **Contact:** [arshayush21@gmail.com](mailto:arshayush21@gmail.com)

---

## License

No `LICENSE` file is currently included in this repository. Unless a license is added later, all rights are reserved by Falkenbeast Labs / Ayush Srivastava.

---

## Disclaimer

**TrainTrack is an independent project by Falkenbeast Labs.** It is **not** affiliated with, authorized by, maintained by, or endorsed by **Indian Railways**, **CRIS**, or **NTES**. Train schedules, running status, station boards, PNR details, and estimated positions depend on third-party/public data sources and may be incomplete or delayed. Always verify urgent travel details with official Indian Railways sources.
