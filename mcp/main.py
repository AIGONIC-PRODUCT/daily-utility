from contextlib import asynccontextmanager
import os

import logfire
import uvicorn
from fastmcp import FastMCP

from config import init_config, settings
from config.logging_setup import RequestDebugASGIMiddleware, get_logger
from features.auth import AuthASGIMiddleware
from features.backend_proxy import close_backend_client, get_backend_client
from features.bookings import register_booking_tools
from features.catalog import register_catalog_tools
from features.health import register_health_routes

logger = get_logger("main")


@asynccontextmanager
async def mcp_lifespan(_server: FastMCP):
    """Initialize shared pools on startup and clean up gracefully on shutdown."""
    logger.info(
        "MCP server starting (host=%s, port=%s, path=%s, backend_url=%s)",
        settings.mcp_host,
        settings.mcp_port,
        settings.mcp_path,
        settings.backend_url,
    )
    get_backend_client()
    logfire.info(
        "mcp.server.started",
        service=settings.mcp_logfire_service_name,
        host=settings.mcp_host,
        port=settings.mcp_port,
        path=settings.mcp_path,
        stateless_http=True,
    )
    try:
        yield
    finally:
        logger.info("MCP server shutting down...")
        await close_backend_client()
        logger.info("MCP server shutdown complete")
        logfire.info("mcp.server.stopped", service=settings.mcp_logfire_service_name)


mcp = FastMCP(
    name=settings.mcp_logfire_service_name or "Aigonic-mcp",
    version=settings.logfire_service_version,
    lifespan=mcp_lifespan,
)

register_health_routes(mcp)
register_catalog_tools(mcp)
register_booking_tools(mcp)

http_app = mcp.http_app(
    transport="http",
    path=settings.mcp_path,
    stateless_http=True,
)
init_config(app=http_app)
app = RequestDebugASGIMiddleware(AuthASGIMiddleware(http_app, exempt_paths={"/health", "/docs", "/redoc", "/openapi.json","/mcp"}))


def main() -> None:
    resolved_port = int(os.environ.get("MCP_PORT") or os.environ.get("PORT") or settings.mcp_port)
    uvicorn.run(
        app,
        host=settings.mcp_host,
        port=resolved_port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
