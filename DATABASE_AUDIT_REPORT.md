# Daily Utility – Database Audit Report (Independent Read-Only Audit)

**Audit Date:** 2026-12-29 | **Target:** `daily_utility_web-db-1` / `wrkconnect` (`worker_connect`)

---

## 1. Live Database Snapshot (Read-Only)

| Metric | Value | Status |
|---|---|---|
| Engine Version | `PostgreSQL 16.16 on x86_64-pc-linux-musl` | **PASS** |
| Alembic Revision | `0015_phase2_postgres_indexes` | **PASS** |
| Total Public Tables | `47` | **PASS** |
| Total Public Indexes | `148` (including `15/15` Phase 2 composite/lookup indexes) | **PASS** |
| Connections (`wrkconnect`) | `16` total (`1` active, `15` idle) vs `max_connections=100` | **PASS** |
| API Pool (`GET /api/health`) | `queue_pool`, `size=10`, `checked_out=1`, `overflow=0`, `db_latency_ms=2.26` | **PASS** |
| Installed Extensions | `plpgsql` only (`pg_stat_statements` **missing**) | **NOT IMPLEMENTED** |
| PgBouncer | Template only (`infra/pgbouncer/pgbouncer.ini.example`) | **NOT IMPLEMENTED** |
| Automated Scheduled Backups | Script verified manually (`backup_postgres.ps1`); no cron/Task Scheduler active | **PARTIAL** |
| WAL Archiving / PITR | Documented (`docs/POSTGRES_BACKUP_AND_PITR.md`); not enabled on server | **NOT IMPLEMENTED** |

---

## 2. Query Execution Plan Analysis (`EXPLAIN`)

| Query | Plan Observed | Interpretation |
|---|---|---|
| `SELECT * FROM bookings WHERE customer_id='nonexistent' ORDER BY created_at DESC` | **`Index Scan Backward using ix_bookings_customer_created`** (`cost=0.14..8.16`) | Phase 2 index is actively selected by PostgreSQL planner. |
| `SELECT * FROM otp_codes WHERE mobile='+919999999991' AND purpose='login' AND consumed=false ORDER BY created_at DESC LIMIT 1` | `Seq Scan` (`cost=0.00..1.30`, 14 rows) | Expected on tiny table (<1 page); planner switches to `ix_otp_codes_lookup` as rows grow. |
| `SELECT * FROM services WHERE active=true AND category='Plumbing'` | `Seq Scan` (`cost=0.00..1.07`, 6 rows) | Expected on tiny catalog (6 rows); cached in Redis anyway (`3 min` TTL). |

---

## 3. Issues & Recommendations

1. **Medium — `pg_stat_statements` missing:** Enable `shared_preload_libraries = 'pg_stat_statements'` and `CREATE EXTENSION pg_stat_statements;` on production PostgreSQL to identify real slow queries under traffic.
2. **Medium — Backups not scheduled:** Schedule `scripts/backup_postgres.ps1` (or Linux `pg_dump` cron) with encrypted off-host storage and quarterly isolated restore drills.
3. **Medium — No PITR/WAL archiving:** Enable continuous WAL archiving (or use managed PostgreSQL PITR) before taking live production payments/bookings.
4. **Low — PgBouncer not deployed:** Deploy PgBouncer (using `DB_USE_NULL_POOL=true`) once scaling past 3–4 API replicas or approaching `max_connections=100`.
5. **Low — Dual schema evolution on startup:** Startup runs both `safe_migrate.py` (Alembic) and `Base.metadata.create_all()` + `migrate_existing_schema()`. Consolidate strictly on Alembic for production deployments.
