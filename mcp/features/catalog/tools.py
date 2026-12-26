import time
from typing import Any

import anyio
import logfire
from fastmcp import FastMCP

from config.logging_setup import get_logger, set_request_stage
from features.auth import require_authenticated_principal
from features.catalog.repository import query_services_and_professionals_sync

logger = get_logger("catalog.tools")


def register_catalog_tools(mcp: FastMCP) -> None:
    """Register service and professional discovery tools."""

    @mcp.tool()
    async def find_services_and_professionals(
        query: str,
        category: str | None = None,
        location: str | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        """Search active services and matching approved professionals in one call."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        set_request_stage("tool:find_services_and_professionals")
        logger.debug("Tool find_services_and_professionals start user=%s query=%r", principal.user_id, query)
        with logfire.span("mcp.tool.find_services_and_professionals", user_id=principal.user_id):
            result = await anyio.to_thread.run_sync(
                query_services_and_professionals_sync, query, category, location, limit
            )
            elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            logger.debug(
                "Tool find_services_and_professionals done services=%d pros=%d elapsed_ms=%.2f",
                len(result["services"]),
                len(result["professionals"]),
                elapsed_ms,
            )
            logfire.info(
                "mcp.tool.completed",
                tool="find_services_and_professionals",
                user_id=principal.user_id,
                latency_ms=elapsed_ms,
                services_count=len(result["services"]),
                professionals_count=len(result["professionals"]),
            )
            return result
