import anyio
import httpx
from fastmcp import FastMCP
from sqlalchemy import text
from starlette.requests import Request
from starlette.responses import JSONResponse

from config import engine, settings
from config.logging_setup import get_logger
from features.backend_proxy import get_backend_client

logger = get_logger("health")


def _check_db_sync() -> bool:
    if engine is None:
        return False
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return True


def register_health_routes(mcp: FastMCP) -> None:
    """Register MCP server health-check endpoints."""

    @mcp.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> JSONResponse:
        shallow = request.query_params.get("shallow", "").lower() in {"1", "true", "yes"}
        db_ok = False
        backend_ok = False

        try:
            db_ok = await anyio.to_thread.run_sync(_check_db_sync)
        except Exception as exc:
            logger.error("MCP /health DB check failed: %s: %s", type(exc).__name__, exc)
            db_ok = False

        if shallow:
            return JSONResponse(
                status_code=200 if db_ok else 503,
                content={
                    "status": "ok" if db_ok else "degraded",
                    "service": settings.mcp_logfire_service_name,
                    "stateless_http": True,
                    "database": "connected" if db_ok else "unavailable",
                },
            )

        try:
            resp = await get_backend_client().get("/api/health", params={"shallow": "true"}, timeout=2.5)
            backend_ok = resp.status_code == 200
        except httpx.HTTPError as exc:
            logger.warning("MCP /health backend probe failed (%s: %s) url=%s", type(exc).__name__, exc, settings.backend_url)
            backend_ok = False

        status_label = "ok" if (db_ok and backend_ok) else "degraded"
        http_code = 200 if db_ok else 503
        return JSONResponse(
            status_code=http_code,
            content={
                "status": status_label,
                "service": settings.mcp_logfire_service_name,
                "stateless_http": True,
                "database": "connected" if db_ok else "unavailable",
                "backend": "connected" if backend_ok else "unavailable",
            },
        )
