# Daily Utility – Security Audit Report (Phase 10)

**Date:** 2026-12-29

## 1. Implemented & Verified Controls

| Area | Control Implemented | Location |
|---|---|---|
| Secrets Management | `.env` excluded by `.gitignore` (`**/.env`); `.env.example` / `backend/.env.example` / `mcp/.env.example` use placeholders only; real `SERVICE_AUTH_SECRET` removed from `mcp/.env.example` | `.gitignore`, `.env.example`, `mcp/.env.example` |
| Startup Validation | Blocks missing/weak `JWT_SECRET`, default `ADMIN_PASSWORD`, and missing/weak `SERVICE_AUTH_SECRET` in production (never logs values) | `backend/app/main.py` |
| Auth & OTP | Strict E.164 normalization (`phone.py`); fixed `TEST_OTP` restricted strictly to `APP_ENV in {development, test}` and exact allowlisted E.164 numbers (`TEST_OTP_NUMBERS`); replay & attempt limits enforced; Guest Mode removed | `backend/app/core/phone.py`, `backend/app/core/config.py`, `backend/app/endpoint/v1/auth/router.py` |
| Service-to-Service | Delegated MCP & BOW JWT verification requires `SERVICE_AUTH_SECRET` (`X-Service-Token`); fails closed when missing | `backend/app/core/security.py`, `bow/features/auth/tokens.py`, `mcp/features/auth/security.py` |
| Rate Limiting | Redis-backed fixed-window rate limiting (hashed IP/token keys) with bounded in-memory fallback (`otp_send=15/m`, `auth=20/m`, `chat=30/m`, `api=240/m`), `Retry-After` headers | `backend/app/core/security_rate_limit.py` |
| HTTP Security Headers | `X-Content-Type-Options: nosniff`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, CSP on `/api/*`, HSTS on `production`/`staging`, `server_tokens off` in Nginx | `backend/app/core/security_middleware.py`, `frontend/nginx.conf`, `infra/nginx/lb.conf` |
| Cookies & Payloads | `HttpOnly`, `SameSite=Lax`, `Secure` in `production` & `staging`; `10 MB` request body guard (`413`); magic-byte file upload validation (`5 MB` max) | `backend/app/endpoint/v1/shared.py`, `frontend/nginx.conf` |
| Network Isolation | PostgreSQL (`daily_utility_web-db-1`), Redis (`6379/tcp`), `mcp` (`8001/tcp`), `bow` (`8002/tcp`), and `worker` are internal only in production Compose | `docker-compose.yml`, `docker-compose.prod.yml` |
| Logging & Privacy | Scrubbed `unhandled_exception_handler`, PII-free JSON access logs, slow-query logger omits bound parameters, Sentry `send_default_pii=False`, optional Bearer `METRICS_TOKEN` | `backend/app/core/observability.py`, `backend/app/db/session.py` |
| DB Safety | Removed destructive auto-`DROP TABLE` (`obsolete_tables`); non-destructive `safe_migrate.py`; additive Alembic migrations `0013`–`0015` | `backend/app/db/session.py`, `backend/scripts/safe_migrate.py` |

## 2. Open Manual Security Actions Required

1. **CRITICAL — Rotate & untrack Android signing files:** `keystore.txt` and `release-keystore.jks` are tracked in Git history. Generate a new upload keystore, update GitHub Secrets (`ANDROID_KEYSTORE_*`), and untrack the old files (`git rm --cached keystore.txt release-keystore.jks`).
2. **HIGH — Rotate previously shared secrets before public launch:**
   - Rotate the PostgreSQL password previously pasted in chat.
   - Rotate `SERVICE_AUTH_SECRET` if `mcp/.env.example` was ever pushed to a remote repository.
   - Replace default `JWT_SECRET` and `ADMIN_PASSWORD` with strong random values (>= 32 bytes).
3. **MEDIUM — Enable Redis authentication in production:** Add `--requirepass` / ACL user to `redis` and set `REDIS_URL=redis://:<URL_ENCODED_PASSWORD>@redis:6379/0` in production `.env`.
4. **MEDIUM — Configure GitHub Actions Secrets/Variables:** Set repository-level `VITE_API_URL` (`https://<prod-domain>/api`), `ANDROID_KEYSTORE_*`, and `staging`/`production` environment deployment secrets.
5. **LOW — Migrate deprecated `@app.on_event` hooks** in `backend/app/main.py` to FastAPI `lifespan`.
