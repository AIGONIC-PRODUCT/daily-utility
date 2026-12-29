# PostgreSQL Backup, Monitoring & PITR Strategy – Daily Utility

## 1. Automated Logical Backups (`pg_dump`)

A safe, non-destructive backup script is provided at [backup_postgres.ps1](file:///c:/Users/JPAdmin/Downloads/daily-utility/scripts/backup_postgres.ps1).

### Manual Run (Windows PowerShell)
```powershell
.\scripts\backup_postgres.ps1 -Container daily_utility_web-db-1 -Database wrkconnect -User worker_connect -OutputDir .\backups\postgres -KeepDays 14
```

### Scheduled Task (Windows)
Run daily at `02:00 AM` via Task Scheduler calling:
```text
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\JPAdmin\Downloads\daily-utility\scripts\backup_postgres.ps1"
```

### Linux Cron Equivalent
```cron
0 2 * * * docker exec daily_utility_web-db-1 pg_dump -U worker_connect -d wrkconnect --no-owner --no-acl > /var/backups/daily-utility/wrkconnect_$(date +\%F).sql
```

Store encrypted off-host copies in S3 / Cloudflare R2 / GCS (minimum 14–30 day retention) and never commit `.sql` backups to Git.

## 2. Restore Verification (Safe Drill)

Never test restores on the live `wrkconnect` database. Restore into a separate temporary database:
```powershell
Get-FileHash .\backups\postgres\wrkconnect_<timestamp>.sql -Algorithm SHA256
docker exec daily_utility_web-db-1 createdb -U worker_connect wrkconnect_restore_test
cmd /c "docker exec -i daily_utility_web-db-1 psql -U worker_connect -d wrkconnect_restore_test < .\backups\postgres\wrkconnect_<timestamp>.sql"
docker exec daily_utility_web-db-1 psql -U worker_connect -d wrkconnect_restore_test -c "SELECT count(*) FROM users; SELECT version_num FROM alembic_version;"
docker exec daily_utility_web-db-1 dropdb -U worker_connect wrkconnect_restore_test
```

## 3. Point-in-Time Recovery (PITR) Strategy

For production deployments requiring RPO < 5 minutes:

1. Enable PostgreSQL WAL archiving on the production database server (`postgresql.conf`):
   ```ini
   wal_level = replica
   archive_mode = on
   archive_command = 'pgbackrest --stanza=wrkconnect archive-push %p'
   archive_timeout = 60
   ```
   *(Managed PostgreSQL services such as AWS RDS, Cloud SQL, Supabase, or Neon provide automated continuous WAL archiving and PITR out of the box.)*
2. Take weekly full base backups (`pgbackrest --stanza=wrkconnect backup --type=full`) and daily differential backups.
3. Document and test quarterly point-in-time restores into an isolated recovery instance.

## 4. Slow Query Monitoring (`pg_stat_statements`)

In addition to SQLAlchemy's built-in slow query logger (`DB_SLOW_QUERY_THRESHOLD_MS=500`, parameter values redacted), enable `pg_stat_statements` on your production PostgreSQL server:

```ini
# postgresql.conf (requires restart)
shared_preload_libraries = 'pg_stat_statements'
pg_stat_statements.max = 10000
pg_stat_statements.track = all
```

Then run:
```sql
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
SELECT calls, round(mean_exec_time::numeric, 2) AS mean_ms,
       round(total_exec_time::numeric, 2) AS total_ms,
       left(query, 120) AS query
FROM pg_stat_statements
ORDER BY total_exec_time DESC
LIMIT 20;
```

## 5. Large-Table Index Guidance

Migration `0015_phase2_postgres_indexes` creates additive indexes cleanly inside Alembic on current small tables. For future high-traffic tables (> 100k rows), create indexes outside a transaction block using `CREATE INDEX CONCURRENTLY` to avoid write locks.
