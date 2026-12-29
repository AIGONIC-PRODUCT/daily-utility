# MCP Server — Aigonic Model Context Protocol Service

The **MCP Server** is a standalone **FastMCP** HTTP server (`stateless_http=True`) that exposes service discovery and booking automation tools for **BOW** and other authorized MCP clients.

For full architecture diagrams, security model, and tool schemas, see [../doc/MCP_TECHNICAL_DOCUMENT.md](../doc/MCP_TECHNICAL_DOCUMENT.md).

## Folder Structure

```text
mcp/
├── main.py                    # FastMCP HTTP server entrypoint, lifespan pools, AuthASGIMiddleware
├── config/                    # Settings (loads bow/.env defaults + mcp/.env), DB pool, Logfire config
└── features/
    ├── auth/                  # Delegated MCP JWT & X-Service-Token verification
    ├── backend_proxy/         # Shared pooled httpx.AsyncClient + W3C traceparent propagation to Backend
    ├── catalog/               # Read-only reflected SQL catalog & approved professionals search
    ├── bookings/              # Address & booking tools routed through Backend HTTP APIs
    └── health/                # /health endpoint (PostgreSQL + Backend status)
```

## Prerequisites

- **Python 3.12+** and **[`uv`](https://docs.astral.sh/uv/)**
- **PostgreSQL 16+** running locally with the `wrkconnect` database initialized by Backend migrations
- **Backend API** (`../backend`) running on `http://127.0.0.1:8000`

## Setup Guide

### 1. Ensure Backend Database Migrations Are Applied
MCP does not run migrations; Backend owns the PostgreSQL schema:
```bash
cd ../backend
uv sync
uv run alembic upgrade head
```

### 2. Install MCP Dependencies
```bash
cd ../mcp
uv sync
```
*(Note: `pyproject.toml` sets `name = "mcp-server"` intentionally so `fastmcp` resolves the upstream PyPI `mcp` package without name shadowing.)*

### 3. Configure Environment Variables
Copy `.env.example` to `.env` and fill in your values:
```bash
cp .env.example .env
```

Required environment variables:
- **HTTP Transport**: `MCP_HOST=0.0.0.0`, `MCP_PORT=8001`, `MCP_PATH=/mcp`
- **Backend Proxy**: `BACKEND_URL=http://127.0.0.1:8000`
- **Database**: `DATABASE_URL=postgresql://postgres@localhost:5432/wrkconnect`
- **Shared Auth Secrets** *(must match `backend/.env` and `bow/.env`)*: `JWT_SECRET` (recommended >= 32 bytes), `JWT_ISSUER=aigonic-backend`, `MCP_JWT_AUDIENCE=aigonic-mcp`, `API_JWT_AUDIENCE=aigonic-api`, `SERVICE_AUTH_SECRET`
- **Observability**: `LOGFIRE_TOKEN`, `MCP_LOGFIRE_SERVICE_NAME=Aigonic-mcp`, `LOGFIRE_SERVICE_VERSION=1.0.0`

## Running the Server

Default port: **`8001`**, MCP endpoint path: **`/mcp`**.

```bash
cd mcp
uv run python main.py
```

Verify MCP health:
```bash
curl -s http://127.0.0.1:8001/health
```
Expected healthy output reports `"status": "ok"`, `"stateless_http": true`, `"database": "connected"`, and `"backend": "connected"`.

## Health & Exposed Tools

- `GET /health` — Unauthenticated health check reporting PostgreSQL and Backend connectivity.
- `POST /mcp` — Authenticated FastMCP Streamable HTTP endpoint (`Authorization: Bearer <mcp_token>` + `X-Service-Token`):
  - `find_services_and_professionals`
  - `plan_booking_context`
  - `get_user_addresses`
  - `list_my_bookings`
  - `get_booking_details`
  - `get_booking_status`
  - `create_booking`
  - `update_booking`
  - `cancel_booking`
  - `reschedule_booking`
  - `get_my_jobs`
  - `accept_job`
  - `reject_job`
  - `update_job_status`
  - `set_worker_availability`
  - `get_worker_location`
  - `request_additional_charge`
  - `decide_additional_charge`
  - `get_payment_status`
  - `get_invoice`
  - `review_worker`
  - `get_booking_messages`
  - `send_booking_message`
  - `add_work_photo`
  - `get_work_photos`
  - `complete_job`
  - `get_earnings_summary`

All MCP requests require both a delegated user JWT and a valid `X-Service-Token`. Missing `SERVICE_AUTH_SECRET` fails closed and prevents authenticated tool calls.

## Setup Support & Troubleshooting

| Symptom | Likely Cause | Resolution |
| --- | --- | --- |
| `GET /health` returns `200` with `"status": "degraded"` and `"backend": "unavailable"` | Backend is not running on `BACKEND_URL` | Start Backend (`cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8000`) and check `BACKEND_URL` in `mcp/.env`. |
| `GET /health` returns `503` with `"database": "unavailable"` | PostgreSQL is stopped or `DATABASE_URL` is wrong | Start PostgreSQL and verify `DATABASE_URL` in `mcp/.env` (or `bow/.env`). |
| `401 Missing X-Service-Token header` or `Invalid or expired MCP access token` | Direct client call without BOW delegation, or secret mismatch | Call MCP through BOW (which exchanges a user token via `/api/auth/mcp-token` and signs `X-Service-Token`) and verify `JWT_SECRET` + `SERVICE_AUTH_SECRET` match Backend and BOW. |
| `No solution found` / package shadowing when running `uv add` | `pyproject.toml` `name` set to `"mcp"` | Keep `name = "mcp-server"` in `mcp/pyproject.toml`. |
| `Address already in use` on port `8001` | Port conflict with another service | Ensure Backend uses `8000`, MCP uses `8001`, and BOW uses `8002`. |
