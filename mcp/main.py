import asyncio
from contextlib import asynccontextmanager
import os

import logfire
from starlette.applications import Starlette
from starlette.types import ASGIApp, Receive, Scope, Send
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


class EnsureLifespanASGIMiddleware:
    """Lazily start FastMCP's lifespan per event loop when a serverless host skips ASGI lifespan."""

    def __init__(self, app_factory) -> None:
        self._app_factory = app_factory
        self._lifespan_app, self._authed_app = app_factory(first_init=True)
        self._asgi_lifespan_active = False
        self._lifespan_used = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock: asyncio.Lock | None = None
        self._lock_loop: asyncio.AbstractEventLoop | None = None
        self._task: asyncio.Task[None] | None = None
        self._stop_event: asyncio.Event | None = None

    async def _rebuild_if_used(self) -> None:
        if self._lifespan_used:
            old_stop = self._stop_event
            old_task = self._task
            old_loop = self._loop
            self._stop_event = None
            self._task = None
            if old_stop is not None and old_loop is not None and not old_loop.is_closed():
                try:
                    if asyncio.get_running_loop() is old_loop:
                        old_stop.set()
                        if old_task is not None and not old_task.done():
                            await asyncio.gather(old_task, return_exceptions=True)
                except RuntimeError:
                    pass
            self._lifespan_app, self._authed_app = self._app_factory(first_init=False)
            self._lifespan_used = False

    async def _ensure_started(self) -> None:
        if self._asgi_lifespan_active:
            return
        loop = asyncio.get_running_loop()
        if self._task is not None and not self._task.done() and self._loop is loop:
            return
        if self._lock is None or self._lock_loop is not loop:
            self._lock = asyncio.Lock()
            self._lock_loop = loop
        async with self._lock:
            if self._asgi_lifespan_active:
                return
            if self._task is not None and not self._task.done() and self._loop is loop:
                return
            await self._rebuild_if_used()
            self._lifespan_used = True
            started_fut: asyncio.Future[None] = loop.create_future()
            stop_event = asyncio.Event()
            self._stop_event = stop_event
            self._loop = loop
            lifespan_app = self._lifespan_app

            async def _supervisor() -> None:
                try:
                    async with lifespan_app.router.lifespan_context(lifespan_app):
                        if not started_fut.done():
                            started_fut.set_result(None)
                        await stop_event.wait()
                except BaseException as exc:
                    if not started_fut.done():
                        started_fut.set_exception(exc)

            self._task = asyncio.create_task(_supervisor())
            await started_fut

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope_type = scope.get("type")
        if scope_type == "lifespan":
            await self._rebuild_if_used()
            self._asgi_lifespan_active = True
            self._lifespan_used = True
            try:
                await self._authed_app(scope, receive, send)
            finally:
                self._asgi_lifespan_active = False
            return
        if scope_type == "http":
            await self._ensure_started()
        await self._authed_app(scope, receive, send)


mcp = FastMCP(
    name=settings.mcp_logfire_service_name or "Aigonic-mcp",
    version=settings.logfire_service_version,
    lifespan=mcp_lifespan,
)

register_health_routes(mcp)
register_catalog_tools(mcp)
register_booking_tools(mcp)


def _build_http_app(*, first_init: bool) -> tuple[Starlette, ASGIApp]:
    fresh_app = mcp.http_app(
        transport="http",
        path=settings.mcp_path,
        stateless_http=True,
    )
    if first_init:
        init_config(app=fresh_app)
    else:
        logfire.instrument_starlette(fresh_app, capture_headers=False)
    authed = AuthASGIMiddleware(
        fresh_app,
        exempt_paths={"/health", "/docs", "/redoc", "/openapi.json"},
    )
    return fresh_app, authed


app = RequestDebugASGIMiddleware(EnsureLifespanASGIMiddleware(_build_http_app))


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
