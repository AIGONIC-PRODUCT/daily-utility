# CI Root Cause Analysis — Daily Utility (`Quality checks` Run #27)

- **Repository**: `AIGONIC-PRODUCT/daily-utility`
- **Failed run**: [Quality checks #27 (`52690013477`)](https://github.com/AIGONIC-PRODUCT/daily-utility/actions/runs/52690013477) — commit `b219649` (`Change default API port from 8002 to 8001`)
- **Job status in Run #27**:
  - `web`: **failure** (`70 passed, 36 failed, 2 skipped` reported)
  - `backend-tests`: **success**
  - `postgres-migration-check`: **success**
  - `security-scan`: **success**
  - `docker-build-and-scan`: **success**

## 1. Primary Infrastructure Root Cause

In `.github/workflows/quality.yml`, job `web` ran `npm run test:e2e -- --workers=1` **without starting PostgreSQL, Redis, or the FastAPI backend**.

- `frontend/vite.config.js` (after commit `b219649`) proxied `/api` requests from `vite preview` (`127.0.0.1:5175`) to `http://127.0.0.1:8001`.
- Nothing listened on `127.0.0.1:8001` inside the `web` runner, causing `ECONNREFUSED 127.0.0.1:8001` on every unmocked API/WebSocket request.
- Additionally, the actual backend health check endpoint is **`/api/health`** (`GET /api/health?shallow=true`), not `/health`, and `/api/auth/config` serves auth feature flags.

## 2. Port Consistency Audit

| File | Before | After | Note |
| --- | --- | --- | --- |
| `frontend/vite.config.js` | `API_PORT \|\| '8001'` (in `b219649`) | `API_PORT \|\| '8001'` | Already aligned |
| `.env.example` | `API_PORT=8002` | `API_PORT=8001` | Aligned host default |
| `docker-compose.yml` | `"${API_PORT:-8002}:8000"` | `"${API_PORT:-8001}:8000"` | Aligned host default; internal ports preserved |
| `.github/workflows/quality.yml` (`web`) | No backend started | `API_PORT: "8001"`, `uvicorn --port 8001` | Isolated CI backend |
| `backend/Dockerfile`, `frontend/nginx.conf`, `infra/nginx/lb.conf`, `infra/monitoring/prometheus.yml` | `api:8000` | `api:8000` | Internal container port preserved |
| `docker-compose.yml` (`mcp` / `bow`) | `mcp:8001` / `bow:8002` | `mcp:8001` / `bow:8002` | Internal container ports preserved |

## 3. Secondary Root Causes Found Against a Live FastAPI Backend

Reproducing the full suite locally against an isolated FastAPI instance (`127.0.0.1:18001`, leaving local port `8001` untouched) exposed **19 desktop failures** (matching the CI failure set) plus **1 mobile-only failure**, grouped into 5 concrete causes:

1. **Guest Mode Removal (E2E test drift — 15 tests)**
   - `test.beforeEach` mocked `GET /api/auth/me` → `401`.
   - `frontend/src/App.tsx:345` intentionally redirects unauthenticated users to `/login` after Guest Mode removal, so tests navigating directly to `/`, `/services`, `/service/1`, or `/settings` without mocking a customer session landed on `/login` (and `local provider samples` passed vacuously on `/login`).
2. **Legacy `/api/ai/*` & Unmocked Session Endpoints (E2E test drift — 5 assistant tests + 1 search test)**
   - `frontend/src/App.tsx:2544` calls `GET /api/agent/sessions?limit=50` when `<Assistant />` opens. Unmocked requests reached FastAPI with fake token `'test-token'`, returned **`401 Unauthorized`**, and `frontend/src/services/api.ts:90` logged the user out to `/login`.
   - Confirmed directly in FastAPI logs: `GET /api/agent/sessions?limit=50 401`, `PUT /api/profile/location 401`, and `GET /api/bookings 401`.
   - `frontend/src/App.tsx:2684` calls `POST /api/agent/chat` (tests still mocked legacy `**/api/ai/chat`).
   - `frontend/src/App.tsx:526` calls `GET /api/services?q=...` (test still mocked removed legacy `**/api/ai/search`).
3. **Async Reverse-Geocoding Race Condition (Real Application Bug — `ProfileAddresses.tsx`)**
   - In `frontend/src/components/organisms/ProfileAddresses.tsx`, clicking **Use current GPS location** triggered `reverseGeocodeAddress()` asynchronously and unconditionally overwrote `draft.address`, clobbering any manual street address typed while geocoding was in flight.
   - In the customer profile E2E test, Nominatim returned `North Coimbatore Flyover, Gandhipuram, Coimbatore, Tamil Nadu 641001` after the test had typed `1 Market Road, Coimbatore`.
4. **`CountryPhoneInput` Value Split (E2E test drift — 1 test)**
   - `CountryPhoneInput` renders `+91` in the country selector button and stores national digits `9999999992` in `<input>`. The test asserted `toHaveValue('+919999999992')` even though the submitted API payload already sent `+919999999992`.
5. **Updated UI Behavior & Quick Options (E2E test drift — 2 tests)**
   - `live-location-store.ts` starts in `idle` (`YOUR LOCATION`) and requests GPS permission only on explicit user click (`LOCATION ACCESS`), matching the permission-on-demand requirement.
   - `AGENT_CUSTOMER_QUICK_OPTIONS` in `frontend/src/App.tsx:2447` renders `Create a booking for me`, `My Bookings`, `Find a Service`, `Pricing Information`, `Track My Booking`, and `Payment & Invoice` (test checked the older pre-BOW list).
