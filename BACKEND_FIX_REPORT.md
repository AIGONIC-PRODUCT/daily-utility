# Backend Fix Report — Daily Utility

## Changes Applied

| File | Change | Reason |
| --- | --- | --- |
| `backend/requirements.txt` | `logfire[fastapi,httpx,sqlalchemy]>=6.2.0,<7.0` + `opentelemetry-api>=1.45.2,<2.0` | Fixes Logfire `4.9.0` / FastAPI `0.170+` crash & `CVE-2026-114603` / `CVE-2026-126360`; aligns with `bow/` & `mcp/` |
| `backend/pyproject.toml` | Matching `logfire[fastapi,httpx,sqlalchemy]>=6.2.0,<7.0` + `opentelemetry-api>=1.45.2,<2.0` | Keeps `pyproject.toml` and `requirements.txt` consistent |
| `backend/app/main.py` | Migrated `@app.on_event("startup")` / `@app.on_event("shutdown")` → `@asynccontextmanager async def lifespan(_app: FastAPI)` | Removes all FastAPI `on_event` deprecation warnings while preserving exact startup/shutdown sequence |
| `backend/tests/test_validation_and_location.py` | Isolated `sqlite:///:memory:` (`StaticPool`), `Base.metadata.create_all`, `_seed(db)`, `app.dependency_overrides[get_db]`, clean `tearDownClass` | Eliminates `sqlite3.OperationalError: no such table: users` on clean runners; prevents touching live DBs |

## Preserved Behavior
- `validate_production_security()`, `validate_service_auth_config()`, upload directory creation, `Base.metadata.create_all(bind=engine)`, `migrate_existing_schema()`, `_seed(db)`, `booking_sockets.start_pubsub()`, and `booking_sockets.stop_pubsub()` run in identical order.
- Logfire observability (`configure_logfire(app, engine)`), HTTPX, FastAPI, and SQLAlchemy instrumentation remain fully enabled.
- Production PostgreSQL schema, tables, records, Docker volumes, and API contracts are completely untouched.

## Isolated Verification Environment
- Python venv with: `fastapi 0.170.8`, `starlette 1.11.2`, `logfire 6.3.0`, `logfire-sdk 6.3.0`, `opentelemetry-api 1.46.2`, `opentelemetry-sdk 1.46.2`, `opentelemetry-instrumentation-fastapi 0.67b2`, `pillow 13.0.0`, `reportlab 4.5.1`, `SQLAlchemy 2.1.10`, `alembic 1.20.1`.
- *Note*: `backend/tests` final run results are recorded in the final response and verified on GitHub Actions.
