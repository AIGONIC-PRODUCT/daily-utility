# BOW — Aigonic AI Agent Orchestrator

**BOW** is the FastAPI + LangGraph AI agent service for Aigonic (Worker Connect). It handles voice and text user interactions, hydrates verified user/domain context, enforces Human-in-the-Loop (HITL) booking confirmations, persists conversation checkpoints and user memory in PostgreSQL, and invokes tools on the standalone **MCP Server**.

For full architecture diagrams and implementation details, see [../doc/BOW_TECHNICAL_DOCUMENT.md](../doc/BOW_TECHNICAL_DOCUMENT.md).

## Folder Structure

```text
bow/
├── main.py                    # FastAPI app entrypoint and lifespan manager
├── config/                    # Settings, SQLAlchemy DB, Gemini LLM, Logfire/LangSmith config
├── features/
│   ├── auth/                  # Bearer extraction & BOW -> MCP service token minting
│   ├── mcp_bridge/            # Resilient pooled MCP client, token exchange, and /mcp/* routes
│   ├── agent/                 # LangGraph workflow, Postgres checkpointer, memory, fast-path router, REST/WS routes
│   └── health/                # /health endpoint (DB, checkpointer, MCP status)
└── tests/
    ├── test_agent.py          # Agent workflow, Postgres checkpoint restart, fast-path, WS, fallback tests
    └── test_integration.py    # End-to-end auth, tenant isolation, session, DB, tracing, latency tests
```

## Prerequisites

- **Python 3.12+** and **[`uv`](https://docs.astral.sh/uv/)**
- **PostgreSQL 16+** running locally with the `wrkconnect` database
- **Backend API** (`../backend`) running on `http://127.0.0.1:8000`
- **MCP Server** (`../mcp`) running on `http://127.0.0.1:8001/mcp`

## Setup Guide

### 1. Apply Database Migrations (from Backend)
Backend owns all application schema and Alembic migrations (including `agent_pending_actions` and `agent_user_memories`):
```bash
cd ../backend
uv sync
uv run alembic upgrade head
```

### 2. Install BOW Dependencies & Browser Runtime
```bash
cd ../bow
uv sync
uv run playwright install chromium
```
*(Or using pip inside an activated virtual environment: `pip install -r requirements.txt && playwright install chromium`.)*

### 3. Configure Environment Variables
Copy `.env.example` to `.env` and fill in your values:
```bash
cp .env.example .env
```

Required environment variables:
- **LLM / Gemini**: `GEMINI_API_KEY`, `GEMINI_MODEL` (use a `generateContent`-compatible model for text/tool orchestration)
- **Service URLs & Ports**: `HOST=0.0.0.0`, `PORT=8002`, `BACKEND_URL=http://127.0.0.1:8000`, `MCP_SERVER_URL=http://127.0.0.1:8001/mcp`
- **Shared Auth Secrets** *(must match `backend/.env` and `mcp/.env`)*: `JWT_SECRET` (recommended >= 32 bytes), `SERVICE_AUTH_SECRET`
- **Database**: `DATABASE_URL=postgresql://postgres@localhost:5432/wrkconnect`
- **Observability**: `LOGFIRE_TOKEN`, `LOGFIRE_SERVICE_NAME=Aigonic-daily-utility`, `LOGFIRE_SERVICE_VERSION=1.0.0`, and optional `LANGCHAIN_TRACING_V2` / `LANGCHAIN_API_KEY` / `LANGCHAIN_PROJECT=bow`

## Running the Full Stack (Startup Order)

Start each service in its own terminal:
1. **Backend (`:8000`)**:
   ```bash
   cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
2. **MCP Server (`:8001`)**:
   ```bash
   cd mcp && uv run python main.py
   ```
3. **BOW Agent (`:8002`)**:
   ```bash
   cd bow && uv run python main.py
   ```

Verify BOW health:
```bash
curl -s http://127.0.0.1:8002/health
```
Expected healthy output reports `"status": "ok"`, `"database": "connected"`, `"checkpointer": "postgres"`, and `"mcp": {"reachable": true, ...}`.

## Key Endpoints

- `GET /health` — Reports DB connectivity, active checkpointer (`postgres` or `memory`), and MCP server health.
- `POST /agent/chat` — Voice/text message endpoint (`message`, `thread_id`, `mode`, `location`).
- `POST /agent/confirm` — Approve or reject a pending HITL action (`thread_id`, `action_id`, `decision`).
- `GET /agent/threads/{thread_id}` — Inspect checkpoint message count and pending confirmation state.
- `WS /agent/ws` — Real-time WebSocket for Android voice/text streaming (supports `Authorization` header or first-frame `auth`, `ping`, and `barge_in`).
- `GET /mcp/tools` — Lists the authenticated MCP tool catalog.
- `POST /mcp/call` — Direct authenticated bridge. Booking/job actions covered by BOW's confirmation gate return `409`; start those through `/agent/chat` so BOW can persist and require confirmation.

## Running Tests

```bash
cd bow
uv run python tests/test_agent.py
uv run python tests/test_integration.py
```

## Setup Support & Troubleshooting

| Symptom | Likely Cause | Resolution |
| --- | --- | --- |
| `GET /health` shows `"status": "degraded"` and `"mcp": {"reachable": false}` | MCP Server is not running or `MCP_SERVER_URL` port mismatches | Start `mcp` (`cd mcp && uv run python main.py`) and verify `MCP_SERVER_URL=http://127.0.0.1:8001/mcp` in `bow/.env`. |
| `GET /health` shows `"checkpointer": "memory"` | PostgreSQL unreachable or `DATABASE_URL` invalid | Start PostgreSQL, verify `DATABASE_URL` in `bow/.env`, and run `cd backend && uv run alembic upgrade head`. |
| `401 Invalid or expired access token` or `MCP rejected user credentials` | Mismatched `JWT_SECRET` or `SERVICE_AUTH_SECRET` | Ensure `JWT_SECRET` and `SERVICE_AUTH_SECRET` match identically across `backend/.env`, `bow/.env`, and `mcp/.env`. |
| `AgentResponse.status == "degraded"` on LLM turns | Invalid/whitespace in `GEMINI_API_KEY` or unsupported `GEMINI_MODEL` for `:generateContent` | Remove any spaces/typos in `GEMINI_API_KEY` and set `GEMINI_MODEL` to a `generateContent`-supported Gemini model. |
| `Address already in use` on port `8002` | Another process is bound to `PORT` | Check listening ports (`ss -tlnp \| grep 8002`) or adjust `PORT` in `bow/.env` (keep `8000` for Backend, `8001` for MCP). |
