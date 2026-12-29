# Daily Utility – API Test Report

**Audit Date:** 2026-12-29 | **OpenAPI Path Inventory:** **`115` distinct API paths** (`147` route decorators across 11 router modules).

---

## 1. Functional & Validation API Verification (Isolated `TestClient`)

| Test ID | API Group | Scenario | Expected | Actual | Status | Evidence |
|---|---|---|---|---|---|---|
| API-01 | Auth & OTP | Send/verify/login/register + strict allowlist + cooldown + burst limit | 200/201 valid, 400 wrong/expired/replay, 422 invalid phone, 429 burst | All matched | **PASS** | `task-1164` |
| API-02 | Services & Categories | `/api/categories`, `/api/campaigns`, `/api/services` (Redis cache-aside) | 200 JSON, invalidates on mutation | All matched | **PASS** | `test_phase3_redis_cache.py` |
| API-03 | Bookings & Offers | Create, idempotency, accept, cancel, reschedule, status transitions, OTPs | Strict lifecycle & role gates | All matched | **PASS** | `task-1164` |
| API-04 | Payments & Invoices | Sandbox Razorpay order, HMAC verify, duplicate/refund idempotency, invoice | 200/400/409 enforced | All matched | **PASS** | `test_payments.py` |
| API-05 | Chat & Chatbot | `/api/agent/sessions`, `/messages`, booking isolation, archive on complete | 401 unauth, isolated per user | All matched | **PASS** | `test_persistent_chatbot_memory.py` |
| API-06 | Admin & Reports | Dashboard, users, verification, Excel/PDF exports | 403 non-admin, valid exports | All matched | **PASS** | `test_admin_reports.py` |
| API-07 | Health & Metrics | `/api/health`, `/metrics`, `X-Request-ID`, optional `METRICS_TOKEN` | 200/401, Prometheus format | All matched | **PASS** | `test_phase8_observability.py` |
| API-08 | Live Container Endpoints (`8002`/`8081`) | End-to-end HTTP against running Docker containers | 200 OK | Docker Desktop stopped | **BLOCKED** | `dockerDesktopLinuxEngine` unavailable |
| API-09 | Live Razorpay Sandbox Webhook | External Razorpay delivery | 200 processed | `RAZORPAY_*` unset | **BLOCKED** | `.env` check |
| API-10 | Live Twilio SMS Delivery | External SMS delivery | Delivered | `TWILIO_*` unset | **BLOCKED** | `.env` check |
| API-11 | Live Gemini AI Chat Reply | Non-degraded LLM response | `status: "ok"` | `GEMINI_API_KEY` unset | **BLOCKED** | `.env` check |
