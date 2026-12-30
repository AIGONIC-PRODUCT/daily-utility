# Daily Utility – Disaster Recovery Guide

## 1. Recovery Objectives (Targets)

| Failure Mode | Target RPO | Target RTO | Strategy |
|---|---|---|---|
| API / Worker / BOW / MCP container crash | 0 | < 30 s | Docker `restart: always` + Nginx `proxy_next_upstream` failover across 2 API replicas |
| Bad app deployment | 0 | < 5 min | Git revert/checkout previous SHA + Compose redeploy |
| Redis outage or corruption | 0 (cache/queue only) | < 2 min | Automatic silent fallback to PostgreSQL + in-memory rate limiting; restart Redis (`redis_data` AOF volume) |
| Accidental data loss / corruption | ≤ 24 h (logical) / ≤ 5 min (PITR) | < 30 min | Restore latest verified `pg_dump` or WAL PITR |

PostgreSQL is the **only** permanent source of truth. Never run `docker compose down -v`, `docker volume prune`, or `docker system prune` on a production host.

---

## 2. Logical Backup & Restore

- Backup script: [backup_postgres.ps1](file:///c:/Users/JPAdmin/Downloads/daily-utility/scripts/backup_postgres.ps1) (Windows) / cron `pg_dump` (Linux)
- Full backup & PITR setup: [POSTGRES_BACKUP_AND_PITR.md](file:///c:/Users/JPAdmin/Downloads/daily-utility/docs/POSTGRES_BACKUP_AND_PITR.md)

### Verify Checksum & Restore into Isolated Test Database
```bash
sha256sum -c wrkconnect_<timestamp>.sql.sha256
docker exec <pg-container> createdb -U worker_connect wrkconnect_recovery
docker exec -i <pg-container> psql -U worker_connect -d wrkconnect_recovery < wrkconnect_<timestamp>.sql
docker exec <pg-container> psql -U worker_connect -d wrkconnect_recovery -c "SELECT count(*) FROM users; SELECT version_num FROM alembic_version;"
```

Only after verifying row counts and Alembic revision should traffic be switched over.

---

## 3. Application Rollback

```bash
# 1. Identify last good commit/tag
git log -n 5 --oneline

# 2. Redeploy previous revision
git checkout <PREV_SHA>
docker compose -f docker-compose.yml -f docker-compose.prod.yml up --build -d

# 3. Verify health & logs
curl -fsS http://127.0.0.1:8082/api/health
docker compose -f docker-compose.yml -f docker-compose.prod.yml logs --tail 50 api
```

---

## 4. Schema Migration Rollback

All Phase 2–9 migrations are **additive only**. If a future migration must be reverted:
```bash
docker exec daily-utility-api-1 alembic current
docker exec daily-utility-api-1 alembic downgrade -1
```
Always take a fresh `pg_dump` backup before running `alembic downgrade`.

---

## 5. Redis Outage Playbook

1. Verify API stays online: `curl -fsS http://127.0.0.1:8082/api/health` (expect `"database": "connected"`, `"redis": {"reachable": false}`).
2. Check Redis logs: `docker logs daily-utility-redis-1 --tail 50`.
3. Restart Redis without removing `redis_data`: `docker compose restart redis`.
4. Confirm catalog caches warm cleanly and `du:ws:booking_events` Pub/Sub subscribers reattach.

---

## 6. Quarterly DR Checklist

- [ ] Verify off-host backup age < 24 hours and SHA-256 checksum matches.
- [ ] Perform isolated restore drill and check row counts + `alembic_version`.
- [ ] Test staging rollback from latest tag to previous tag.
- [ ] Review dead-letter queue count (`jobs.dead_letter_count`) in `/api/health`.
- [ ] Review Sentry/Prometheus alert delivery end-to-end.
