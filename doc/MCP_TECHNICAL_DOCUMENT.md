# MCP Server Technical Document

## 1. Overview

The **MCP Server** (`mcp/`) is an independent **FastMCP** (`fastmcp==4.2.9`, `mcp==2.3.0`) HTTP server exposing Aigonic home-service discovery and booking tools to **BOW** over the Model Context Protocol (`Streamable HTTP` transport).

Core architectural principles:
- **Independent Process & Port**: Runs separately from Backend (`:8000`) and BOW (`:8002`) on port `8001` (`/mcp`).
- **Stateless HTTP Transport (`stateless_http=True`)**: Tools are stateless per request, eliminating broken server-side MCP session IDs when the MCP server restarts.
- **Zero-Trust Auth & Tenant Isolation**: Every `/mcp` request requires both a valid delegated user JWT (`aud="aigonic-mcp"`) and a valid service-to-service `X-Service-Token` (`iss="aigonic-bow"`, `aud="aigonic-mcp"`). Tools never accept `user_id` or `organization_id` from caller arguments.
- **Clear Database Ownership**: Backend remains the sole owner of PostgreSQL schema and Alembic migrations. MCP executes zero migrations and zero duplicate ORM models—using lazy SQLAlchemy `MetaData.reflect()` for read-only catalog queries and calling Backend HTTP APIs for all booking reads/writes.

---

## 2. Feature-Based Project Structure

```text
mcp/
├── main.py                              # FastMCP initialization, lifespan pools, stateless HTTP ASGI app + AuthASGIMiddleware
├── pyproject.toml                       # uv project metadata (name="mcp-server" to avoid shadowing upstream 'mcp')
├── .env.example                         # Environment template (no secrets)
├── config/
│   ├── __init__.py                      # init_config() and config exports
│   ├── settings.py                      # Pydantic Settings (bow/.env infra defaults + mcp/.env overrides)
│   ├── database.py                      # SQLAlchemy read-only connection pool (engine, SessionLocal)
│   └── observability.py                 # Logfire config (MCP_LOGFIRE_SERVICE_NAME), Starlette/HTTPX/SQLAlchemy tracing
└── features/
    ├── auth/
    │   ├── __init__.py
    │   └── security.py                  # AuthenticatedPrincipal, AuthASGIMiddleware, JWT & X-Service-Token checks
    ├── backend_proxy/
    │   ├── __init__.py
    │   └── client.py                    # Shared pooled httpx.AsyncClient, W3C traceparent injection, backend_request()
    ├── catalog/
    │   ├── __init__.py
    │   ├── repository.py                # Lazy MetaData.reflect() single-query catalog + approved professionals lookup
    │   └── tools.py                     # find_services_and_professionals MCP tool
    ├── bookings/
    │   ├── __init__.py
    │   └── tools.py                     # get_user_addresses, plan_booking_context, list_my_bookings, get_booking_details, create/update/cancel_booking
    └── health/
        ├── __init__.py
        └── routes.py                    # GET /health route (PostgreSQL + Backend connectivity check)
```

---

## 3. Request, Auth & Tracing Flow

```mermaid
sequenceDiagram
    participant BOW as "BOW (Aigonic-daily-utility)"
    participant MCP as "MCP Server (Aigonic-mcp :8001)"
    participant BE as "Backend (Aigonic-backend :8000)"
    participant PG as "PostgreSQL (wrkconnect)"

    BOW->>MCP: POST /mcp (Bearer mcp_token + X-Service-Token + traceparent)
    MCP->>MCP: AuthASGIMiddleware validates X-Service-Token & mcp_token
    alt Read-only catalog search
        MCP->>PG: Single reflected SQL JOIN (services + reviews + worker_profiles + users)
        PG-->>MCP: Services & approved professionals
    else Booking / Address operation
        MCP->>BE: Pooled httpx.AsyncClient (Bearer mcp_token + mcp->backend X-Service-Token + traceparent + Idempotency-Key)
        BE->>BE: Validates X-Service-Token + mcp_token + user/org ownership
        BE->>PG: Transactional SQL (SELECT ... FOR UPDATE / IdempotencyRecord)
        PG-->>BE: Committed row
        BE-->>MCP: JSON response
    end
    MCP-->>BOW: MCP Tool result
```

---

## 4. Security & Authentication (`features/auth/security.py`)

1. **`AuthASGIMiddleware`**: Wraps the FastMCP Starlette ASGI app and exempts `/health`. All requests to `/mcp` must pass `authenticate_headers()` before FastMCP dispatches any method (`tools/list`, `tools/call`). Invalid or missing credentials return HTTP `401 Unauthorized`.
2. **Service-to-Service Verification (`verify_service_token`)**: Always validates `X-Service-Token` (`HS256`, `iss="aigonic-bow"`, `aud="aigonic-mcp"`, required `exp`, `sub`, `iss`, `aud`). Missing `SERVICE_AUTH_SECRET` fails closed.
3. **Delegated User JWT Verification (`verify_user_bearer_token`)**: Validates `Authorization: Bearer <token>` (`HS256`, `iss="aigonic-backend"`, `aud="aigonic-mcp"`, required `exp`, `sub`, `iss`, `aud`, `role`), returning an `AuthenticatedPrincipal` dataclass.
4. **Outbound MCP → Backend Service Token (`create_mcp_to_backend_service_token`)**: Mints a 60-second service JWT (`iss="aigonic-mcp"`, `aud="aigonic-api"`) forwarded alongside the user's `mcp_token` when calling Backend APIs. Backend rejects `mcp_token` if `X-Service-Token` is absent or invalid.
5. **No Secret Logging**: `capture_headers=False` is enforced on Starlette and HTTPX instrumentation, and tool logs only emit `user_id`, `booking_code`, `tool`, and `latency_ms`.

---

## 5. MCP Tool Reference

All tools enforce `require_authenticated_principal()` internally and derive identity solely from the verified JWT.

| Tool Name | Feature Module | Execution Path | Purpose |
| --- | --- | --- | --- |
| `find_services_and_professionals` | `features/catalog` | Direct read-only SQLAlchemy reflected JOIN | Searches active services (with review averages/counts) and approved matching professionals in one DB query. |
| `get_user_addresses` | `features/bookings` | Backend `GET /api/addresses` | Lists saved addresses for the signed-in customer. |
| `plan_booking_context` | `features/bookings` | `asyncio.gather` (DB catalog + Backend `/api/addresses`) | Coarse-grained voice-optimized tool returning matching services, professionals, and saved addresses in a single MCP round-trip. |
| `list_my_bookings` | `features/bookings` | Backend `GET /api/bookings` | Lists bookings filtered by user role and `organization_id`, with optional `status_filter`. |
| `get_booking_details` | `features/bookings` | Backend `GET /api/bookings/{booking_id}` | Retrieves booking details with user ownership & organization enforcement. |
| `get_booking_status` | `features/bookings` | Backend `GET /api/bookings/{booking_id}` | Returns booking lifecycle, OTP, payment, and next-step status. |
| `create_booking` | `features/bookings` | Backend `POST /api/bookings` | Creates a booking (`service_id`, `scheduled_at`, `address`, `instructions`) forwarding `Idempotency-Key` to prevent duplicates on retry. |
| `update_booking` | `features/bookings` | Backend `PATCH /api/bookings/{booking_id}` | Updates `scheduled_at`, `address`, or `instructions` for pending/assigned bookings owned by the customer. |
| `cancel_booking` | `features/bookings` | Backend `POST /api/bookings/{booking_id}/cancel` | Cancels an eligible booking transactionally (`pending`, `assigned`, or `accepted`). |
| `reschedule_booking` | `features/bookings` | Backend `PATCH /api/bookings/{booking_id}/reschedule` | Requests an eligible booking reschedule. |
| `get_my_jobs` | `features/bookings` | Backend `GET /api/worker/dashboard` | Lists worker offers/jobs and worker dashboard summary. |
| `accept_job`, `reject_job` | `features/bookings` | Backend booking accept/reject endpoints | Accepts or declines a worker job assignment. |
| `update_job_status` | `features/bookings` | Backend booking status or OTP endpoint | Advances worker job status and validates OTP when supplied. |
| `set_worker_availability` | `features/bookings` | Backend `PATCH /api/worker/availability` | Changes the authenticated worker's availability. |
| `get_worker_location` | `features/bookings` | Backend `GET /api/bookings/{booking_id}/location` | Retrieves available worker tracking details for a booking. |
| `request_additional_charge`, `decide_additional_charge` | `features/bookings` | Backend charge create/decision endpoints | Creates a worker charge request or records the customer's decision. |
| `get_payment_status` | `features/bookings` | Backend `GET /api/payments/{booking_id}` | Reads payment state for an accessible booking. |
| `get_invoice` | `features/bookings` | Backend `GET /api/invoices/{booking_id}` | Reads the invoice for an accessible booking. |
| `review_worker` | `features/bookings` | Backend `POST /api/bookings/{booking_id}/review` | Submits a customer rating and optional comment. |
| `get_booking_messages`, `send_booking_message` | `features/bookings` | Backend booking message endpoints | Reads or sends booking chat messages. |
| `add_work_photo`, `get_work_photos` | `features/bookings` | Backend booking work-photo endpoints | Uploads or lists before/after job photos. |
| `complete_job` | `features/bookings` | Backend `POST /api/bookings/{booking_id}/verify-otp` | Completes a worker job using its completion OTP. |
| `get_earnings_summary` | `features/bookings` | Backend `GET /api/worker/payouts` | Returns worker payout and earnings summary for a selected period. |

---

## 6. Operational Health & Performance

- **`GET /health`** (`features/health/routes.py`): Checks PostgreSQL (`SELECT 1`) and Backend (`/api/health`) reachability. Returns HTTP `200` (`"status": "ok"` or `"degraded"` if Backend is down) or `503` if PostgreSQL is unavailable.
- **Pooled Backend Proxy** (`features/backend_proxy/client.py`): Reuses a single `httpx.AsyncClient` (`max_connections=50`, `max_keepalive_connections=20`, `connect=3.0s`, `timeout=15.0s`), closed cleanly in `mcp_lifespan` on shutdown.
- **Thread-Pool Isolation**: Synchronous SQLAlchemy catalog and health queries execute inside `anyio.to_thread.run_sync(...)` so the async event loop stays non-blocking.
- **W3C Trace Context**: Injects active OpenTelemetry `traceparent`/`tracestate` headers (falling back to inbound request headers) on all outbound Backend calls.

---

## 7. Configuration & Environment Variables

Settings in `mcp/config/settings.py` load `../bow/.env` for shared infrastructure defaults and `mcp/.env` for MCP-specific overrides. MCP uses `MCP_LOGFIRE_SERVICE_NAME` (`Aigonic-mcp` default) rather than `LOGFIRE_SERVICE_NAME` so it never accidentally inherits BOW's service name.

Key environment variables:
- `APP_ENV`, `MCP_HOST` (`0.0.0.0`), `MCP_PORT` (`8001`), `MCP_PATH` (`/mcp`)
- `BACKEND_URL` (`http://127.0.0.1:8000`), `BACKEND_CONNECT_TIMEOUT_SECONDS` (`3.0`), `BACKEND_TIMEOUT_SECONDS` (`15.0`)
- `DATABASE_URL`
- `JWT_SECRET`, `JWT_ALGORITHM` (`HS256`), `JWT_ISSUER` (`aigonic-backend`), `MCP_JWT_AUDIENCE` (`aigonic-mcp`), `API_JWT_AUDIENCE` (`aigonic-api`), `SERVICE_AUTH_SECRET`
- `LOGFIRE_TOKEN`, `MCP_LOGFIRE_SERVICE_NAME`, `LOGFIRE_SERVICE_VERSION`
