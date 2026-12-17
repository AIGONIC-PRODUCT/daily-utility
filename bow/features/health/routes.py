from typing import Any

import anyio
from fastapi import APIRouter, Depends
from sqlalchemy import text

from config import engine, settings
from features.agent import AgentService, get_agent_service
from features.mcp_bridge import mcp_client

router = APIRouter(tags=["health"])


def _check_db_sync() -> bool:
    if engine is None:
        return False
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return True


@router.get("/health")
async def health(shallow: bool = False, agent: AgentService = Depends(get_agent_service)) -> dict[str, Any]:
    db_ok = False
    try:
        db_ok = await anyio.to_thread.run_sync(_check_db_sync)
    except Exception:
        db_ok = False

    if shallow:
        return {
            "status": "ok" if db_ok else "degraded",
            "service": settings.logfire_service_name,
            "database": "connected" if db_ok else "unavailable",
            "checkpointer": "postgres" if agent.using_postgres_checkpointer else "memory",
        }

    mcp_status = await mcp_client.check_health()
    overall = "ok" if (db_ok and mcp_status.get("reachable")) else "degraded"
    return {
        "status": overall,
        "service": settings.logfire_service_name,
        "database": "connected" if db_ok else "unavailable",
        "checkpointer": "postgres" if agent.using_postgres_checkpointer else "memory",
        "mcp": mcp_status,
    }
