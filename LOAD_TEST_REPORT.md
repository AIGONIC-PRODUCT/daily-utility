# Daily Utility – Load Test Report (Phase 10)

**Date:** 2026-12-29  
**Environment:** Local single-replica Docker Desktop (Windows), `daily-utility-api-1` (1 Uvicorn worker), `daily-utility-web-1` (Nginx 1.27), `daily-utility-redis-1` (Redis 7), `daily_utility_web-db-1` (PostgreSQL 16.16).

> **`k6` availability note:** `k6` is **not** installed on this Windows host (`K6_INSTALLED=False`). Production-ready `k6` scripts for **100 / 500 / 1,000 VU** profiles and WebSockets have been provided at [daily_utility_load.js](file:///c:/Users/JPAdmin/Downloads/daily-utility/tests/load/daily_utility_load.js) and [daily_utility_ws_load.js](file:///c:/Users/JPAdmin/Downloads/daily-utility/tests/load/daily_utility_ws_load.js). The table below reports **actual measured results** executed locally; 500 VU and 1,000 VU tests must be executed against a dedicated staging environment before claiming production capacity.

---

## 1. Executed Local Baseline Measurements (Python `ThreadPoolExecutor`)

| Scenario | Requests | Concurrency | Throughput | p50 | p95 | p99 | Status Codes |
|---|---:|---:|---:|---:|---:|---:|---|
| Nginx static shell (`http://localhost:8081/`) | 100 | 20 | **526.5 req/s** | 30.6 ms | 38.8 ms | 44.6 ms | `100 × 200 OK` |
| `GET /api/categories` (Redis cached) | 100 | 20 | **94.8 req/s** | 182.2 ms | 317.8 ms | 334.8 ms | `100 × 200 OK` |
| `GET /api/services` (Redis cached) | 100 | 20 | **65.9 req/s** | 289.3 ms | 395.0 ms | 456.7 ms | `100 × 200 OK` |
| `GET /api/health?shallow=true` (cold pool) | 100 | 20 | **55.3 req/s** | 205.2 ms | 1009.0 ms | 1042.9 ms | `100 × 200 OK` |
| `GET /api/health?shallow=true` (warm pool) | 150 | 50 | **89.3 req/s** | 470.7 ms | 718.7 ms | 748.1 ms | `150 × 200 OK` |

**Error rate:** `0.00%` across all 550 requests.

---

## 2. Observed Bottlenecks & Optimization Notes

1. **Single-replica dev setup:** Only 1 Uvicorn process was running locally (`docker-compose.yml`). Use `docker-compose.prod.yml` (`replicas: 2`+ behind Nginx `lb`) on Linux servers for horizontal throughput.
2. **Cold DB pool warmup:** The first 20 concurrent `/api/health?shallow=true` requests spiked `p95` to `1009 ms` while SQLAlchemy opened initial PostgreSQL connections; warm-pool `c=50` improved throughput by `+61%` (`55.3 → 89.3 req/s`) and cut `p95` by `29%`.
3. **Sync SQLAlchemy + `BaseHTTPMiddleware`:** FastAPI sync endpoints execute inside AnyIO's default 40-thread pool, and each stacked `BaseHTTPMiddleware` adds per-request overhead. Converting hot read routes to pure ASGI middleware + async DB or adding more API replicas is the highest-leverage next step if staging `k6` exceeds latency SLOs.
4. **Rate-limit awareness during k6 runs:** General API limit is `240 req/min` per IP/token (`RATE_LIMIT_GENERAL_PER_MIN`). When running 500–1,000 VU tests from a single load generator IP, raise the limit in **staging only** or supply distinct `AUTH_TOKEN`s / source IPs.

---

## 3. Running Full k6 Tests on Staging

```bash
# 100 concurrent users
k6 run -e BASE_URL=https://<staging-domain> -e PROFILE=100 tests/load/daily_utility_load.js

# 500 concurrent users
k6 run -e BASE_URL=https://<staging-domain> -e PROFILE=500 tests/load/daily_utility_load.js

# 1,000 concurrent users (with authenticated reads)
k6 run -e BASE_URL=https://<staging-domain> -e PROFILE=1000 -e AUTH_TOKEN="<staging-jwt>" tests/load/daily_utility_load.js

# WebSocket concurrency
k6 run -e WS_URL=wss://<staging-domain>/api/bookings/<id>/ws -e AUTH_TOKEN="<staging-jwt>" -e VUS=100 tests/load/daily_utility_ws_load.js
```

## 4. Test Matrix Status

- [x] Local HTTP baseline (20–50 concurrency, zero errors)
- [x] Redis failure graceful fallback (verified in `test_phase3_redis_cache.py` & `test_phase4_security.py`)
- [x] Cross-replica WebSocket Pub/Sub fan-out (verified in `test_phase7_realtime_scaling.py`)
- [ ] `k6` 100 / 500 / 1,000 VU runs against staging *(unexecuted — requires `k6` and staging host)*
- [ ] Concurrent booking race & Socket/WS saturation drill on staging *(unexecuted)*
