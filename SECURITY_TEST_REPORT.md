# Daily Utility – Security Test Report

**Audit Date:** 2026-12-29 | **Mode:** Isolated `TestClient` probes + static Git/npm checks (zero secrets exposed).

---

## 1. Executed Security Penetration Tests (18/18 PASS)

| Test ID | Attack / Control | Expected | Actual | Status |
|---|---|---|---|---|
| SEC-01a | SQL injection on `GET /api/services?q=' OR 1=1; DROP TABLE services; --` | Parameterized, 200 list | `status=200` | **PASS** |
| SEC-01b | SQL injection on `POST /api/auth/check-email` | Rejected 422 | `status=422` | **PASS** |
| SEC-02 | XSS search string + API hardening headers | `nosniff` + `CSP: default-src 'none'` | Verified | **PASS** |
| SEC-03a | Unauthenticated `GET /api/bookings` | 401 | `401` | **PASS** |
| SEC-03b | Unauthenticated `GET /api/agent/sessions` | 401 | `401` | **PASS** |
| SEC-03c | Customer accessing `GET /api/agency/dashboard` | 403 | `403` | **PASS** |
| SEC-03d | Worker accessing `GET /api/agency/dashboard` | 403 | `403` | **PASS** |
| SEC-03e | Worker attempting self-approval | 403 | `403` | **PASS** |
| SEC-04a | Expired JWT rejected | 401 | `401` | **PASS** |
| SEC-04b | Forged-secret JWT rejected | 401 | `401` | **PASS** |
| SEC-04c | Wrong-audience JWT rejected | 401 | `401` | **PASS** |
| SEC-04d | `alg: none` JWT rejected | 401 | `401` | **PASS** |
| SEC-05 | Fake shell script uploaded as `.pdf` | 400/415 | `400` | **PASS** |
| SEC-06 | Invalid Razorpay webhook HMAC signature | 400 | `400` | **PASS** |
| SEC-07 | Fixed test OTP disabled in `APP_ENV=production` | Disabled | `None` / `False` | **PASS** |
| SEC-08a–c | Unauthenticated `/invoices`, `/agency/users`, `/profile/location` | 401 | All `401` | **PASS** |

## 2. Static & Dependency Security Findings

| Test ID | Check | Actual Result | Status | Priority | Recommended Fix |
|---|---|---|---|---|---|
| SEC-09 | Git tracked secrets (`git ls-files`) | `keystore.txt` and `release-keystore.jks` tracked | **FAIL** | **Critical** | Rotate keystore, move to GitHub Secrets, remove from Git index/history |
| SEC-10 | `npm audit --omit=dev` | **4 vulnerabilities**: `node-forge` (**high**, fix available), `expo`, `@expo/fingerprint`, `minimatch` (**moderate**) | **FAIL** | **High** | Update `node-forge` (`npm audit fix`), plan `expo@52.x` upgrade in `frontend/mobile` |
| SEC-11 | Python `pip-audit` & `bandit` | Tools not installed on host | **BLOCKED** | **Medium** | Run in GitHub Actions (`quality.yml`) |
| SEC-12 | Redis auth (`--requirepass`) | Not configured in Compose | **FAIL** (gap) | **High** | Add Redis password/ACL before production |
