# Daily Utility – Backend Test Report

**Audit Date:** 2026-12-29 | **Suite:** `backend/tests/` (`pytest 9.2.0`, Python `3.11.9`)  
**Result:** **`106 passed, 1 skipped, 0 failed, 8 warnings in 64.24s`** (`BACKEND_PYTEST_EXIT=0`, `task-1164`)

---

## 1. Suite Coverage Summary

| Test ID | Module | Tests Covered | Status | Evidence |
|---|---|---|---|---|
| BE-01 | `test_admin_authentication.py` | Admin-only endpoint enforcement | **PASS** | `task-1164` |
| BE-02 | `test_admin_reports.py` | Excel/PDF exports, role separation, admin auth | **PASS** | `task-1164` |
| BE-03 | `test_booking_offers.py` | Offer withdrawal, re-offer on cancel, worker gating | **PASS** | `task-1164` |
| BE-04 | `test_booking_reviews.py` | One review per completed booking, ownership | **PASS** | `task-1164` |
| BE-05 | `test_charge_requests.py` | Additional charges approval & worker ownership | **PASS** | `task-1164` |
| BE-06 | `test_conversation_tables.py` | Conversation models, constraints, cascade, gateway routes | **PASS** | `task-1164` |
| BE-07 | `test_customer_booking_changes.py` | Cancel, reschedule, past-time block, ownership | **PASS** | `task-1164` |
| BE-08 | `test_customer_notification_filtering.py` | Notification allowlist & dedup | **PASS** | `task-1164` |
| BE-09 | `test_location_platform_fee_and_security_codes.py` | Arrival/completion OTP, attempt limits, live tracking, fee | **PASS** | `task-1164` |
| BE-10 | `test_marketplace_enhancements.py` | Catalog search, batch bookings, cookie/Bearer auth | **PASS** | `task-1164` |
| BE-11 | `test_message_pipeline.py` | MCP token + `X-Service-Token`, idempotency, prod secret checks | **PASS** | `task-1164` |
| BE-12 | `test_payments.py` | Sandbox payment orders, HMAC verify, webhooks, refunds | **PASS** | `task-1164` |
| BE-13 | `test_persistent_chatbot_memory.py` | Persistent messages, booking isolation, auto-archive, Redis fallback | **PASS** | `task-1164` |
| BE-14 | `test_phase2_postgres_optimization.py` | Migration `0015` idempotency, slow-query PII redaction, pool health | **PASS** | `task-1164` |
| BE-15 | `test_phase3_redis_cache.py` | Catalog cache hit/miss, invalidation, Redis outage fallback | **PASS** | `task-1164` |
| BE-16 | `test_phase4_security.py` | Headers, `/docs`, `413`, `429` + `Retry-After`, exception scrubbing | **PASS** | `task-1164` |
| BE-17 | `test_phase5_background_jobs.py` | ARQ OTP cleanup, idempotent reminders, DLQ, fallback | **PASS** | `task-1164` |
| BE-18 | `test_phase6_storage.py` | Local fallback, path traversal block, mocked S3 presigned URL | **PASS** | `task-1164` |
| BE-19 | `test_phase7_realtime_scaling.py` | Cross-replica Redis Pub/Sub fan-out, echo dedup, sanitization | **PASS** | `task-1164` |
| BE-20 | `test_phase8_observability.py` | `X-Request-ID`, PII-free JSON logs, Prometheus `/metrics`, Sentry no-op | **PASS** | `task-1164` |
| BE-21 | `test_service_location_filter.py` | Geo/location filtering | **PASS** | `task-1164` |
| BE-22 | `test_share_booking_tracking.py` | Public tracking token lifecycle & revocation | **PASS** | `task-1164` |
| BE-23 | `test_test_otp_bypass.py` | Strict allowlist `9999999991,9999999992`, cross-format, prod/staging block | **PASS** | `task-1164` |
| BE-24 | `test_validation_and_location.py` | E.164 normalization, leave date order (1 test `SKIPPED`) | **PASS** (1 skipped) | `task-1164` |
| BE-25 | `test_worker_booking_requests.py` | Customer phone/schedule privacy | **PASS** | `task-1164` |
| BE-26 | `test_worker_details_call_chat.py` | Worker profile privacy, call/chat lifecycle | **PASS** | `task-1164` |
| BE-27 | `test_worker_registration_otp.py` | OTP expiry, cooldown, burst limit, replay block | **PASS** | `task-1164` |
| BE-28 | `test_worker_verification_uniqueness.py` | Unique mobile, case-insensitive email, doc approval gate | **PASS** | `task-1164` |
| BE-29 | `bow/` syntax check (`compileall -q bow`) | Zero syntax errors | **PASS** | Exit `0` |
| BE-30 | Live `bow/` + `mcp/` + `GEMINI_API_KEY` LLM call | Full Gemini AI reply | **BLOCKED** | Docker stopped & `GEMINI_API_KEY` unset |

## 2. Warnings Observed (Non-Blocking)
- `4 × DeprecationWarning`: FastAPI `@app.on_event("startup"/"shutdown")` in `backend/app/main.py` — migrate to `lifespan`.
- `4 × SAWarning`: SQLite reflection skips expression-based index `uq_users_email_lower` (PostgreSQL supports it natively).
