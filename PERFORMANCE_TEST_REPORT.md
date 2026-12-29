# Daily Utility – Performance Test Report

**Audit Date:** 2026-12-29 | **Mode:** Honest reporting (no invented metrics)

---

## 1. Current Session Tooling Status
- `k6`: **Not installed** (`K6_INSTALLED=False`).
- Docker Desktop daemon: **Stopped** during this session, so fresh multi-replica / live DB load tests could not be executed.

## 2. Previously Measured Local Baseline (Phase 10, Single Replica, 0% Error Rate)

| Test ID | Scenario | Requests | Concurrency | RPS | p50 | p95 | p99 | Status |
|---|---|---:|---:|---:|---:|---:|---:|---|
| PERF-01 | Nginx `GET /` (`8081`) | 100 | 20 | 526.5 | 30.6 ms | 38.8 ms | 44.6 ms | **PASS** (prior session) |
| PERF-02 | `GET /api/categories` (Redis cached) | 100 | 20 | 94.8 | 182.2 ms | 317.8 ms | 334.8 ms | **PASS** (prior session) |
| PERF-03 | `GET /api/services` (Redis cached) | 100 | 20 | 65.9 | 289.3 ms | 395.0 ms | 456.7 ms | **PASS** (prior session) |
| PERF-04 | `GET /api/health?shallow=true` (warm) | 150 | 50 | 89.3 | 470.7 ms | 718.7 ms | 748.1 ms | **PASS** (prior session) |
| PERF-05 | `k6` 50 concurrent users | — | 50 | — | — | — | — | **BLOCKED** (`k6` missing) |
| PERF-06 | `k6` 100 concurrent users | — | 100 | — | — | — | — | **BLOCKED** (`k6` missing) |
| PERF-07 | `k6` 500 concurrent users | — | 500 | — | — | — | — | **BLOCKED** (`k6` missing + staging host) |
| PERF-08 | `k6` 1,000 concurrent users | — | 1,000 | — | — | — | — | **BLOCKED** (`k6` missing + staging host) |

Ready-to-run `k6` scripts exist at [daily_utility_load.js](file:///c:/Users/JPAdmin/Downloads/daily-utility/tests/load/daily_utility_load.js) and [daily_utility_ws_load.js](file:///c:/Users/JPAdmin/Downloads/daily-utility/tests/load/daily_utility_ws_load.js).
