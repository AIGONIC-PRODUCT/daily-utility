# Daily Utility – Database Test Report

**Audit Date:** 2026-12-29 | **Mode:** Isolated in-memory SQLite (`PRAGMA foreign_keys=ON`) — live `wrkconnect` untouched.

---

## 1. Isolated Integrity, Constraint & Concurrency Tests

| Test ID | Scenario | Expected | Actual | Status | Evidence |
|---|---|---|---|---|---|
| DB-00 | Schema creation from SQLAlchemy metadata | All ORM tables, FKs, unique constraints, indexes built | `42` tables, `57` FKs, `19` unique constraints, `63` indexes | **PASS** | Python probe |
| DB-01 | Unique mobile constraint (`users.mobile`) | Duplicate mobile raises `IntegrityError` | Blocked (`IntegrityError`) | **PASS** | Python probe |
| DB-02 | Foreign key enforcement (`bookings.customer_id`, `service_id`) | Orphan booking raises `IntegrityError` | Rejected (`IntegrityError`) | **PASS** | Python probe |
| DB-03 | Transaction rollback on mid-write failure | Row count unchanged | `before=1 after=1` | **PASS** | Python probe |
| DB-04 | Concurrent unique booking code insert (4 threads) | Exactly 1 succeeds, 3 blocked | `ok=1 dup_blocked=3` | **PASS** | Python probe |
| DB-05 | Migration `0015_phase2_postgres_indexes` upgrade/idempotency/downgrade | Clean up, re-up, down | All passed | **PASS** | `test_phase2_postgres_optimization.py` |
| DB-06 | Slow-query monitor PII redaction | Parameter values omitted from warning logs | Redacted | **PASS** | `test_phase2_postgres_optimization.py` |
| DB-07 | Live PostgreSQL `wrkconnect` probe (current session) | Inspect live FKs, uniques, Alembic | Docker daemon stopped (`npipe` missing) | **BLOCKED** | Prior Phase 2–10 audit verified `47` tables, `148` indexes, `0015` |
