# Daily Utility – Infrastructure Health Report (Independent Read-Only Audit)

**Audit Date:** 2026-12-29 | **Mode:** Read-only live container & endpoint probes

---

## 1. Container Health Matrix

| Container | Image | Status | Healthcheck | Ports | Audit Status |
|---|---|---|---|---|---|
| `daily-utility-api-1` | `4e0c82202a6e` | Up 17m | **`healthy`** | `0.0.0.0:8002->8000` | **PASS** |
| `daily-utility-web-1` | `5ab2f01e9015` | Up 23m | **`healthy`** | `0.0.0.0:8081->80` | **PASS** |
| `daily-utility-worker-1` | `daily-utility-worker` | Up 9m | **None** | `8000/tcp` (internal) | **PARTIAL** |
| `daily-utility-redis-1` | `redis:7-alpine` | Up 47m | **`healthy`** | `6379/tcp` (internal) | **PASS** |
| `daily-utility-mcp-1` | `3598af76ad3d` | Up 53m | **`healthy`** | `8001/tcp` (internal) | **PASS** |
| `daily-utility-bow-1` | `976c190e7629` | Up 53m | **`healthy`** | `8002/tcp` (internal) | **PASS** |
| `daily_utility_web-db-1` | `postgres:16-alpine` (external) | Up | **`healthy`** | `0.0.0.0:5432->5432` | **PASS** |

---

## 2. Live `/api/health` Response Evidence

```json
{
  "status": "ok",
  "database": "connected",
  "db_latency_ms": 2.26,
  "db_pool": { "mode": "queue_pool", "size": 10, "checked_out": 1, "overflow": 0 },
  "redis": { "enabled": true, "reachable": true, "latency_ms": 0.81 },
  "jobs": { "enabled": true, "queued_jobs": 0, "dead_letter_count": 0 },
  "storage": { "mode": "local", "bucket_configured": false },
  "bow": {
    "reachable": true,
    "status_code": 200,
    "details": {
      "status": "ok",
      "service": "Aigonic-daily-utility",
      "database": "connected",
      "checkpointer": "postgres"
    }
  }
}
```

## 3. Infrastructure Risks Identified

1. **Medium — `daily-utility-worker-1` has no Docker healthcheck:** Crashes or hung Redis loops won't flip container status to `unhealthy`.
2. **Medium — External DB port `5432` bound on host (`daily_utility_web-db-1`):** Expected on shared local dev host, but in production PostgreSQL must never be exposed publicly.
3. **Medium — Local dev stack runs single API replica without `lb` or `prometheus`/`grafana`:** Production overlays exist (`docker-compose.prod.yml`, `docker-compose.monitoring.yml`) but are unverified on a live production/staging host.
4. **Low — Resource limits & log rotation only in `docker-compose.prod.yml`:** Active local `docker-compose.yml` containers show `MEM LIMIT: 7.687GiB` (unbounded host RAM).
