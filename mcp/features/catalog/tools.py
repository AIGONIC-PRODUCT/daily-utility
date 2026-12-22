import time
from typing import Any

import anyio
import logfire
from fastmcp import FastMCP

from features.auth import require_authenticated_principal
from features.catalog.repository import query_services_and_professionals_sync


def register_catalog_tools(mcp: FastMCP) -> None:
    """Register service and professional discovery tools."""

    @mcp.tool()
    async def find_services_and_professionals(
        query: str,
        category: str | None = None,
        location: str | None = None,
        limit: int = 5,
    ) -> dict[str, Any]:
        """Search active services and matching approved professionals in one call."""
        started = time.perf_counter()
        principal = require_authenticated_principal()
        with logfire.span("mcp.tool.find_services_and_professionals", user_id=principal.user_id):
            result = await anyio.to_thread.run_sync(
                query_services_and_professionals_sync, query, category, location, limit
            )
            logfire.info(
                "mcp.tool.completed",
                tool="find_services_and_professionals",
                user_id=principal.user_id,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
                services_count=len(result["services"]),
                professionals_count=len(result["professionals"]),
            )
            return result
