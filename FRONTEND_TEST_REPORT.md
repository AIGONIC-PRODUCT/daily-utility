# Daily Utility – Frontend Test Report

**Audit Date:** 2026-12-29 | **Tools:** TypeScript (`tsc --noEmit`), Vite 8 build, Playwright `1.66.0` + Chromium `1259` + `axe-core`.

---

## 1. Build & Typecheck

| Test ID | Scenario | Expected | Actual | Status | Evidence |
|---|---|---|---|---|---|
| FE-01 | TypeScript check (`npm run typecheck`) | Exit 0 | Exit `0` | **PASS** | `task-1165` |
| FE-02 | Production Vite build (`npm run build`) | Exit 0, bundle generated | Exit `0`, `✓ built in 7.17s` (`index-*.js` 511.48 kB) | **PASS** | `task-1165` |

## 2. Playwright E2E Results (Desktop Chromium `1440×960`, First 23/108 Executed)

| Test ID | Scenario (`e2e/app.spec.js`) | Expected | Actual | Status | Root Cause / Recommended Fix |
|---|---|---|---|---|---|
| E2E-01 | home and services adapt at mobile, tablet and desktop widths | `.live-location-bar` visible | Element not found (redirected to `/login` + `ECONNREFUSED 127.0.0.1:8002`) | **FAIL** | Stale test expects unauthenticated access after Guest Mode removal; mock `/api/auth/me` & auth token |
| E2E-02 | desktop service cards respond to pointer movement | `.service-card` visible | Timeout 30s waiting for `.service-card` | **FAIL** | Same stale unauthenticated `/` redirect |
| E2E-03 | local provider samples section removed | Absent | Passed | **PASS** | `task-1183` |
| E2E-04 | service detail opens an accessible booking sheet | Sheet opens | Timeout | **FAIL** | Same stale unauthenticated route access |
| E2E-05 | customers can review a completed booking and book again | Review submitted | Passed | **PASS** | `task-1183` |
| E2E-06 | worker requests itemized extra charges | Charge created | Passed | **PASS** | `task-1183` |
| E2E-07 | customers reschedule or cancel eligible bookings | Fee = 0, updated | Passed | **PASS** | `task-1183` |
| E2E-08 | customer shares booking summary | Share link created | Passed | **PASS** | `task-1183` |
| E2E-09 | worker earnings CSV includes only paid completed work | CSV filtered | Passed | **PASS** | `task-1183` |
| E2E-10 | back button returns from service detail to catalogue | Navigates back | Timeout | **FAIL** | Stale unauthenticated `/service/:id` navigation |
| E2E-11 | AI service search ranks matching catalogue services | Ranked results | Timeout | **FAIL** | Stale unauthenticated access |
| E2E-12 | settings language selection applies Tamil and persists | Tamil persists | Passed | **PASS** | `task-1183` |
| E2E-13 | header and login language toggle supports EN/TA/HI | Languages switch | Passed | **PASS** | `task-1183` |
| E2E-14 | support assistant passes selected language to API | Language sent | Failed (`ECONNREFUSED` / auth) | **FAIL** | Unmocked `/api/agent/sessions` + auth guard |
| E2E-15 | booking sheet submits scheduled request | Confirmed | Timeout | **FAIL** | Stale unauthenticated access |
| E2E-16 | instant booking submits manual location | Confirmed | Timeout | **FAIL** | Stale unauthenticated access |
| E2E-17 | registration split-screen, unique mobile & doc upload | Signup completes | Passed | **PASS** | `task-1183` |
| E2E-18 | dev worker login pre-fills seeded mobile & OTP | `toHaveValue('+919999999992')` | Received `'9999999992'` | **FAIL** | `CountryPhoneInput` intentionally splits `+91` into dropdown & local digits into `<input type="tel">`; update E2E assertion |
| E2E-19 | agency signs in on dedicated admin URL & signs out | Signs in/out | Passed | **PASS** | `task-1183` |
| E2E-20 | administrator authenticates via dedicated endpoint | 200 JWT | Passed | **PASS** | `task-1183` |
| E2E-21 | dark theme persists & reduced motion enabled | Persists | Failed | **FAIL** | Stale unauthenticated route assumption |
| E2E-22 | support assistant responds, speech, unsupported voice | Responds | Failed (`ECONNREFUSED 8002`) | **FAIL** | Unmocked `/api/agent/sessions` & `/api/agent/chat` |
| E2E-23 | notification center loads events & updates unread | Updates count | Passed | **PASS** | `task-1183` |
| E2E-24..108 | Remaining Desktop + Mobile (`iPhone 13`) + `axe-core` tests | All pass | Not completed (run halted at #24 due to E2E drift) | **BLOCKED** | Update `e2e/app.spec.js` auth helper & mocks, then rerun full 108-test suite |

**Summary:** `12 PASS`, `11 FAIL` (all E2E test-drift/mock gaps), `85 BLOCKED/CANCELLED`. No runtime TypeScript or build defects.
