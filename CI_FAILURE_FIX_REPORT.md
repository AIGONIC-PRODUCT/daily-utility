# CI Failure Fix Report — Daily Utility

## Summary of Changes

### 1. CI Backend Startup & Health Checks — `.github/workflows/quality.yml`
Updated job `web` to run E2E tests against a fully isolated CI stack:
- **PostgreSQL 16 service**: `postgres:16-alpine` (`wrkconnect_ci`, `ci_user`, ephemeral CI password, port `5432`) with `pg_isready` health check.
- **Redis 7 service**: `redis:7-alpine` (port `6379`) with `redis-cli ping` health check.
- **Backend setup & migrations**: Python 3.12, `pip install -r backend/requirements.txt`, `alembic upgrade head`, `alembic current`.
- **FastAPI startup**: `uvicorn app.main:app --host 127.0.0.1 --port 8001` writing logs to `/tmp/ci-api.log`, gated on `GET http://127.0.0.1:8001/api/health?shallow=true` (`"status":"ok"`) and `GET http://127.0.0.1:8001/api/auth/config` (`200`).
- **Frontend preview startup**: `npm run build --workspace=@worker-connect/web`, then `npm run preview --workspace=@worker-connect/web -- --host 127.0.0.1 --port 5175 --strictPort` writing logs to `/tmp/ci-web.log`, gated on `http://127.0.0.1:5175/`.
- **Playwright execution**: `npx playwright test --workers=1` with `PW_REUSE_SERVER: "true"`, `API_PORT: "8001"`, and `VITE_API_PROXY_TARGET: http://127.0.0.1:8001`.
- **Diagnostics & cleanup**: prints `/tmp/ci-api.log` and `/tmp/ci-web.log` on failure, uploads `test-results/` + logs via `actions/upload-artifact@v4`, and stops background PIDs in `if: always()`.
- Existing `backend-tests`, `postgres-migration-check`, `security-scan`, and `docker-build-and-scan` (Trivy `v0.36.0`) jobs were preserved unchanged.

### 2. Playwright Reuse Flag — `playwright.config.js`
- Changed `reuseExistingServer: !process.env.CI` to `reuseExistingServer: !process.env.CI || process.env.PW_REUSE_SERVER === 'true'` so CI reuses the explicitly health-checked preview server instead of failing on port `5175` already being bound.

### 3. API Port Consistency — `.env.example` & `docker-compose.yml`
- `.env.example`: `API_PORT=8002` → `API_PORT=8001`.
- `docker-compose.yml`: `"${API_PORT:-8002}:8000"` → `"${API_PORT:-8001}:8000"`.
- Preserved internal container ports (`api:8000`, `mcp:8001`, `bow:8002`).

### 4. Real Application Bug Fix — `frontend/src/components/organisms/ProfileAddresses.tsx`
- Added `addressEditedDuringGeoRef` so if a user edits the street address field while `reverseGeocodeAddress()` is in flight, the async response **keeps the user's manually entered address** instead of overwriting it.

### 5. E2E Test Alignment — `e2e/app.spec.js`
No tests were removed and no assertions were weakened:
- Added `mockCustomerSession(page)` (using a one-time `sessionStorage` flag so subsequent sign-out / admin / worker login flows are never overwritten).
- Added default `**/api/agent/sessions**`, `**/api/categories`, and `**/api/profile/location` mocks in `test.beforeEach` (and `GET /api/bookings` mocks in the two chatbot tests that navigate to `/bookings`) so unmocked routes do not trigger `401` logout redirects.
- Applied `mockCustomerSession(page)` to the 15 customer/home/services/booking/theme/assistant tests that previously relied on removed Guest Mode (including `local provider samples` so it checks `/` and `/services` rather than passing vacuously on `/login`).
- Updated 5 legacy `**/api/ai/chat` route mocks to `**/api/agent/chat`.
- Updated `AI service search` mock from removed `**/api/ai/search` to `**/api/services?q=*`, verifying the query parameter, status summary, matching card, and exclusion of non-matching cards.
- Updated `development worker login` to verify both the `+91` country selector button and the `9999999992` input value, keeping the `+919999999992` POST payload assertion intact.
- Updated `customers can edit their profile` to mock Nominatim with a delayed response (`Gandhipuram, Coimbatore, Tamil Nadu 641001`) so the test deterministically verifies the `ProfileAddresses` fix preserves `1 Market Road, Coimbatore`.
- Updated `agency can manage services` to verify `YOUR LOCATION` before click and explicitly click `.live-location-bar` to trigger the denied geolocation state (`LOCATION ACCESS`) before running light and dark `axe-core` checks.
- Updated `Help opens redesigned Daily Utility Chatbot` to assert all 6 current `AGENT_CUSTOMER_QUICK_OPTIONS` buttons and exercise `Find a Service` + Tamil localization.

## Local Validation Results

| Check | Result |
| --- | --- |
| YAML & Compose validation (`.github/workflows/*.yml`, `docker-compose.yml`) | **PASS** (all 4 workflows + Compose valid; `api: ${API_PORT:-8001}:8000`, `mcp: 8001`, `bow: 8002`) |
| Frontend TypeScript check (`tsc --noEmit`) | **PASS** (exit `0`) |
| Frontend production build (`vite build`) | **PASS** (exit `0`, built in `3.51s`) |
| Backend `pytest` (`python -m pytest tests -q`) | **PASS** (`106 passed, 1 skipped, 8 warnings` in `68.06s`) |
| Alembic migration check (isolated SQLite) | **PASS** (upgraded cleanly to `0015_phase2_postgres_indexes (head)`) |
| Playwright E2E full suite (`desktop-chromium` + `mobile-chromium` + `axe-core`) | **PASS** (`106 passed, 2 skipped, 0 failed, 0 flaky` in `6.2m`) |

## Security & Safety Notes
- No `.env` files, passwords, API keys, or secrets were committed or modified.
- Local port `8001` and the live PostgreSQL `wrkconnect` database were left completely untouched (local E2E ran against an isolated temp SQLite database on `127.0.0.1:18001`).
- CI uses an isolated ephemeral PostgreSQL 16 database (`wrkconnect_ci`) and ephemeral Redis 7 service.
