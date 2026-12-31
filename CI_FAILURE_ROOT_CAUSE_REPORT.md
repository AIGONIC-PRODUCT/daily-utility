# CI Failure Root Cause Report — `Quality checks` Run #35 (`690bf39`)

- **Repository**: `https://github.com/AIGONIC-PRODUCT/daily-utility`
- **Failed run**: [Quality checks #35 (`52741276812`)](https://github.com/AIGONIC-PRODUCT/daily-utility/actions/runs/52741276812) — commit `690bf39` (`updated code`)
- **Job status in Run #35**:
  - `web`: **failure** (`FastAPI backend exited unexpectedly during startup.`)
  - `backend-tests`: **failure**
  - `security-scan`: **failure**
  - `postgres-migration-check`: **success**
  - `docker-build-and-scan`: **success**

## Confirmed Root Causes

### 1. Logfire 4.x vs FastAPI 0.168+ / 0.170+ Incompatibility
- **Original errors**:
  - `AttributeError: 'NoneType' object has no attribute 'app'` inside `logfire/_internal/integrations/fastapi.py`
  - `coroutine 'solve_dependencies' was never awaited`
  - `web` job crash: `FastAPI backend exited unexpectedly during startup.`
  - 4 failing `with TestClient(app)` tests:
    - `test_live_location_sharing_updates_stops_and_guards`
    - `test_catalog_search_and_legacy_ai_endpoints_removed`
    - `test_customer_login_cookie_and_bearer_bookings_auth`
    - `test_worker_live_location_sharing_calculates_distance_and_stops_on_completion`
- **Root cause**: Commit `690bf39` added `logfire[fastapi,httpx,sqlalchemy]>=3.0,<5.0` to `backend/requirements.txt` and `backend/pyproject.toml`. That upper bound capped Logfire at **`4.9.0`** (whereas `bow/` and `mcp/` already specify `>=6.2.0`). Logfire `4.9.0`'s FastAPI instrumentation is incompatible with FastAPI `0.168+` / `0.170+`'s updated `solve_dependencies` / lifespan execution.
- **Fix**: Upgraded `logfire[fastapi,httpx,sqlalchemy]>=6.2.0,<7.0` (resolving `6.3.0`) and pinned `opentelemetry-api>=1.45.2,<2.0` (resolving `1.46.2`) in both `backend/requirements.txt` and `backend/pyproject.toml`.

### 2. SQLite Test Schema Not Initialized on Clean Runners
- **Original error**: `sqlite3.OperationalError: no such table: users` in `test_persistent_user_location_lifecycle` (`backend/tests/test_validation_and_location.py`).
- **Root cause**: `ValidationAndLocationTests.setUpClass` created `TestClient(app)` without entering it as a context manager (`with TestClient(app):`) and without creating/overriding an isolated test database. On clean CI runners with no pre-existing `backend/worker_connect_dev.db`, FastAPI lifespan never ran and tables did not exist.
- **Fix**: Configured an isolated in-memory SQLite engine (`StaticPool`), called `Base.metadata.create_all`, seeded fixtures via `_seed(db)`, overrode `get_db`, and cleaned up overrides/engine in `tearDownClass`.

### 3. Security Scan (`pip-audit`) Findings
- **`opentelemetry-api 1.44.0`** (`CVE-2026-114603`, `CVE-2026-126360`): Caused by Logfire `4.9.0` constraining OpenTelemetry below `1.45`. **Fixed** by upgrading to `logfire>=6.2.0,<7.0` and `opentelemetry-api>=1.45.2,<2.0` (resolving **`1.46.2`**).
- **`pillow 13.0.0`** (`CVE-2026-137940`): Transitive dependency of `reportlab`. **No patched release exists upstream yet** — verified against both PyPI (`['12.0.0'..'13.0.0']`) and `python-pillow/Pillow` Git tags (latest is `13.0.0`; `13.1.0` is unpublished). Not suppressed in CI per policy.
- **`npm audit --omit=dev --audit-level=high`**: **0 high / 0 critical** (1 low, 3 moderate) — passes cleanly.

### 4. Deprecated FastAPI Startup/Shutdown Hooks
- **Original warnings**: 4 `DeprecationWarning` messages for `@app.on_event("startup")` and `@app.on_event("shutdown")` in `backend/app/main.py`.
- **Fix**: Migrated both handlers to an `@asynccontextmanager async def lifespan(_app: FastAPI):` handler preserving every startup and shutdown step in exact order.
