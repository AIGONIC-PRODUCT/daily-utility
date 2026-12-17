# Daily Utility

Daily Utility is a responsive home-service and skilled-work marketplace. Its web client is built with React and TypeScript, and its API uses FastAPI with PostgreSQL.

## Repository structure

- `frontend/` — React 18, TypeScript, Vite web application.
- `frontend/src/tokens/tokens.json` — design token source. `npm run build` generates the CSS variables and Tailwind theme from this file.
- `frontend/src/components/ui/` — shared accessible controls, cards, buttons and bottom sheets.
- `frontend/src/features/` — role, auth, theme and UI state stores plus domain types.
- `frontend/src/screens/` — routed screen components; `frontend/src/motion/presets.ts` contains reusable motion values.
- `frontend/src/mocks/` — legacy fixtures retained for isolated development tests; live screens use API data.
- `frontend/mobile/` — Expo Go client.
- `backend/app/endpoint/v1/` — FastAPI routers grouped by feature; `backend/app/main.py` composes the versioned API.

## Run the web application

From the repository root:

```bash
npm install
npm run dev
```

Open `http://localhost:5173`. To point the web client at a different API, set `VITE_API_URL` (include the `/api` prefix), for example `http://localhost:8000/api`.

## Run the backend

Create `backend/.env` from `backend/.env.example`, configure PostgreSQL, then start the API from the repository root:

```bash
python -m pip install -r backend/requirements.txt
uvicorn app.main:app --reload --app-dir backend
```

The API health endpoint is `http://localhost:8000/api/health`; OpenAPI docs are at `http://localhost:8000/docs`. Docker Compose is also available with `docker compose up --build`.

### Run the database and API with Docker Compose

From PowerShell at the repository root:

```powershell
Copy-Item .env.example .env
docker compose up --build -d
docker compose ps
Invoke-RestMethod http://localhost:8000/api/health
```

Compose starts PostgreSQL and the API; run the web UI separately with `npm run dev`. The API container is marked healthy only after its database-backed health check succeeds. Keep the named database volume when restarting; do not use `docker compose down -v` if you need to preserve local data.

For local development only, the seeded administrator signs in at `http://localhost:5173/admin/login` with `admin@workerconnect.local` / `ChangeMe123!`. The development customer and worker accounts use `customer.test@workerconnect.local` / `CustomerTest123!` and `worker.test@workerconnect.local` / `WorkerTest123!`. These defaults are for local testing only; set your own credentials in `.env` before exposing the app or using production data. Existing accounts in a persisted database keep their saved credentials.

## Expo Go

See [`frontend/mobile/README.md`](frontend/mobile/README.md). Set the mobile app's API URL to the development computer's LAN address before scanning its Expo QR code.

## Checks

```bash
npm run build
npm run test:e2e
```

Playwright covers responsive layouts at 360, 768 and 1280 pixels, scheduled and instant booking, manual and GPS location filtering, worker availability and request acceptance/cancellation, itemized extra-charge approval, customer rescheduling/cancellation, booking sharing, weekly/monthly earnings exports, profile/address editing, account setup, user and administrator sign-in, free service management, saved theme/reduced motion, support navigation, and a throttled 3G production preview.

Customers can select a scheduled or instant booking and attach a manually entered service address, saved address, or optional GPS coordinates. Service discovery accepts a typed area or GPS coordinates. Approved workers can switch Online or Offline; only online, active, approved workers whose service categories match the booking receive offers. The first worker to accept withdraws competing offers. A worker can cancel an accepted booking before travel, which notifies the customer and sends the request to eligible replacements. Booking creation notifies the customer and opens their bookings list. Agency administrators can mark services free; those bookings do not enter payment checkout.

After a booking is completed, customers can submit one 1–5 star review with an optional comment and start another booking for the same service from the booking details.

During an in-progress job, workers can submit itemized material and labour charges from the booking status page. Customers must approve or reject each request; only approved charges contribute to the booking total and final invoice.

Customers can reschedule pending or agency-assigned bookings, or cancel before a professional starts travelling, with a required reason. The currently configured cancellation and rescheduling fees are ₹0. Final invoices itemize the service, approved extras, and ₹0 platform fee; refund state is shown with payment status. Customers can also share a booking summary, including its current arrival status, through the device share sheet.

Workers can review customer access notes in booking details, see job start/finish timestamps and elapsed work time, and download weekly or monthly CSV earnings reports. Reports include only completed jobs with verified paid status; job completion by itself does not count as income.

The web app is branded Daily Utility. It uses a back control with route-specific fallback navigation on desktop and mobile, and worker navigation exposes Home, Requests, History, Alerts, and Profile.

The notification center reads the signed-in user's stored booking/account events, refreshes the unread badge every 30 seconds while the app is visible, and supports marking individual or all notifications as read. Agency account management supports soft deactivation/reactivation with an audit reason; self-deactivation and accounts with active bookings are blocked.

GitHub Actions runs the desktop/mobile Playwright suite, including its axe accessibility check, on pushes, pull requests, manual dispatch, and weekly; backend syntax compilation runs alongside it.

## Integrations

- Development OTP codes are logged by the API. Configure a real SMS provider for delivery outside development.
- Development-only email/password test accounts can be enabled by the API configuration; they are disabled in production.
- Set `AI_BASE_URL`, `AI_MODEL` and (where required) `AI_API_KEY` in the backend environment to enable AI search and the LangGraph support workflow at `/api/ai/chat`. The key remains server side; if no model is configured, support uses a safe non-AI help response and local page shortcuts.
- Speech input/output uses browser-provided Web Speech APIs and depends on browser support and microphone permission.
- Customer invoice checkout offers Cash or Razorpay-secured online payment in INR. A customer can confirm cash only after handing it to the professional; Razorpay online payments are marked paid only by a verified `payment.captured` webhook, never by the browser callback or worker completion status. Agency users can initiate idempotent partial/full online refunds, with invoice status updated only after Razorpay confirmation. Keep keys in backend secrets and start with test credentials. Live keys are rejected unless `RAZORPAY_LIVE_PAYMENTS_ENABLED=true`. Automated cancellation-based refund rules and dispute handling are not implemented.
- Workers explicitly start/stop continuous browser geolocation sharing while viewing an active booking; updates use the existing authenticated live-location channel and customers see them over WebSocket. Location sharing requires browser permission and HTTPS outside localhost. OpenStreetMap is the default map (`VITE_MAP_PROVIDER=openstreetmap`). To use Google Maps, set `VITE_MAP_PROVIDER=google` and a domain-restricted `VITE_GOOGLE_MAPS_EMBED_API_KEY`; the key is public in the browser bundle and must be restricted in the provider console. Google directions/ETA opens externally when Google Maps is selected. OSM currently shows the shared marker; it does not calculate an ETA.
- Customers can edit their profile and manage saved service addresses manually or with an explicitly requested GPS pin. The street address remains manually entered or confirmed, and GPS coordinates are not sent to a reverse-geocoding provider. Workers can edit their service area text and optionally save a manual or GPS profile pin; that pin is private and is not included in public worker listings.
- Worker identity documents are private uploads (PDF/JPG/PNG, up to 5 MB). Workers can list and delete their own files; agency users can download or delete them through authenticated routes. The local upload directory is not encrypted by the application. Production deployments must use private, encrypted storage and define a retention/deletion policy appropriate to local law before accepting real identity documents. No OCR vendor is configured.

## Coimbatore sample directory

`backend/app/data/coimbatore_sample_providers.json` is a privacy-filtered import from the supplied 250-row Coimbatore workbook. The API exposes it through `GET /api/sample-providers` with category, region, availability and text filters. The website shows sample prices, ratings and availability in a separate directory. Workbook dummy contact numbers are omitted. Sample addresses, provider names, availability and ratings are illustrative. These records are labeled as sample profiles, are not verified and cannot be booked.

## Remaining integrations and operational work

Routed ETA, outbound notification channels, encrypted document storage and retention enforcement, cancellation/rescheduling/dispute policy, and OCR (optional) remain future work. Agency service management, account deactivation/reactivation with audit logs, worker-document review/deletion, live location display, Razorpay checkout/webhook verification and agency refund management, invoice status/PDF, and automated axe checks are available. GitHub Actions now runs browser/accessibility checks weekly and on code changes.
