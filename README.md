# Daily Utility

Daily Utility is a full-stack local home-service booking marketplace connecting customers with verified service professionals and agencies. Its web & mobile UI is built with React 18, TypeScript, Vite, Tailwind CSS, and Capacitor Android, backed by FastAPI and PostgreSQL.

## Core Marketplace Focus

Daily Utility focuses exclusively on direct service bookings, smart worker matching, live location tracking, direct Razorpay/cash payments, digital e-invoices, before/after work verification, AI bilingual search (Tamil & English), AI photo issue suggestions, and worker/agency/admin management.

By design, Care subscriptions, Loyalty/Rewards points, Customer/Worker Wallets, and Emergency SOS are excluded across frontend routes, backend APIs, and database tables.

## Prerequisites

- Docker Desktop with the Docker Compose v2 plugin.
- Node.js 22 or newer and npm (Node.js 24+ recommended for Capacitor CLI 9).
- Python 3.11 or newer if running the FastAPI backend directly outside Docker.

## Repository Structure

- `frontend/` — React 18, TypeScript, Vite web application with Light/Dark themes, dynamic floating circular service categories, multi-service cart, AI voice/image search, worker payout & leave/portfolio panels, and admin analytics.
- `frontend/src/tokens/tokens.json` — centralized Light & Dark design tokens (`npm run build` generates CSS variables into `frontend/src/tokens/tokens.css`).
- `backend/` — FastAPI modular API (`backend/app/endpoint/v1/`) with PostgreSQL models, Alembic migrations, Razorpay webhooks/refunds, WebSocket live tracking, and AI endpoints.
- `android/` — Capacitor Android project configured with Internet, Location, Camera, Microphone, Notification permissions, and `dailyutility://` deep links.
- `.github/workflows/` — Automated CI/CD pipelines (`quality.yml` and `android-release.yml`).

## Development Setup

### 1. Run PostgreSQL & Backend with Docker Compose

From the repository root:

```powershell
Copy-Item .env.example .env
docker compose up --build -d db api
```

Check API health at `http://localhost:8002/api/health` and OpenAPI docs at `http://localhost:8002/docs`.

### 2. Run the Web Frontend

```powershell
npm install
npm run dev
```

Open `http://localhost:5173`. Set `VITE_API_URL=http://localhost:8002/api` in root `.env` if needed.

### 3. Run the Backend Directly (Optional, outside Docker)

```powershell
python -m pip install -r backend/requirements.txt
cd backend
alembic upgrade head
uvicorn app.main:app --reload --port 8001
```

## Production Docker Deployment & HTTPS

To build and launch the full stack (`db` PostgreSQL 16 + `api` FastAPI + `web` Nginx frontend):

```powershell
Copy-Item .env.example .env
# Update JWT_SECRET, ADMIN_PASSWORD, POSTGRES_PASSWORD, and Razorpay/AI secrets in .env
docker compose up --build -d
```

- Web app is served on `http://localhost:8081` (configurable via `WEB_PORT`), proxying `/api/*` and WebSocket connections directly to the FastAPI container (`http://api:8000`).
- **HTTPS**: Terminate TLS in front of port `8080` using a reverse proxy (Caddy, Nginx with Certbot/Let's Encrypt, or a cloud load balancer) forwarding `X-Forwarded-Proto: https` and WebSocket `Upgrade` headers. Ensure `CORS_ORIGINS` includes your HTTPS domain.

## Database Migrations & Backup Instructions

### Running Migrations

```powershell
cd backend
alembic upgrade head
```

Migrations include `0001_initial` and `0002_marketplace_enhancements` (which adds category/subcategory, multi-service booking items, worker leaves/portfolio/bank accounts/payouts, before/after work photos, complaints, branches, campaigns, and cleans up any legacy Care/Rewards/Wallet tables).

### Backing Up & Restoring PostgreSQL

```powershell
# Backup
docker compose exec -T db pg_dump -U worker_connect -Fc wrkconnect > daily_utility_backup.dump

# Restore
Get-Content daily_utility_backup.dump -Raw | docker compose exec -T db pg_restore -U worker_connect -d wrkconnect --clean --if-exists
```

## Testing & Verification

### Backend Tests (`pytest`)

```powershell
$env:PYTHONPATH="backend"
python -m pytest backend/tests -v
```

### Frontend Build & End-to-End Tests

```powershell
npm run build
npm run test:e2e
```

## Seeded Local Development Accounts

When `SEED_TEST_ACCOUNTS=true` (local development only):
- **Agency Admin** (`/admin/login`): `admin@workerconnect.local` / `ChangeMe123!`
- **Customer** (`/login`): `customer.test@workerconnect.local` / `CustomerTest123!`
- **Worker** (`/login`): `worker.test@workerconnect.local` / `WorkerTest123!`
