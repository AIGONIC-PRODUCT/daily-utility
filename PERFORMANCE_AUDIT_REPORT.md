# Daily Utility – Performance Audit Report (Independent Read-Only Audit)

**Audit Date:** 2026-12-29 | **Mode:** Evidence-based (no invented figures)

---

## 1. Measured Local Baseline Results

*(Previously captured against single-replica local Docker Desktop Stack, 0.00% errors across 550 requests; see [LOAD_TEST_REPORT.md](file:///c:/Users/JPAdmin/Downloads/daily-utility/LOAD_TEST_REPORT.md)):*

| Endpoint | Req | Conc | RPS | p50 | p95 | p99 | Errors |
|---|---:|---:|---:|---:|---:|---:|---:|
| Nginx `GET /` (`8081`) | 100 | 20 | **526.5** | 30.6 ms | 38.8 ms | 44.6 ms | 0% |
| `GET /api/categories` (cached) | 100 | 20 | **94.8** | 182.2 ms | 317.8 ms | 334.8 ms | 0% |
| `GET /api/services` (cached) | 100 | 20 | **65.9** | 289.3 ms | 395.0 ms | 456.7 ms | 0% |
| `GET /api/health?shallow=true` (cold pool) | 100 | 20 | **55.3** | 205.2 ms | 1009.0 ms | 1042.9 ms | 0% |
| `GET /api/health?shallow=true` (warm pool) | 150 | 50 | **89.3** | 470.7 ms | 718.7 ms | 748.1 ms | 0% |

## 2. Live Container Resource Snapshot (`docker stats --no-stream`)

| Container | CPU % | Memory Usage | Mem % | Net I/O |
|---|---:|---:|---:|---:|
| `daily-utility-api-1` | 0.26% | 93.05 MiB | 1.18% | 1.24MB / 1.43MB |
| `daily-utility-web-1` | 7.89% | 7.51 MiB | 0.10% | 54.8kB / 307kB |
| `daily-utility-worker-1` | 0.29% | 63.08 MiB | 0.80% | 84.3kB / 260kB |
| `daily-utility-redis-1` | 1.16% | 4.85 MiB | 0.06% | 1.04MB / 909kB |
| `daily-utility-mcp-1` | 18.44% | 131.9 MiB | 1.68% | 121kB / 133kB |
| `daily-utility-bow-1` | 67.42% | 199.0 MiB | 2.53% | 416kB / 436kB |
| `daily_utility_web-db-1` | 1.31% | 67.46 MiB | 0.86% | 3.03MB / 2.77MB |

## 3. Audit Classification

- **Static Asset Optimization & Compression:** **PASS** (service JPGs reduced `85.9%`: `3,255.9 KB → 459.2 KB`; Nginx gzip + 1y immutable caching verified).
- **k6 100 / 500 / 1,000 VU Tests & Booking Concurrency:** **NOT TESTED** (`k6` not installed on this Windows host; scripts ready at `tests/load/daily_utility_load.js` and `tests/load/daily_utility_ws_load.js`).
- **Socket/WebSocket High Concurrency:** **NOT TESTED** (single local replica; staging test required).

## 4. Performance Findings & Recommendations

1. **Medium — `bow` (`67.42%`) and `mcp` (`18.44%`) single-sample CPU spike:** Re-measure over 60s to determine whether this was periodic health/Logfire activity or an idle loop.
2. **Medium — Single API worker in local dev:** Use `docker-compose.prod.yml` (`replicas: 2`+ behind Nginx `lb`) for staging/production load testing.
3. **Low — `BaseHTTPMiddleware` overhead:** Three stacked Starlette `BaseHTTPMiddleware` classes (`Observability`, `RateLimit`, `SecurityHeaders`) add latency under high concurrency; consider consolidating into pure ASGI middleware if staging `k6` exceeds p95 SLOs.
4. **Low — Unexecuted `/health` path (`404` × 2 in `/metrics`):** Verify no probe targets `/health` instead of `/api/health`.
