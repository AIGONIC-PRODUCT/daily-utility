# Daily Utility – Production Readiness Audit Report (Phase 1)

**Audit date:** 2026-12-29  
**Scope:** Read-only baseline inspection of frontend, backend, `bow/`, `mcp/`, PostgreSQL (`wrkconnect`), Docker Compose, security posture, observability, and CI/CD.  
**Changes to existing application code/DB in Phase 1:** None.

---

## 1. Executive Summary & Stack Clarification

> **Important stack mismatch vs. prompt brief:**  
> The repository is **not** Node.js / Express.js / Socket.IO. All Phases 2–10 must target the **actual** stack below rather than introducing a duplicate Node runtime:

| Layer | Actual Implementation | Location |
|---|---|---|
| Frontend Web | React 18.3.1, Vite 8.x, React Router 7, Tailwind CSS 3.4 + custom CSS, TanStack Query 5, Zustand 5, Zod 4, Lucide icons | [frontend/package.json](file:///c:/Users/JPAdmin/Downloads/daily-utility/frontend/package.json) |
| Mobile App | Capacitor 9.2 Android (`EdgeToEdge` enabled) | [capacitor.config.ts](file:///c:/Users/JPAdmin/Downloads/daily-utility/capacitor.config.ts), `android/` |
| Backend API | **Python 3.12 + FastAPI + Uvicorn + SQLAlchemy 2.0 + Alembic + psycopg3** (147 route decorators across 11 router modules) | [backend/requirements.txt](file:///c:/Users/JPAdmin/Downloads/daily-utility/backend/requirements.txt), `backend/app/endpoint/v1/` |
| Realtime | **FastAPI native WebSockets** (`BookingSocketHub` in-memory dict, not Socket.IO) | [backend/app/realtime.py](file:///c:/Users/JPAdmin/Downloads/daily-utility/backend/app/realtime.py) |
| AI Orchestrator | **BOW** — FastAPI + LangGraph + Gemini + Logfire (`bow:8002` internal) | `bow/` |
| Tool Server | **MCP** — FastMCP stateless HTTP (`mcp:8001/mcp` internal) | `mcp/` |
| Database | PostgreSQL 16.16 (`wrkconnect`, user `worker_connect`, external container `daily_utility_web-db-1`) | `docker-compose.yml` (`db_net`) |
| Caching (ready, inactive) | `redis>=5.0,<7.0` installed; optional read-through `conversation_cache.py` falls back to PostgreSQL | [conversation_cache.py](file:///c:/Users/JPAdmin/Downloads/daily-utility/backend/app/services/conversation_cache.py) |
| CI/CD | GitHub Actions (`quality.yml`, `android-release.yml`) | `.github/workflows/` |

**Overall Readiness Verdict:** **Development / Early Staging** — solid core business logic, modular FastAPI routers, non-destructive migrations, and clean multi-service Compose wiring, but missing production hardening (tracked keystore files, security headers, distributed rate limiting, Redis runtime, S3 storage, multi-worker/multi-replica realtime pub/sub, centralized monitoring, automated backups, and staging/prod CI/CD).

---

## 2. Live Infrastructure & Container Snapshot

Captured read-only during audit:

| Container | Status at Audit | Ports / Notes |
|---|---|---|
| `daily_utility_web-db-1` | **Up (healthy)** | `0.0.0.0:5432->5432/tcp` — `0.01% CPU`, `37.74 MiB / 7.687 GiB` RAM (external shared DB) |
| `daily-utility-api-1` | Exited (`137`) ~21 min prior | Host `8002->8000` when running |
| `daily-utility-web-1` | Exited (`0`) ~22 min prior | Host `8081->80` when running |
| `daily-utility-mcp-1` | Exited (`0`) ~21 min prior | Internal `8001/tcp` |
| `daily-utility-bow-1` | Exited (`0`) ~21 min prior | Internal `8002/tcp` |

**Host notes:**
- Other unrelated projects run/exist on the same Docker host (`daily_utility_web-api-1` on `8000`, `daily_utility_fully_fixed-api-1` on `8001`, `daily_utility_fully_fixed-web-1` on `8080`, `daily_utility-db-1` on `5433`, plus restarting `daily_utility-api-1`). Never stop/prune them.
- `docker-compose.yml` defines no resource limits (`mem_limit`, `cpus`), no log rotation (`logging: max-size/max-file`), no Redis service, and no production Compose override (`docker-compose.prod.yml`).

---

## 3. Database Baseline (PostgreSQL 16.16 — Read-Only)

- **Version:** `PostgreSQL 16.16 on x86_64-pc-linux-musl`
- **Alembic revision:** `0014_conversation_booking_link` (17 migration files in `backend/migrations/versions/`, including two parallel `0002_*`, `0003_*`, `0004_*` branches merged by `0011_merge_heads_and_sync_schema.py`)
- **Total public tables:** `47`
- **Row counts (key tables):**
  - `users`: `3` (`+919999999999` agency, `+919999999991` customer, `+919999999992` worker)
  - `services`: `6`, `service_categories`: `6`, `worker_profiles`: `1`
  - `bookings`: `0`, `payment_orders`: `0`, `invoices`: `0`
  - `conversation_session`: `2`, `message`: `7`, `otp_codes`: `14`
- **Server tuning & extensions:**
  - `max_connections = 100`, `shared_buffers = 128MB`, `work_mem = 4MB`, `effective_cache_size = 4GB` (default Alpine image settings)
  - Installed extensions: **`plpgsql` only** (`pg_stat_statements` is **not** installed)
- **Indexes & pooling gaps:**
  - `76` index/unique declarations exist in `backend/app/models.py`.
  - **9 tables have only 1 index (PK only):** `agency_branches`, `agent_user_memories`, `alembic_version`, `booking_locations`, `checkpoint_migrations`, `payment_webhook_events`, `platform_settings`, `promotional_campaigns`, `worker_profile_locations`.
  - [session.py](file:///c:/Users/JPAdmin/Downloads/daily-utility/backend/app/db/session.py) creates SQLAlchemy engine with default pool (`pool_size=5`, `max_overflow=10`, no `pool_recycle`, no `pool_timeout`, no PostgreSQL `statement_timeout`).
  - No PgBouncer, no automated scheduled `pg_dump` / WAL archiving / PITR scripts.
  - Note: Startup runs **both** `scripts/safe_migrate.py` (Alembic) AND `Base.metadata.create_all()` + `migrate_existing_schema()` in `main.py` — dual schema evolution should be consolidated around Alembic only for production predictability.

---

## 4. Security Audit Findings

### Critical / High
1. **Tracked signing secrets in Git:** `git ls-files` reports **`keystore.txt`** and **`release-keystore.jks`** tracked in version control. These must be rotated and removed from Git tracking/history (never touched in Phase 1).
2. **Previously exposed `SERVICE_AUTH_SECRET`:** Was previously present in `mcp/.env.example` (already replaced with a placeholder). Rotate if ever pushed to a remote.
3. **No distributed/global rate limiting:** Only per-mobile OTP resend cooldown (`45s`) and `5 requests / 15 min` DB count exist on `/api/auth/otp/send`. No IP/user rate limiting exists for login, OTP verify, registration, search, chat, uploads, or admin endpoints.
4. **Missing HTTP security headers:** Neither FastAPI (`main.py`) nor Nginx (`frontend/nginx.conf`) sets `Strict-Transport-Security`, `X-Content-Type-Options`, `X-Frame-Options` / `Content-Security-Policy`, `Referrer-Policy`, or `Permissions-Policy`.
5. **Raw exception logging:** [main.py](file:///c:/Users/JPAdmin/Downloads/daily-utility/backend/app/main.py) `unhandled_exception_handler` prints `f"[Daily Utility API Error] {type(exc).__name__}: {exc}"` without scrubbing PII/tokens/SQL parameters.
6. **Hardcoded default credentials in config/Compose fallbacks:** `config.py` and `docker-compose.yml` keep default dev values (`change-this-development-secret-before-deployment`, `ChangeMe123!`, `CustomerTest123!`, `WorkerTest123!`). Production must refuse all dev defaults (currently only `JWT_SECRET` and `SERVICE_AUTH_SECRET` are validated in `main.py`).

### Medium
7. **JWT lifecycle:** Access tokens last `24h` (`jwt_access_token_expire_minutes = 1440`) with no refresh-token rotation or server-side revocation list (logout only clears the cookie).
8. **Cookie `secure` flag:** Set only when `APP_ENV == "production"`; staging/HTTPS environments should also enforce `Secure`.
9. **Nginx missing `client_max_body_size` & request limits:** Default Nginx limit is `1m` (may reject valid 5 MB worker document uploads through the web proxy!).
10. **No dependency or container vulnerability scanning** in CI (`pip-audit`, `npm audit`, Trivy).
11. **Single local disk for uploads:** `UPLOAD_DIR=/app/uploads` (Docker named volume `worker_connect_uploads`) cannot be shared safely across multiple backend replicas and lacks S3-compatible signed URLs.

### Positive Controls Already Present
- `.env` is ignored via `**/.env` in `.gitignore`.
- Real credentials/OTPs are excluded from API responses and logs.
- Fixed test OTP (`TEST_OTP` / `TEST_OTP_NUMBERS`) is strictly gated to `APP_ENV in {development, test}` and exact normalized E.164 matches.
- `validate_production_security()` and `validate_service_auth_config()` block missing/weak `JWT_SECRET` and `SERVICE_AUTH_SECRET` at startup.
- Upload magic-byte validation (`PDF`, `JPG`, `PNG`, `WebP`) and `5 MB` cap exist in `shared.py`.
- Destructive auto-`DROP TABLE` (`obsolete_tables`) was already removed from `session.py`.

---

## 5. Performance, Scalability & Asset Findings

1. **Single Uvicorn worker:** [backend/Dockerfile](file:///c:/Users/JPAdmin/Downloads/daily-utility/backend/Dockerfile) runs `uvicorn app.main:app --host 0.0.0.0 --port 8000` (1 process, no graceful shutdown timeout tuning).
2. **In-memory WebSocket hub:** [realtime.py](file:///c:/Users/JPAdmin/Downloads/daily-utility/backend/app/realtime.py) stores sockets in a process-local `defaultdict(set)`. Scaling to ≥2 API replicas requires **Redis Pub/Sub** fan-out (replacing the Node Socket.IO adapter pattern).
3. **No background job queue:** SMS OTP delivery, notifications, invoice PDF generation (ReportLab), payment webhooks, and scheduled jobs run inline on request workers. (Python equivalent of BullMQ: **ARQ** or **Celery** on Redis.)
4. **No Redis service running:** `REDIS_URL` is unset; `conversation_cache.py` falls back to PostgreSQL on every read. Service catalog/categories and OTP/session state are not cached yet.
5. **Unoptimized static assets & Nginx config:**
   - Top frontend dist assets (`frontend/dist/assets/`):
     - `carpentry-*.jpg`: **576.1 KB**
     - `washing-machine-*.jpg`: **569.1 KB**
     - `electrical-repair-*.jpg`: **543.7 KB**
     - `kitchen-cleaning-*.jpg`: **542.4 KB**
     - `ac-repair-*.jpg`: **538.8 KB**
     - `painting-*.jpg`: **485.7 KB**
     - `index-*.js`: **499.5 KB** (main bundle — near 500 KB warning threshold)
     - `AgencyAdminWorkspace-*.js`: **373.6 KB**
     - `react-vendor-*.js`: **167.7 KB**
     - `index-*.css`: **151.4 KB**
   - [frontend/nginx.conf](file:///c:/Users/JPAdmin/Downloads/daily-utility/frontend/nginx.conf) has **no `gzip`/`brotli`**, **no `Cache-Control` / `expires`** for hashed `/assets/`, and **no security headers**.
6. **Observability gaps:** No Sentry SDK, no Prometheus `/metrics` endpoint, no Grafana dashboard, no structured JSON logging, and no alerting. (`bow/` and `mcp/` already wire Logfire when `LOGFIRE_TOKEN` is set; `backend/` does not.)
7. **Deprecated FastAPI hook:** `backend/app/main.py` uses `@app.on_event("startup")` instead of `lifespan`.

---

## 6. CI/CD Audit

| Workflow | Current Coverage | Gaps |
|---|---|---|
| [quality.yml](file:///c:/Users/JPAdmin/Downloads/daily-utility/.github/workflows/quality.yml) | Runs on PR/dispatch/weekly cron: Playwright E2E (`web`) + `compileall` & `pytest` (`backend-tests`) | Missing PostgreSQL service integration test, Alembic migration check, `pip-audit`/`npm audit`, Docker build + Trivy scan, frontend lint/typecheck standalone job |
| [android-release.yml](file:///c:/Users/JPAdmin/Downloads/daily-utility/.github/workflows/android-release.yml) | Builds/signs APK & AAB, generates `version.json`, publishes GitHub Release; hardened `VITE_API_URL` check | Requires repo Variable/Secret `VITE_API_URL` + signing secrets (`ANDROID_KEYSTORE_*`) in GitHub Settings |
| Deployment workflows | **None** | Missing staging & production deploy, smoke/health checks, and rollback workflows |

---

## 7. Phased Implementation Checklist (Adapted to Actual FastAPI Stack)

- [x] **Phase 1 — Audit & Baseline** *(completed; awaiting approval)*
- [x] **Phase 2 — PostgreSQL Optimization** *(completed 2026-12-29; awaiting approval for Phase 3)*
  - Add missing FK/query indexes via additive Alembic migration (no destructive DDL)
  - Tune SQLAlchemy pool (`pool_size`, `max_overflow`, `pool_recycle`, `pool_timeout`, `statement_timeout`)
  - Optional PgBouncer service in production Compose + enable `pg_stat_statements`
  - Consolidate startup schema checks around Alembic; automated `pg_dump` backup script & PITR guide
- [x] **Phase 3 — Redis Integration** *(completed 2026-12-29; awaiting approval for Phase 4)*
  - Add internal-only `redis:7-alpine` service with persistence, password/ACL, healthcheck (no host port exposure)
  - Wire `REDIS_URL` into `api` (and optional `bow`)
  - Add cache-aside helpers for service categories/catalog & active configs with TTL, invalidation on admin edits, and silent PG fallback
  - Add Redis status to `/api/health`
- [x] **Phase 4 — Rate Limiting & API Security** *(completed 2026-12-29; awaiting approval for Phase 5)*
  - Redis-backed distributed rate limiting middleware (IP + user + OTP/login/upload tiers, generous limits for booking flows)
  - Security headers middleware in FastAPI & Nginx (`HSTS`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, CSP)
  - Structured safe exception handler (no raw secret/PII leakage)
  - Production startup check blocking default dev passwords/secrets & enforcing `Secure` cookies on HTTPS
  - Short-lived access tokens + optional refresh-token rotation
- [x] **Phase 5 — Background Job Queue (Python / Redis)** *(completed 2026-12-29; awaiting approval for Phase 6)*
  - Use **ARQ** or **Celery** (Python equivalent of BullMQ) backed by Redis
  - Offload SMS OTP retries, notifications, invoice PDF generation, non-transactional payment webhook follow-ups, and scheduled reminders with idempotency keys, retries, and dead-letter tracking
  - Keep booking creation and payment confirmation strictly synchronous inside DB transactions
- [x] **Phase 6 — CDN & File Storage** *(completed 2026-12-29; awaiting approval for Phase 7)*
  - Convert large 485–576 KB service JPGs to optimized WebP/AVIF
  - Add `gzip`, immutable `Cache-Control` for hashed `/assets/`, and `client_max_body_size 10m` in `frontend/nginx.conf`
  - Add S3-compatible object storage adapter (`boto3` / Cloudflare R2 / MinIO) with signed URLs for private worker documents while preserving existing `/api/workers/{id}/avatar` URLs and local fallback
- [x] **Phase 7 — Load Balancing & Horizontal Scalability** *(completed 2026-12-29; awaiting approval for Phase 8)*
  - Add `docker-compose.prod.yml` with Nginx upstream load balancer, resource limits, log rotation, and graceful shutdown (`--timeout-graceful-shutdown`)
  - Upgrade `BookingSocketHub` (`backend/app/realtime.py`) with **Redis Pub/Sub** fan-out so WebSockets work across multiple API replicas
  - Configure Nginx WebSocket upgrade + health probes
- [x] **Phase 8 — Monitoring & Logging** *(completed 2026-12-29; awaiting approval for Phase 9)*
  - Structured JSON logging with request ID correlation and PII/token redaction
  - Optional Sentry SDK (`SENTRY_DSN`), Prometheus `/metrics` (`prometheus-fastapi-instrumentator`), Grafana dashboards, Postgres/Redis exporters, and alert rules
- [x] **Phase 9 — CI/CD & Deployment** *(completed 2026-12-29; awaiting approval for Phase 10)*
  - Enhance `quality.yml` with Postgres service, Alembic upgrade check, Docker build, `pip-audit`/`npm audit`, and Trivy scan
  - Add staging & production deployment workflows with health verification and rollback docs (preserving `android-release.yml`)
- [x] **Phase 10 — Load Testing & Final Reports** *(completed 2026-12-29; k6 500/1000 VU staging runs pending external host)*
  - k6 scripts for 100 / 500 / 1,000 concurrent users (auth, service search, booking concurrency, WebSockets, Redis outage)
  - Deliver `LOAD_TEST_REPORT.md`, `SECURITY_AUDIT_REPORT.md`, `PRODUCTION_DEPLOYMENT_GUIDE.md`, and `DISASTER_RECOVERY_GUIDE.md`

---

## 8. Key Decisions Needed Before Phase 2

1. Confirm implementing Phases 2–10 for the **actual Python/FastAPI stack** (e.g., ARQ/Celery instead of BullMQ, Redis Pub/Sub instead of Socket.IO adapter, FastAPI middleware instead of Helmet).
2. Confirm whether `daily-utility-api-1`, `web-1`, `mcp-1`, and `bow-1` should remain stopped for now or be brought back up before Phase 2 live verification.
3. Confirm whether you want `keystore.txt` and `release-keystore.jks` untrack/rotation handled during Phase 4 (Security) — no files or Git history will be touched without your explicit approval.
