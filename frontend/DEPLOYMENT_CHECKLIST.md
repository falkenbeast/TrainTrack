# TrainTrack — Production Deployment Runbook (`FalkenBeast.in`)

**Product:** TrainTrack — *Your Interface to Indian Railways.*  
**Organisation:** Falkenbeast Labs  
**Target Domain:** `https://falkenbeast.in` (`www.falkenbeast.in` → redirect to apex or vice versa)  
**Backend API:** `https://api.falkenbeast.in/api/v1`

---

## 1. Recommended Deployment Architecture
- **Frontend (`frontend/dist/`)**: Static CDN host (Cloudflare Pages, Vercel, or Netlify) serving prerendered `/<route>/index.html`, `/sitemap.xml`, and `/robots.txt`, with SPA fallback to `/index.html` for unknown paths.
- **Backend (`backend/`)**: Single FastAPI service (`uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2`) behind HTTPS reverse proxy (Render, Railway, Fly.io, or VPS + Caddy/Nginx).
- **Database**: Managed PostgreSQL 16 + PostGIS 3.4 (`pg_trgm` extension enabled) on a **private network only** (never expose port `5432`/`5433` publicly).

## 2. Production Database Setup
1. Provision PostgreSQL 16 + PostGIS 3.4 and enable extensions:
   ```sql
   CREATE EXTENSION IF NOT EXISTS postgis;
   CREATE EXTENSION IF NOT EXISTS pg_trgm;
   ```
2. Restore the latest verified dump from backup:
   ```bash
   pg_restore --no-owner --no-privileges -d "$DATABASE_URL" traintrack_db.dump
   ```
3. Verify schema revision (do **not** overwrite the local database):
   ```bash
   alembic current   # expected: f1a2b3c4d5e6 (head)
   ```

## 3. Environment Variable Configuration
- **Backend**: Copy `backend/.env.production.example` → server environment variables (`APP_ENV=production`, `DEBUG=false`, `FRONTEND_URL=https://falkenbeast.in`, `CORS_ORIGINS=https://falkenbeast.in,https://www.falkenbeast.in`, real `DATABASE_URL`, `NTES_SCHEDULER_ENABLED=false` initially).
- **Frontend**: Copy `frontend/.env.production.example` → build-time variables (`VITE_SITE_URL=https://falkenbeast.in`, `VITE_API_BASE_URL=https://api.falkenbeast.in/api/v1`, `VITE_ENABLE_LIVE_MAP=true`).

## 4. Database Migration Procedure
```bash
cd backend
alembic current
alembic upgrade head
```

## 5. Backend Deployment Startup Command
```bash
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2 --proxy-headers --forwarded-allow-ips='*'
```
*(No auto-reload in production; unhandled errors return safe JSON 500 without stack traces.)*

## 6. Frontend Production Build & Deployment
```bash
cd frontend
VITE_SITE_URL=https://falkenbeast.in \
VITE_API_BASE_URL=https://api.falkenbeast.in/api/v1 \
VITE_ENABLE_LIVE_MAP=true \
npm run build
```
Upload `frontend/dist/` to your static host. Confirm:
- `/<route>/index.html` is served directly for all 13 public routes.
- `/sitemap.xml` and `/robots.txt` return HTTP `200` with proper MIME types.
- Unmatched routes fall back to `/index.html`.

## 7. Domain DNS & HTTPS Configuration
| Type | Name | Target |
| --- | --- | --- |
| `CNAME` / `A` | `@` (`falkenbeast.in`) | Frontend host endpoint |
| `CNAME` | `www` | Frontend host (redirect to `https://falkenbeast.in`) |
| `CNAME` | `api` (`api.falkenbeast.in`) | Backend host endpoint |

Enable automatic TLS/SSL (Let's Encrypt / Cloudflare Universal SSL), force HTTP → HTTPS redirect, enable HSTS (`Strict-Transport-Security`), and turn on Brotli/gzip compression.

## 8. Post-Deploy Health Checks & Search Console
1. `GET https://api.falkenbeast.in/api/v1/system/health` → `{"status":"operational"}`
2. `GET https://api.falkenbeast.in/api/v1/travel-tools/punctuality-overview` → HTTP `200`
3. Verify `https://falkenbeast.in/robots.txt` lists `Sitemap: https://falkenbeast.in/sitemap.xml`
4. Verify `https://falkenbeast.in/sitemap.xml` lists all 13 `https://falkenbeast.in/...` routes
5. Submit `https://falkenbeast.in/sitemap.xml` in Google Search Console & Bing Webmaster Tools.
6. Confirm Live Map tab is visible and accessible (`VITE_ENABLE_LIVE_MAP=true`) with its approximate-position disclaimer preserved.

## 9. Rollback Procedure
- **Frontend**: Re-publish the previous static deployment artifact (instant rollback on Cloudflare Pages/Vercel/Netlify).
- **Backend**: Roll back to the previous container/release image.
- **Database**: Restore from the last verified `.dump` backup via `pg_restore --clean --no-owner -d "$DATABASE_URL" backup.dump`.

## 10. Required Branding Assets (Still Missing in `frontend/public/`)
Place real Falkenbeast Labs assets before launch (no placeholders were fabricated):
- `favicon.ico` and/or `favicon.svg`
- `apple-touch-icon.png` (`180×180`)
- `site.webmanifest` (+ `icon-192.png`, `icon-512.png`)
- `og-image.png` (`1200×630`)
