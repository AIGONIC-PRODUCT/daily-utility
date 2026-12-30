# BOW Technical Document

## 1. Overview

**BOW** (`bow/`) is the stateful AI agent and orchestration service for **Aigonic (Worker Connect)**. It acts as the voice- and text-capable interface between client applications (such as the Android app) and the backend/tool ecosystem (`Backend` and `MCP Server`).

Core capabilities:
- **Voice & Text Dual-Channel Responses**: Every turn returns both `reply` (display text), `spoken_text` (concise, TTS-safe text), and optional structured `ui_card` / `pending_action` payloads.
- **Persistent Stateful Orchestration**: Uses `LangGraph` (`StateGraph`) backed by PostgreSQL (`AsyncPostgresSaver`) and a persistent HITL table (`agent_pending_actions`).
- **Intent & Sentiment Fast-Path Routing**: Sub-millisecond deterministic routing skips unnecessary MCP lookups and LLM calls on greetings, help requests, and active confirmation replies, while adapting prompts for `urgent` and `frustrated` sentiment.
- **Long-Term Verified Memory & TTL Context Caching**: Caches user bookings/addresses for 30s (`ContextCache`) and persists verified user preferences in `agent_user_memories` (`MemoryStore`).
- **Zero-Trust Security**: Exchanges user Bearer tokens for short-lived delegated MCP JWTs (`aud="aigonic-mcp"`) and attaches signed service-to-service `X-Service-Token` headers.
- **Graceful Degradation**: Starts cleanly even when MCP is down and returns MCP-backed service/booking cards if the LLM endpoint is unreachable.

---

## 2. Feature-Based Project Structure

```text
bow/
├── main.py                              # FastAPI app assembly, lifespan startup/shutdown, router mounting
├── pyproject.toml                       # uv project metadata and locked dependencies
├── requirements.txt                     # Exported pip requirements
├── .env.example                         # Environment template (no secrets)
├── config/
│   ├── __init__.py                      # init_config() and exported config helpers
│   ├── settings.py                      # Pydantic Settings (loads bow/.env, normalizes DB URLs)
│   ├── database.py                      # SQLAlchemy engine, SessionLocal, Base, get_db
│   ├── llm.py                           # get_gemini_llm() ChatGoogleGenerativeAI factory
│   └── observability.py                 # LangSmith env sync & Logfire/FastAPI/HTTPX/SQLAlchemy instrumentation
├── features/
│   ├── auth/
│   │   ├── __init__.py
│   │   └── tokens.py                    # extract_bearer_token(), create_bow_service_token()
│   ├── mcp_bridge/
│   │   ├── __init__.py
│   │   ├── client.py                    # BowMCPClient (pooled HTTPX, token exchange cache, retries, health)
│   │   ├── schemas.py                   # ToolCallRequest
│   │   └── routes.py                    # GET /mcp/tools, POST /mcp/call
│   ├── agent/
│   │   ├── __init__.py
│   │   ├── schemas.py                   # AgentChatRequest, AgentConfirmRequest, AgentResponse, UICard, PendingAction
│   │   ├── router.py                    # classify_intent_and_sentiment() fast-path classifier
│   │   ├── checkpointer.py              # CheckpointManager (AsyncPostgresSaver) & PendingActionStore
│   │   ├── memory.py                    # ContextCache (30s TTL) & MemoryStore (agent_user_memories)
│   │   ├── context.py                   # AgentUserContext, build_agent_context(), build_mcp_tools(), build_system_prompt()
│   │   ├── graph.py                     # LangGraph StateGraph, window trimming, HITL confirmation_gate
│   │   ├── formatter.py                 # format_spoken_text(), build_ui_card(), build_degraded_response()
│   │   ├── service.py                   # AgentService orchestration & confirmation execution
│   │   ├── dependencies.py              # FastAPI Depends() providers (get_agent_service, get_authenticated_token, get_agent_context)
│   │   └── routes.py                    # POST /agent/chat, POST /agent/confirm, GET /agent/threads/{thread_id}, WS /agent/ws
│   └── health/
│       ├── __init__.py
│       └── routes.py                    # GET /health (DB, checkpointer, and MCP reachability)
└── tests/
    ├── test_agent.py                    # Agent workflow, Postgres checkpoint restart survival, fast-path, WS, fallback tests
    └── test_integration.py              # End-to-end auth, multi-tenant, session recovery, idempotency, tracing, latency tests
```

---

## 3. Request & Orchestration Architecture

```mermaid
flowchart TD
    Client["Android / Client (Voice or Text)"] -->|"Bearer JWT"| API["BOW FastAPI (/agent/chat, /agent/ws)"]
    API --> Auth["Backend /api/auth/me (Verified user_id & role)"]
    Auth --> Pending["PendingActionStore (PostgreSQL: agent_pending_actions)"]
    Pending --> Router["Intent & Sentiment Router (<1ms)"]

    Router -->|"Pending HITL + yes/no"| Confirm["handle_confirmation() -> MCP Write Tool"]
    Router -->|"Non-urgent greeting/help"| FastPath["LangGraph fast_path_node -> Postgres Checkpoint"]
    Router -->|"Booking / Search / Status / Urgent"| Context["Parallel Context & Memory (ContextCache + MCP + agent_user_memories)"]

    Context --> Graph["LangGraph StateGraph (AsyncPostgresSaver + 20-msg Window)"]
    Graph -->|"Read-only tools"| MCP["MCP Server (:8001/mcp)"]
    Graph -->|"Mutating tool"| Gate["HITL confirmation_gate -> Save PendingAction"]
    Graph -->|"LLM unreachable"| Degraded["build_degraded_response() -> MCP Read Cards"]

    Confirm --> Formatter["Output Formatter (reply + spoken_text + ui_card)"]
    FastPath --> Formatter
    Gate --> Formatter
    Degraded --> Formatter
    Graph -->|"Direct answer"| Formatter
```

---

## 4. Key Subsystems

### 4.1 Intent & Sentiment-Aware Fast-Path Routing (`features/agent/router.py`)
`classify_intent_and_sentiment(message, has_pending_action)` runs deterministically in sub-millisecond time without an extra LLM round-trip:
- **Intents**: `confirm`, `reject`, `greeting`, `help`, `booking_status`, `booking_cancel`, `booking_create`, `service_search`, `general`.
- **Sentiments**: `urgent`, `frustrated`, `positive`, `neutral`.
- **Routing rules**:
  - When `has_pending_action=True` and the message matches approval/rejection phrases, BOW skips LLM & context hydration and executes or rejects the pending action immediately.
  - Non-urgent `greeting` and `help` messages use `fast_path=True` (`needs_full_context=False`), skipping MCP calls and Gemini while still persisting the turn in the PostgreSQL checkpoint via `fast_path_node`.
  - Messages with `urgent` or `frustrated` sentiment (even if prefixed with `"hi"`) bypass the greeting fast-path and inject urgency or empathy instructions into `build_system_prompt()`.

### 4.2 PostgreSQL Checkpointing & Persistent HITL (`features/agent/checkpointer.py`)
- **`CheckpointManager`**: Opens a `psycopg_pool.AsyncConnectionPool` (`autocommit=True`, `prepare_threshold=0`, `row_factory=dict_row`) during FastAPI `lifespan` startup and runs `AsyncPostgresSaver.setup()`. Falls back to `InMemorySaver()` if PostgreSQL is unreachable so BOW never crashes on boot.
- **`PendingActionStore`**: Persists `PendingAction` records in the Backend-managed `agent_pending_actions` table keyed by `{user_id}:{thread_id}`, ensuring pending confirmations survive BOW restarts and cannot leak across users.

### 4.3 Context Caching, Memory & History Windowing (`features/agent/memory.py`, `graph.py`)
- **`ContextCache`**: Caches recent bookings and saved addresses per `user_id` for 30 seconds to minimize repeated MCP calls during multi-turn voice sessions. Invalidated automatically whenever a booking is created, updated, or cancelled.
- **`MemoryStore`**: Reads `agent_user_memories` in parallel with MCP context and writes back only verified booking attributes (`preferred_category`, `preferred_address`, `last_booking_code`) after confirmed tool execution.
- **`trim_message_window()`**: Caps conversation history passed to the LLM at `MAX_HISTORY_MESSAGES = 20`, aligned on a `HumanMessage` boundary so `AIMessage(tool_calls)` and `ToolMessage` pairs are never split.

### 4.4 Human-in-the-Loop (HITL) Safety Gate (`features/agent/graph.py`)
Mutating tools (`create_booking`, `update_booking`, `cancel_booking`) are intercepted by `confirmation_gate_node` before execution:
1. The graph stores a `PendingAction` (`action_id`, `tool_name`, `summary`, `arguments`) and returns `status="awaiting_confirmation"` with a confirmation `UICard`.
2. The user approves or rejects either via `POST /agent/confirm` or by replying `"yes"` / `"confirm"` / `"no"` / `"cancel"` in `/agent/chat` or `/agent/ws`.
3. On approval, `create_booking` receives a stable `idempotency_key` (`bow-{action_id}`) so retries never create duplicate bookings.

### 4.5 Resilient MCP Bridge (`features/mcp_bridge/client.py`)
- **Token Delegation**: Exchanges the user's `aud="aigonic-api"` JWT at `POST {BACKEND_URL}/api/auth/mcp-token` for a 5-minute `aud="aigonic-mcp"` JWT (cached in memory until 30s before expiry) and signs a 60-second `X-Service-Token` (`iss="aigonic-bow"`, `aud="aigonic-mcp"`).
- **Retry Semantics**: Bounded exponential backoff + jitter (`MCP_MAX_RETRIES=2`) on transient network/timeout errors for read-only tools and `idempotency_key`-protected `create_booking`. Non-idempotent `update_booking` and `cancel_booking` are never blindly retried.
- **Event-Loop Safety**: Binds pooled `httpx.AsyncClient` instances to the active `asyncio` event loop.

---

## 5. HTTP & WebSocket API Reference

| Method & Path | Auth | Description |
| --- | --- | --- |
| `GET /health` | None | Reports BOW DB status, checkpointer mode (`postgres` or `memory`), and MCP `/health` status (`ok` or `degraded`). |
| `GET /mcp/tools` | `Authorization: Bearer <user_jwt>` | Lists available tools from the MCP server. |
| `POST /mcp/call` | `Authorization: Bearer <user_jwt>` | Directly invokes MCP tools (`tool_name`, `arguments`). Booking/job actions covered by the confirmation gate return `409` and must be started through `/agent/chat` to use persisted confirmation. Caller-supplied `user_id` and `organization_id` are stripped. |
| `POST /agent/chat` | `Authorization: Bearer <user_jwt>` | Sends a `text` or `voice` message (`message`, optional `thread_id`, `mode`, `location`). Returns `AgentResponse`. |
| `POST /agent/confirm` | `Authorization: Bearer <user_jwt>` | Approves or rejects a `pending_action` (`thread_id`, `action_id`, `decision`). |
| `GET /agent/threads/{thread_id}` | `Authorization: Bearer <user_jwt>` | Returns thread checkpoint message count and pending action state scoped to the authenticated user. |
| `WS /agent/ws` | `Authorization: Bearer <user_jwt>` header or first-frame `{"type": "auth", "token": "..."}` | Bidirectional voice/text stream supporting chat/confirm payloads plus `{"type": "ping"}` (`pong`) and `{"type": "barge_in"}` (`barge_in_ack`). |

---

## 6. Configuration & Observability

BOW loads settings from `bow/.env` via `config/settings.py`:
- **Server & URLs**: `APP_ENV`, `HOST`, `PORT` (`8002`), `BACKEND_URL`, `MCP_SERVER_URL` (`http://127.0.0.1:8001/mcp`).
- **Timeouts & Retries**: `MCP_CONNECT_TIMEOUT_SECONDS` (`3.0`), `MCP_REQUEST_TIMEOUT_SECONDS` (`15.0`), `MCP_MAX_RETRIES` (`2`).
- **LLM & LangSmith**: `GEMINI_API_KEY`, `GEMINI_MODEL`, `LANGCHAIN_TRACING_V2`, `LANGCHAIN_API_KEY`, `LANGCHAIN_PROJECT`.
- **Database**: `DATABASE_URL` (exposed as both `sqlalchemy_database_url` and `psycopg_database_url`).
- **Auth**: `JWT_SECRET`, `JWT_ISSUER`, `JWT_AUDIENCE`, `MCP_JWT_AUDIENCE`, `SERVICE_AUTH_SECRET`.
- **Logfire**: `LOGFIRE_TOKEN`, `LOGFIRE_SERVICE_NAME` (`Aigonic-daily-utility`), `LOGFIRE_SERVICE_VERSION`. Instrumented with `FastAPIInstrumentor`, `logfire.instrument_httpx(capture_headers=False)`, and `logfire.instrument_sqlalchemy`, propagating W3C `traceparent` / `tracestate` headers across `BOW -> MCP -> Backend`.

---

## 7. Database Ownership

- **Backend** owns all application tables and Alembic migrations (`0001_initial` through `0004_agent_memory`), including `agent_pending_actions` and `agent_user_memories`.
- LangGraph's `AsyncPostgresSaver.setup()` manages its own internal checkpoint tables (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`).
