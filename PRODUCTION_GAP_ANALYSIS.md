# Daily Utility – Production Gap Analysis (Independent Read-Only Audit)

**Audit Date:** 2026-12-29

---

## 1. Remaining Gaps Before Public Production Launch

| Gap ID | Area | Current State | Required Production State | Priority |
|---|---|---|---|---|
| **GAP-01** | Android Signing Security | `keystore.txt` & `release-keystore.jks` tracked in Git | Rotated upload key, untracked from Git, stored only in GitHub Secrets | **Critical** |
| **GAP-02** | Production Credentials | Default-length `ADMIN_PASSWORD`, previously shared DB password & `SERVICE_AUTH_SECRET` | Unique strong rotated secrets in production `.env` only | **High** |
| **GAP-03** | Redis Auth | Internal Redis runs without password/ACL | `--requirepass` / ACL user + authenticated `REDIS_URL` | **High** |
| **GAP-04** | External Integrations | `TWILIO_*`, `RAZORPAY_*`, `GEMINI_API_KEY`, `S3_*`, `SENTRY_DSN` unset | Valid production/staging credentials tested end-to-end | **High** |
| **GAP-05** | HTTPS / Cloudflare CDN | Plain HTTP on `localhost:8081` / `8002` | TLS termination, HSTS active, Cloudflare edge cache verified (`CF-Cache-Status`) | **High** |
| **GAP-06** | GitHub Actions Config | `VITE_API_URL`, signing secrets, and `staging`/`production` env secrets not set | Configured in GitHub Settings; CI + Android pipeline green on remote | **High** |
| **GAP-07** | Worker Healthcheck | `daily-utility-worker-1` has no Docker `healthcheck` | Periodic heartbeat healthcheck added in Compose | **Medium** |
| **GAP-08** | Automated Backups & PITR | Manual script exists; no scheduler or WAL archiving | Automated daily off-host `pg_dump` + continuous WAL PITR + tested restore | **Medium** |
| **GAP-09** | `pg_stat_statements` & PgBouncer | Not installed/deployed | Enabled on production PostgreSQL; PgBouncer when scaling >3 replicas | **Medium** |
| **GAP-10** | Load & Failover Validation | Local 20–50 conc baseline only; `k6` absent | `k6` 100/500/1000 VU + 2-replica failover + live WS tests on staging | **Medium** |
| **GAP-11** | Monitoring Stack Runtime | Overlays validated, not running | Prometheus + Grafana + Alertmanager + Sentry live with alert delivery verified | **Medium** |
| **GAP-12** | Metrics Auth & FastAPI Lifespan | `METRICS_TOKEN` unset; deprecated `@app.on_event` hooks; 2× `/health 404` probes | `METRICS_TOKEN` set, `/metrics` blocked externally, migrated to `lifespan` | **Low** |

---

## 2. Recommended Action Sequence (Pending Approval)

1. **Immediate (Security):** Rotate & untrack Android signing keys (GAP-01), rotate shared secrets (GAP-02), add Redis auth (GAP-03).
2. **Pre-Staging:** Add worker healthcheck (GAP-07), migrate `@app.on_event` to `lifespan` (GAP-12), configure `VITE_API_URL` & GitHub Secrets (GAP-06).
3. **Staging Verification:** Supply external integration keys (GAP-04), deploy `docker-compose.prod.yml` + `docker-compose.monitoring.yml` behind HTTPS/Cloudflare (GAP-05, GAP-11), schedule backups (GAP-08), enable `pg_stat_statements` (GAP-09), and execute `k6` 100/500/1,000 VU + failover tests (GAP-10).
4. **Go-Live Gate:** Zero `FAIL` items and all critical `NOT TESTED` gateways verified in staging before enabling production traffic.

**No fixes were applied in this audit.** Reply with which gaps you approve fixing next.
