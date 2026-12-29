# Daily Utility – Bugs and Fixes Report

**Audit Date:** 2026-12-29 | **Mode:** Read-only inspection (no source code modified in this pass; awaiting approval before applying fixes).

---

## 1. Confirmed Bugs & Findings

| ID | Severity | Component | Finding & Evidence | Root Cause | Recommended Fix |
|---|---|---|---|---|---|
| **BUG-01** | **Critical** | Git / Security | `keystore.txt` and `release-keystore.jks` tracked in `git ls-files` | Previously committed signing artifacts | Rotate upload keystore, update GitHub Secrets, remove from Git tracking/history |
| **BUG-02** | **High** | Frontend Deps | `npm audit --omit=dev`: `node-forge` (**high**, fix available); `expo`, `@expo/fingerprint`, `minimatch` (**moderate**) | Outdated transitive dependency | Run `npm audit fix` for `node-forge`; schedule `expo@52.x` mobile upgrade separately |
| **BUG-03** | **High** | E2E Test Suite | `e2e/app.spec.js` fails on 10 tests (`E2E-01/02/04/10/11/14/15/16/21/22`) | Stale tests expect unauthenticated `/` & `/services` access after Guest Mode removal + unmocked `/api/agent/*` | Add authenticated fixture helper & mock `/api/auth/me` + `/api/agent/*` in `e2e/app.spec.js` |
| **BUG-04** | **Medium** | E2E Test Suite | `e2e/app.spec.js:537` (`E2E-18`) expects `+919999999992`, receives `9999999992` | `CountryPhoneInput` intentionally splits `+91` into dropdown & local digits into `<input type="tel">` | Update test assertion to expect `'9999999992'` + verify country code selector shows `+91` |
| **BUG-05** | **High** | Redis Security | Internal Redis has no password/ACL (`redis-cli PING` succeeds unauthenticated) | `docker-compose.yml` starts Redis without `--requirepass` | Add `--requirepass` + ACL and authenticated `REDIS_URL` before production |
| **BUG-06** | **Medium** | Docker Worker | `daily-utility-worker-1` has no Docker `healthcheck` | Missing healthcheck block in `docker-compose.yml` | Add ARQ/Redis heartbeat healthcheck |
| **BUG-07** | **Low** | FastAPI Deprecation | 4 `DeprecationWarning`s for `@app.on_event("startup"/"shutdown")` in `backend/app/main.py` | Legacy FastAPI hook syntax | Migrate to `@asynccontextmanager async def lifespan(app)` |
| **BUG-08** | **Low** | Monitoring / Probes | Prior `/metrics` showed 2 × `GET /health` returning `404` | Health endpoint lives at `/api/health`, not `/health` | Check probe callers or document `/api/health` exclusively |

**No confirmed functional bugs were found in the backend business logic (`106/107` pytest passed, `18/18` security probes passed, `4/4` DB integrity tests passed).**

---

## 2. Recommended Fix Order (Upon Your Approval)

1. Update `e2e/app.spec.js` (`BUG-03`, `BUG-04`) and re-run all 108 Playwright + `axe-core` tests on Desktop & Mobile Chromium.
2. Remediate `node-forge` high-severity npm vulnerability (`BUG-02`).
3. Add Docker `healthcheck` to `worker` (`BUG-06`) and migrate `@app.on_event` to `lifespan` (`BUG-07`).
4. Enable Redis authentication (`BUG-05`) and rotate/untrack Android signing keys (`BUG-01`) with your explicit approval.
5. Start Docker Desktop, configure external sandbox credentials (`TWILIO_*`, `RAZORPAY_*`, `GEMINI_API_KEY`), install `k6`, and execute remaining blocked live/load/Android tests.
