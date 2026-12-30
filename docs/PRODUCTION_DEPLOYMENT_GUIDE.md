# Daily Utility – Production Deployment Guide

## 1. Prerequisites

- Linux server (Ubuntu 22.04/24.04 recommended, 4+ GB RAM, 2+ vCPU) with Docker Engine + Compose v2
- Public domain with TLS termination (Cloudflare Proxy **Full Strict** or Caddy/Nginx TLS)
- External/managed PostgreSQL 16 (with PITR enabled) or dedicated Postgres volume
- Production credentials for: `JWT_SECRET`, `SERVICE_AUTH_SECRET`, `ADMIN_PASSWORD`, `POSTGRES_PASSWORD`, `GEMINI_API_KEY`, Twilio SMS, Razorpay Live keys, optional `S3_*` (R2/S3), optional `SENTRY_DSN`

## 2. Environment Setup

Copy [.env.example](file:///c:/Users/JPAdmin/Downloads/daily-utility/.env.example) to `.env` (never commit `.env`):

```bash
cp .env.example .env
chmod 600 .env
```

Required production values:
- `APP_ENV=production`
- `OTP_DEV_MODE=false` *(and leave `TEST_OTP=` and `TEST_OTP_NUMBERS=` blank!)*
- `SEED_TEST_ACCOUNTS=false`
- `JWT_SECRET` (>= 32 random bytes)
- `SERVICE_AUTH_SECRET` (>= 32 random bytes, identical across `api`, `bow`, `mcp`)
- `ADMIN_PASSWORD` (strong unique password, not `ChangeMe123!`)
- `POSTGRES_DB=wrkconnect`, `POSTGRES_USER=worker_connect`, `POSTGRES_PASSWORD=<strong-password>`, `POSTGRES_HOST=<host>`, `POSTGRES_PORT=5432`
- `REDIS_URL=redis://redis:6379/0` *(add password/ACL on multi-tenant hosts)*
- `BOW_URL=http://bow:8002`
- `CORS_ORIGINS=https://<your-frontend-domain>`
- `VITE_API_URL=https://<your-api-domain>/api` *(for Web & Android APK builds)*
- `METRICS_TOKEN=<random-token>` (if `/metrics` is reachable outside the private Docker network)

## 3. Deploy Production Stack

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up --build -d
docker compose -f docker-compose.yml -f docker-compose.prod.yml ps
```

Verify health:
```bash
curl -fsS http://127.0.0.1:8082/api/health
```
Expected: `"status": "ok"`, `"database": "connected"`, `"redis": {"reachable": true}`, `"bow": {"reachable": true}`.

## 4. Optional Monitoring Stack (Prometheus + Grafana)

Add `GRAFANA_ADMIN_PASSWORD` and `POSTGRES_EXPORTER_DSN` to `.env`, then:
```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.monitoring.yml up -d
```
Access Grafana via SSH tunnel only (`127.0.0.1:3001`) and import [grafana-dashboard.json](file:///c:/Users/JPAdmin/Downloads/daily-utility/infra/monitoring/grafana-dashboard.json).

## 5. PgBouncer (High Concurrency)

When scaling `api` beyond 3–4 replicas or approaching `max_connections`:
1. Configure `infra/pgbouncer/pgbouncer.ini` from [pgbouncer.ini.example](file:///c:/Users/JPAdmin/Downloads/daily-utility/infra/pgbouncer/pgbouncer.ini.example).
2. Set `DB_USE_NULL_POOL=true` for API runtime traffic routed through port `6432`.
3. Keep Alembic migrations connected directly to PostgreSQL port `5432`.

## 6. Android APK / AAB Release

In GitHub → `MahaaDanesh/Daily_Utility` → `Settings` → `Secrets and variables` → `Actions`:
- **Repository Variable (or Secret):** `VITE_API_URL=https://<your-production-backend-domain>/api`
- **Repository Secrets:** `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, `ANDROID_KEY_PASSWORD`

Run **Actions → Android Release & Update Pipeline** (`workflow_dispatch` or tag push `v*`).

## 7. Rollback Procedure

```bash
git checkout <PREV_SHA>
docker compose -f docker-compose.yml -f docker-compose.prod.yml up --build -d
curl -fsS http://127.0.0.1:8082/api/health
```
See [DISASTER_RECOVERY_GUIDE.md](file:///c:/Users/JPAdmin/Downloads/daily-utility/DISASTER_RECOVERY_GUIDE.md) for database restore drills and PITR recovery.
