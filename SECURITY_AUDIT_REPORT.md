# Daily Utility – Security Audit Report (Independent Read-Only Audit)

**Audit Date:** 2026-12-29 | **Mode:** Read-only (no secret values exposed; no files modified)

---

## 1. Security Findings Table

| Component | Current Implementation | Test Performed | Actual Result | Status | Priority |
|---|---|---|---|---|---|
| **Android Signing Keys in Git** | `keystore.txt` & `release-keystore.jks` exist in repo | `git ls-files` | Both files are tracked in Git index (lines 333, 363) | **FAIL** | **Critical** |
| **Root `.env` Exclusion** | `.gitignore` includes `**/.env` | `git check-ignore -v .env` | Properly ignored; `mcp/.env.example` placeholder clean | **PASS** | — |
| **Production Secrets Strength** | `.env` inspected (presence/length only) | Length check | `JWT_SECRET` len=38, `SERVICE_AUTH_SECRET` len=64, `ADMIN_PASSWORD` len=12 (matches default length), `POSTGRES_PASSWORD` len=9 (previously pasted in chat) | **PARTIAL** | **High** |
| **Redis Authentication** | `redis:7-alpine` without `--requirepass` | `docker exec ... redis-cli PING` | Responded `PONG` without credentials (internal network only) | **NOT IMPLEMENTED** | **High** |
| **HTTP Security Headers (API)** | `SecurityHeadersMiddleware` | Live `GET /api/auth/config` | `nosniff`, `DENY`, `strict-origin-when-cross-origin`, `Permissions-Policy`, `CSP: default-src 'none'` present | **PASS** | — |
| **HTTP Security Headers (Nginx)** | `frontend/nginx.conf` | Live `curl.exe -sI http://localhost:8081/` | `Server: nginx` (version hidden), `nosniff`, `SAMEORIGIN`, `Referrer-Policy`, `Permissions-Policy` present | **PASS** | — |
| **HSTS & Secure Cookies** | Conditional on `APP_ENV in {production, staging}` | Live header check (`development`) | Correctly omitted on local HTTP; enforced in `staging`/`production` | **PARTIAL** | **Medium** |
| **Rate Limiting** | Redis-backed + in-memory fallback (`security_rate_limit.py`) | Live header check + Redis key scan + pytest | `x-ratelimit-limit: 240`, hashed key `du:rl:api:ip:*` in Redis, `429` unit tests passed | **PASS** | — |
| **OTP & Auth Protection** | Strict E.164 (`phone.py`), dev test OTP strictly allowlisted (`TEST_OTP_NUMBERS`), replay blocked, Guest Mode removed | Pytest + live checks | All checks pass; production/staging reject fixed test OTP | **PASS** | — |
| **Payment Webhook Security** | HMAC SHA-256 + `hmac.compare_digest` + `PaymentWebhookEvent` idempotency (`payments/router.py:648-662`) | Code inspection | Properly implemented; `RAZORPAY_*` keys unset so live webhook not tested | **NOT TESTED** | **High** |
| **Metrics Endpoint Auth** | Optional Bearer `METRICS_TOKEN` | Live `GET /metrics` | Open locally (`METRICS_TOKEN` unset); must be set or blocked from public ingress | **PARTIAL** | **Medium** |
| **PII-Free Logging & Exceptions** | JSON access logger + scrubbed `unhandled_exception_handler` + slow-query logger | Pytest (`test_phase8`, `test_phase4`, `test_phase2`) | No Bearer tokens, passwords, or bound SQL params logged | **PASS** | — |
| **Dependency Vulnerability Scan** | `quality.yml` runs advisory `npm audit` + `pip-audit` + Trivy | Workflow inspection | Not yet executed on GitHub Actions runner | **NOT TESTED** | **Medium** |
| **External Credentials** | `TWILIO_*`, `RAZORPAY_*`, `GEMINI_API_KEY`, `S3_*`, `SENTRY_DSN` | `.env` presence check | All unset (`set=False`) | **NOT TESTED** | **High** |

---

## 2. Recommended Security Remediation Order

1. **Critical:** Rotate the Android upload keystore, update GitHub Secrets (`ANDROID_KEYSTORE_*`), and remove `keystore.txt` / `release-keystore.jks` from Git tracking & history.
2. **High:** Rotate `POSTGRES_PASSWORD`, `SERVICE_AUTH_SECRET`, `JWT_SECRET`, and `ADMIN_PASSWORD` prior to production launch.
3. **High:** Enable Redis `--requirepass` / ACL authentication and pass password via URL-encoded `REDIS_URL`.
4. **High:** Configure live `RAZORPAY_*` (including webhook signing secret) and verify webhook delivery in Razorpay test mode before production.
5. **Medium:** Set `METRICS_TOKEN` (and restrict `/metrics` at Nginx/Cloudflare edge) and run `npm audit`, `pip-audit`, and Trivy in GitHub Actions CI.
