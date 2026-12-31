# Daily Utility

Daily Utility is a service-booking app. The Android app packages the React frontend with Capacitor. Backend, BOW, MCP, PostgreSQL, Redis, and the ARQ worker run as server-side services.

## Prerequisites

- Node.js 24 and npm
- Python 3.12 for running Python services outside Docker
- Docker Engine and Docker Compose for the full local server stack
- Java 21 and Android SDK only when building the APK locally
- A PostgreSQL database reachable by the services

## Local development without Docker

This runs the four app services as separate local processes. PostgreSQL must already be running and reachable at the `DATABASE_URL` values in `backend/.env`, `bow/.env`, and `mcp/.env`. The backend can run without Redis locally by setting `REDIS_ENABLED=false` in `backend/.env`; queued jobs and Redis caching are then disabled.

Copy and configure the service environments:

```bash
cp frontend/.env.example frontend/.env
cp backend/.env.example backend/.env
cp bow/.env.example bow/.env
cp mcp/.env.example mcp/.env
```

Set each `DATABASE_URL` to your local PostgreSQL database. Set the same `JWT_SECRET`, `JWT_ISSUER`, and `SERVICE_AUTH_SECRET` in backend, BOW, and MCP environment files. For local service calls, keep these URLs:

- Backend: `BOW_URL=http://127.0.0.1:8002`
- BOW: `BACKEND_URL=http://127.0.0.1:8000` and `MCP_SERVER_URL=http://127.0.0.1:8001/mcp`
- MCP: `BACKEND_URL=http://127.0.0.1:8000`
- Frontend: `VITE_API_URL=/api` and `VITE_API_PROXY_TARGET=http://127.0.0.1:8000`

Install Python dependencies once:

```bash
python3.12 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
python3.12 -m venv mcp/.venv
mcp/.venv/bin/pip install -r mcp/requirements.txt
python3.12 -m venv bow/.venv
bow/.venv/bin/pip install -r bow/requirements.txt
```

Then start each service in its own terminal, from the repository root:

**Terminal 1 — Backend API (port 8000)**

```bash
cd backend && .venv/bin/python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

**Terminal 2 — MCP (port 8001)**

```bash
cd mcp && .venv/bin/python main.py
```

**Terminal 3 — BOW (port 8002)**

```bash
cd bow && .venv/bin/python main.py
```

**Terminal 4 — Frontend (Vite, normally port 5173)**

```bash
npm ci
npm run dev
```

If the frontend port is already occupied, Vite selects the next available port and prints the local URL. Check service health at `http://127.0.0.1:8000/api/health`, `http://127.0.0.1:8001/health`, and `http://127.0.0.1:8002/health`.

## Local frontend development

```bash
npm ci
cp frontend/.env.example frontend/.env
npm run dev
```

The Vite dev server uses `VITE_API_URL=/api` and proxies API requests to `VITE_API_PROXY_TARGET`. The example points to `http://127.0.0.1:8001`, the host port exposed by the Compose API service. You can run the frontend alone against another backend by changing `VITE_API_PROXY_TARGET` in `frontend/.env`.

## Local backend, BOW, and MCP stack

Compose expects an existing PostgreSQL database on an external Docker network. Set up that database first, then:

```bash
cp .env.example .env
cp backend/.env.example backend/.env
cp bow/.env.example bow/.env
cp mcp/.env.example mcp/.env
```

Edit the root `.env` and set `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `POSTGRES_HOST` to match your database. The default network is `daily_utility_web_default`; set `POSTGRES_DOCKER_NETWORK` to the network your database container uses. Generate strong local `JWT_SECRET` and `SERVICE_AUTH_SECRET` values and keep them identical across the root, backend, BOW, and MCP environment files. Set `GEMINI_API_KEY` in `bow/.env` if you want LLM-powered assistant responses.

Start the services:

```bash
docker compose up --build -d
```

Compose starts the API, Redis, ARQ worker, MCP, and BOW. The frontend is run separately with `npm run dev`. The API is available from the host at `http://127.0.0.1:8001`. Inside the Compose network, BOW is `http://bow:8002` and MCP is `http://mcp:8001`; their health paths are `/health`. BOW and MCP ports are not published to the host by default.

To stop the services:

```bash
docker compose down
```

Compose keeps PostgreSQL external; it does not create or migrate a PostgreSQL container. The API container runs the repository's safe migration startup script.

## Production service wiring

Set these URL values in the named deployment environments:

| Setting location | Name | Value |
| --- | --- | --- |
| GitHub Actions repository variable | `VITE_API_URL` | `https://daily-utility-pi.vercel.app/api` |
| Backend deployment | `BOW_URL` | `https://daily-utility-bow.vercel.app` |
| BOW deployment | `BACKEND_URL` | `https://daily-utility-pi.vercel.app` |
| BOW deployment | `MCP_SERVER_URL` | `https://daily-utility-lv7r.vercel.app/mcp` |
| MCP deployment | `BACKEND_URL` | `https://daily-utility-pi.vercel.app` |

`BACKEND_URL` is the backend origin without `/api`. The Android app calls the backend directly, so the backend must be publicly reachable over HTTPS; do not put a Vercel bypass secret in the app. Backend API routes still require normal app authentication. If BOW or MCP is behind Vercel Deployment Protection, enable Protection Bypass for Automation and set the BOW project's bypass secret as `BOW_VERCEL_PROTECTION_BYPASS_SECRET` in the backend deployment, and the MCP project's bypass secret as `MCP_VERCEL_PROTECTION_BYPASS_SECRET` in the BOW deployment. Leave these settings empty for local development. Configure matching production `JWT_SECRET`, `JWT_ISSUER`, and `SERVICE_AUTH_SECRET` values for backend, BOW, and MCP.

The backend must also have a production PostgreSQL URL and suitable database permissions. Set `GEMINI_API_KEY` for BOW if assistant LLM responses are required. The URLs must return the app's API responses directly, not Vercel's login redirect.

## Android APK release

A push to `main` or `master` builds a signed APK and publishes a versioned GitHub Release. The APK version is `1.0.<GitHub run number>`. Configure the `VITE_API_URL` repository variable above and these repository secrets:

- `ANDROID_KEYSTORE_BASE64`
- `ANDROID_KEYSTORE_PASSWORD`
- `ANDROID_KEY_ALIAS`
- `ANDROID_KEY_PASSWORD`

To build locally, install Node.js 24, Java 21, and the Android SDK, then run:

```bash
npm ci
VITE_API_URL=https://daily-utility-pi.vercel.app/api npm run android:sync
cd android
./gradlew assembleRelease
```

Local Gradle release signing also requires the Android signing environment values expected by `android/app/build.gradle`. The GitHub workflow creates a signed APK and a versioned GitHub Release; it does not build an AAB, upload to Google Play, or deploy server services. GitHub also provides source-code ZIP and tar.gz downloads for each release.

## Environment files

- Root `.env.example`: shared Docker Compose database and service-auth values.
- `frontend/.env.example`: local Vite API proxy and optional map settings.
- `backend/.env.example`: standalone backend settings and optional integrations.
- `bow/.env.example`: assistant model, backend/MCP URLs, auth, and database settings.
- `mcp/.env.example`: MCP server, backend URL, auth, and database settings.

Copy examples to ignored `.env` files and replace placeholders before running services. Do not commit secrets or include Vercel bypass secrets in frontend or Android environment files.

## Technical documents

- [Overall architecture](docs/ARCHITECTURE.md)
- [Frontend](docs/FRONTEND.md)
- [Backend](docs/BACKEND.md)
- [Database](docs/DATABASE.md)
- [BOW](docs/BOW_TECHNICAL_DOCUMENT.md)
- [MCP](docs/MCP_TECHNICAL_DOCUMENT.md)
