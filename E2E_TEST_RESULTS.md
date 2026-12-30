# E2E Test Results — Daily Utility

## Run Progression

| Stage | Passed | Failed | Skipped | Notes |
| --- | ---: | ---: | ---: | --- |
| CI Run #27 (`b219649`, no backend started) | 70 | 36 | 2 | `ECONNREFUSED 127.0.0.1:8001` + stale E2E mocks |
| Local baseline vs isolated FastAPI (`desktop-chromium` only) | 35 | 19 | 0 | Cancelled after desktop run to diagnose all 19 desktop failures |
| Local pass 1 (after CI, Guest-Mode, `/api/agent/chat`, `CountryPhoneInput`, `ProfileAddresses` fixes) | 97 | 9 | 2 | Remaining 5 distinct test-drift cases identified |
| **Local final pass (full 108-test suite)** | **106** | **0** | **2** | **Exit code `0`, `0` flaky, `373.2s` (`6.2m`)** |

## Final Breakdown by Project

| Project | Passed | Failed | Skipped | Total |
| --- | ---: | ---: | ---: | ---: |
| `desktop-chromium` (1440×960) | 54 | 0 | 0 | 54 |
| `mobile-chromium` (iPhone 13) | 52 | 0 | 2 | 54 |
| **Total** | **106** | **0** | **2** | **108** |

The 2 skipped tests on `mobile-chromium` are intentional project-gated desktop-only tests:
- `desktop service cards respond to pointer movement` (pointer tilt enabled only for fine pointers)
- `home remains usable on a throttled 3G connection` (runs once per suite on `desktop-chromium`)

## Status of All 17 Reported Failure Areas

| # | Test / Area | Root Cause | Resolution | Final Status |
| --- | --- | --- | --- | --- |
| 1 | Home and services responsive layout | Unauthenticated redirect to `/login` + unmocked `PUT /api/profile/location` (`401`) | Added `mockCustomerSession` + default `/api/profile/location` mock | **PASS** (desktop + mobile) |
| 2 | Service cards pointer interaction | Unauthenticated redirect to `/login` | Added `mockCustomerSession` | **PASS** (desktop; skipped mobile) |
| 3 | Accessible booking sheet | Unauthenticated redirect to `/login` | Added `mockCustomerSession` | **PASS** (desktop + mobile) |
| 4 | Browser back navigation | Unauthenticated redirect to `/login` | Added `mockCustomerSession` | **PASS** (desktop + mobile) |
| 5 | AI service search | Unauthenticated redirect + legacy `/api/ai/search` mock | Added `mockCustomerSession` + updated mock to `GET /api/services?q=*` | **PASS** (desktop + mobile) |
| 6 | Worker development OTP login | `CountryPhoneInput` splits `+91` button and `9999999992` input | Verified both `+91` button and `9999999992` input + `+919999999992` payload | **PASS** (desktop + mobile) |
| 7 | Theme persistence & reduced motion | Unauthenticated redirect to `/login` | Added `mockCustomerSession` | **PASS** (desktop + mobile) |
| 8 | Customer profile & GPS addresses | Async `reverseGeocodeAddress()` overwrote manual address (`ProfileAddresses.tsx`) | Fixed race in `ProfileAddresses.tsx` + mocked Nominatim deterministically | **PASS** (desktop + mobile) |
| 9 | Services page rendering | Unauthenticated redirect to `/login` | Added `mockCustomerSession` | **PASS** (desktop + mobile) |
| 10 | 3G throttled connection | Unauthenticated redirect to `/login` | Added `mockCustomerSession` | **PASS** (desktop; skipped mobile) |
| 11 | Agency accessibility (`axe-core`) | Unauthenticated `/` redirect + expected auto GPS request | Added `mockCustomerSession` + explicit click on `.live-location-bar` | **PASS** (desktop + mobile) |
| 12 | Location access label mismatch | `live-location-store.ts` starts in `idle` (`YOUR LOCATION`) until clicked | Verified `YOUR LOCATION` before click and `LOCATION ACCESS` after denied click | **PASS** (desktop + mobile) |
| 13 | Floating category circle focus & selection | Unauthenticated redirect to `/login` | Added `mockCustomerSession` | **PASS** (desktop + mobile) |
| 14 | Daily Utility chatbot quick options | Unmocked `/api/agent/sessions` (`401`), legacy `/api/ai/chat`, old quick-option labels | Mocked `/api/agent/sessions**` & `/api/bookings`, switched to `/api/agent/chat`, matched `AGENT_CUSTOMER_QUICK_OPTIONS` | **PASS** (desktop + mobile) |
| 15 | Voice assistant availability | Unauthenticated redirect, unmocked `/api/agent/sessions` & `/api/bookings`, legacy `/api/ai/chat` | Added `mockCustomerSession`, `/api/agent/sessions**`, `/api/bookings`, `/api/agent/chat` mocks | **PASS** (desktop + mobile) |
| 16 | Chat `thread_id` persistence | Unmocked `/api/agent/sessions` (`401`) + legacy `/api/ai/chat` | Mocked `/api/agent/sessions**` + switched to `/api/agent/chat` | **PASS** (desktop + mobile) |
| 17 | Pending booking confirmation | Unmocked `/api/agent/sessions` (`401`) + legacy `/api/ai/chat` | Mocked `/api/agent/sessions**` + switched to `/api/agent/chat` | **PASS** (desktop + mobile) |

## Additional Test Environment Verified
- **Command**: `npx playwright test --workers=1 --reporter=list,json`
- **Backend**: Isolated FastAPI (`uvicorn app.main:app --host 127.0.0.1 --port 18001`, temp SQLite DB)
- **Frontend**: `vite preview` at `http://127.0.0.1:5175` proxying `/api` to `http://127.0.0.1:18001`
- **Remote CI verification**: Pending push and completion of GitHub Actions `Quality checks` run (results reported separately after run finishes).
