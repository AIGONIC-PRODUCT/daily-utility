# Daily Utility – Technology Verification Report

**Audit Date:** 2026-12-29 | **Mode:** Read-only verification

---

## 1. Redis (`redis:7-alpine`)
- **Implementation:** `docker-compose.yml` (`redis_data` AOF volume, `maxmemory 256mb`, `allkeys-lru`), `backend/app/services/redis_cache.py`, `conversation_cache.py`.
- **Test Performed:** `redis-cli PING`, `INFO memory`, `INFO stats`, `--scan --pattern "du:*"`, `TTL du:catalog:categories`, `PUBSUB NUMSUB du:ws:booking_events`, `ZCARD arq:queue`, `LLEN du:jobs:dead_letter`.
- **Actual Result:** `PONG`; `used_memory_human: 1.61M / 256.00M`; `keyspace_hits: 402`, `keyspace_misses: 3911`; `du:catalog:categories` TTL = `-2` (confirmed TTL expiration); `du:rl:api:ip:be8f4ee589cdaec6` present; `du:ws:booking_events` = `1` subscriber; `arq:queue` = `0`, `dead_letter` = `0`. Fallback during Redis outage verified by `test_phase3_redis_cache.py`.
- **Status:** **PASS** (core cache/PubSub) | **NOT IMPLEMENTED** (`requirepass`/ACL auth).
- **Issue / Recommendation (High):** Redis accepts unauthenticated connections on the internal Docker network. Enable `--requirepass` / ACLs before production.

## 2. Background Job Queue (ARQ — Python Equivalent of BullMQ)
- **Implementation:** `backend/app/jobs/` (`queue.py`, `tasks.py`, `worker.py`), `daily-utility-worker-1`.
- **Test Performed:** Checked running container & `docker logs daily-utility-worker-1 --tail 15`, `ZCARD arq:queue`, `LLEN du:jobs:dead_letter`, pytest results (`test_phase5_background_jobs.py`), prior smoke test (`cleanup_expired_otp_records_job` completed in `0.16s`).
- **Actual Result:** Worker running cleanly (`Up 9 minutes`, connected to Redis 7.4.12, 6 registered functions including daily cron). **No Docker `healthcheck`** defined on `worker`.
- **Status:** **PARTIAL** | **Priority:** Medium.
- **Issue / Recommendation:** Add a Docker `healthcheck` (e.g., checking Redis ping + worker heartbeat) and wire non-blocking job enqueue hooks in booking/invoice routes.

## 3. Realtime Messaging (FastAPI WebSockets + Redis Pub/Sub — Socket.IO Equivalent)
- **Implementation:** `backend/app/realtime.py` (`BookingSocketHub` with Redis Pub/Sub channel `du:ws:booking_events`).
- **Test Performed:** `redis-cli PUBSUB NUMSUB du:ws:booking_events` and `test_phase7_realtime_scaling.py` (echo dedup, public payload sanitization).
- **Actual Result:** `1` live subscriber confirmed on `du:ws:booking_events`. Cross-replica live browser WS test not executed because local Compose runs 1 API replica.
- **Status:** **PARTIAL** | **Priority:** Medium.
- **Recommendation:** Run live 2-replica WebSocket delivery test on staging with `docker-compose.prod.yml`.

## 4. CDN & Static Asset Delivery (Nginx / Cloudflare)
- **Implementation:** `frontend/nginx.conf` (`gzip`, 1y `immutable` `/assets/`, `no-cache` `index.html`, `client_max_body_size 10m`). Service JPGs compressed (`3,255.9 KB → 459.2 KB`).
- **Test Performed:** `curl.exe -sI` on `http://localhost:8081/` and `/assets/index-*.js` with `Accept-Encoding: gzip`.
- **Actual Result:** `/` → `200`, `Cache-Control: no-cache, must-revalidate`; `/assets/index-*.js` → `200`, `Content-Encoding: gzip`, `Cache-Control: public, max-age=31536000, immutable`. No HTTPS or Cloudflare edge exists locally.
- **Status:** **PASS** (local Nginx static delivery) | **NOT TESTED** (Cloudflare CDN / edge HIT/MISS / HTTPS).
- **Recommendation (High):** Terminate TLS via Cloudflare Full Strict and verify `CF-Cache-Status: HIT` on `/assets/*`.

## 5. Load Balancing (`docker-compose.prod.yml`, `infra/nginx/lb.conf`)
- **Implementation:** Nginx reverse proxy overlay scaling `api` to `replicas: 2` with `proxy_next_upstream`.
- **Test Performed:** Verified Compose overlay syntax previously; checked live running containers.
- **Actual Result:** Only single `daily-utility-api-1` replica is running in local dev (`docker-compose.yml`). Failed-instance failover not exercised live.
- **Status:** **PARTIAL** | **Priority:** Medium.

## 6. Rate Limiting
- **Implementation:** `backend/app/core/security_rate_limit.py` (Redis fixed-window + bounded in-memory fallback).
- **Test Performed:** Inspected live headers on `GET http://localhost:8002/api/auth/config`, checked Redis key `du:rl:api:ip:be8f4ee589cdaec6`, verified `429` + `Retry-After` in `test_phase4_security.py`.
- **Actual Result:** `x-ratelimit-limit: 240`, `x-ratelimit-remaining: 239`, hashed key persisted in Redis. Distributed multi-replica enforcement not live-tested.
- **Status:** **PASS** (single-instance live + unit-tested fallback).

## 7. Monitoring & Observability
- **Implementation:** `backend/app/core/observability.py` (JSON access logs, `X-Request-ID`, `/metrics`, optional Sentry), `docker-compose.monitoring.yml` (Prometheus, Grafana, exporters).
- **Test Performed:** Live `GET http://localhost:8002/metrics`, checked `X-Request-ID` header, verified `SENTRY_DSN` unset in `.env`, checked running containers.
- **Actual Result:** `/metrics` emits real counters/histograms (`daily_utility_http_requests_total`, `daily_utility_http_request_duration_ms_bucket`). `X-Request-ID: 3d7ac443e0734379` returned. Prometheus/Grafana containers are not running; `SENTRY_DSN` is unset. **Also observed:** `daily_utility_http_requests_total{method="GET",path="/health",status="404"} 2`.
- **Status:** **PASS** (`/metrics` + JSON logging) | **PARTIAL** (Prometheus/Grafana stack) | **NOT TESTED** (Sentry).

## 8. BOW Agent & MCP Server
- **Implementation:** `bow/` (`FastAPI` + LangGraph + Gemini), `mcp/` (`FastMCP` stateless HTTP).
- **Test Performed:** `/api/health` + `docker ps` + `.env` presence check.
- **Actual Result:** Both containers `healthy`; `bow.reachable: true` (`checkpointer: postgres`). `GEMINI_API_KEY` / `AI_API_KEY` are unset, so LLM replies fall back to degraded MCP-backed catalog responses.
- **Status:** **PARTIAL** | **Priority:** High (set `GEMINI_API_KEY` for full AI chat).

## 9. CI/CD (GitHub Actions)
- **Implementation:** `.github/workflows/quality.yml`, `android-release.yml`, `deploy-staging.yml`, `deploy-production.yml`.
- **Test Performed:** YAML syntax validation, Bash edge-case tests on `android-release.yml` (8/8 passed).
- **Actual Result:** None of the updated workflows have been executed on GitHub Actions yet; repo variable `VITE_API_URL`, signing secrets, and `staging`/`production` environment secrets are pending manual configuration.
- **Status:** **PARTIAL** | **Priority:** High.

## 10. Business Workflows Verification Status
- **Read-only verified (no data mutated):** `/api/categories`, `/api/services`, `/api/auth/config`, `/api/auth/me`, `/api/addresses`, `/api/notifications`, `/api/health` all observed returning `200 OK` in `/metrics`.
- **Unit-tested (in-memory SQLite, 106/107 passed, 1 skipped):** Registration, OTP login/test-account allowlist, worker verification, booking lifecycle, live location sharing, chat history, invoicing, refunds, webhook signature verification, and persistent chatbot memory.
- **Not live-tested against external providers:** Live Twilio SMS (`TWILIO_*` unset), live Razorpay checkout/webhooks (`RAZORPAY_*` unset), live Gemini LLM (`GEMINI_API_KEY` unset). **Status:** **NOT TESTED** for external gateways.
