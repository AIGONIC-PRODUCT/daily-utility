# Aigonic AI & MCP Technical Documentation

This folder contains technical architecture and developer documentation for the **BOW** AI Agent Orchestrator and the standalone **MCP** Tool Server in the Aigonic (Worker Connect) platform.

## Documents

- [BOW Technical Document](./BOW_TECHNICAL_DOCUMENT.md) — AI agent orchestration service (`FastAPI` + `LangGraph` + `Gemini` + `PostgreSQL` checkpointing & memory + `WS /agent/ws`).
- [MCP Technical Document](./MCP_TECHNICAL_DOCUMENT.md) — Standalone `FastMCP` HTTP tool server (`stateless_http=True`, JWT + `X-Service-Token` security, read-only catalog reflection, Backend HTTP proxy).

## Service Port & Observability Matrix

| Service | Directory | Default Port | Logfire Service Name | Primary Responsibility |
| --- | --- | --- | --- | --- |
| **Backend** | `../backend` | `8000` | `Aigonic-backend` | Core REST API, auth/JWT issuer, Alembic schema owner |
| **MCP Server** | `../mcp` | `8001` | `Aigonic-mcp` *(or `MCP_LOGFIRE_SERVICE_NAME`)* | Stateless FastMCP HTTP tools & Backend proxy |
| **BOW Agent** | `../bow` | `8002` | `Aigonic-daily-utility` | Voice/text agent orchestration, HITL, checkpoints & memory |
