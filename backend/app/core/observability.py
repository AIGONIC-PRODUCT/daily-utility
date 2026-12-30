"""Structured JSON access logging, request ID correlation, and Logfire instrumentation."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import re
import time
from typing import TYPE_CHECKING
from uuid import uuid4

from fastapi import Request, Response
from sqlalchemy import Engine
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings

if TYPE_CHECKING:
    from fastapi import FastAPI

logger = logging.getLogger("daily_utility.access")

_UUID_RE = re.compile(r"/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_NUM_RE = re.compile(r"/\d+(?=/|$)")
_TRACK_RE = re.compile(r"/track/[A-Za-z0-9_-]+")
_THREAD_RE = re.compile(r"/sessions/[^/]+")

_LOGFIRE_CONFIGURED = False


def normalize_path(path: str) -> str:
    """Collapse dynamic IDs/tokens before logging."""
    normalized = _TRACK_RE.sub("/track/{token}", path or "/")
    normalized = _THREAD_RE.sub("/sessions/{thread_id}", normalized)
    normalized = _UUID_RE.sub("/{id}", normalized)
    normalized = _NUM_RE.sub("/{id}", normalized)
    return normalized[:120]


def configure_logfire(
    app: "FastAPI | None" = None,
    db_engine: Engine | None = None,
) -> bool:
    """Configure Logfire for backend API, HTTPX, and PostgreSQL (matches BOW & MCP)."""
    global _LOGFIRE_CONFIGURED
    token = (settings.logfire_token or "").strip() or None
    try:
        import logfire
    except ImportError:
        if token:
            logger.warning("LOGFIRE_TOKEN is set but 'logfire' package is not installed.")
        return False

    if not _LOGFIRE_CONFIGURED:
        logfire.configure(
            send_to_logfire="if-token-present",
            token=token,
            service_name=settings.logfire_service_name or "Aigonic-backend",
            service_version=settings.logfire_service_version or None,
            environment=settings.app_env or None,
        )
        logfire.instrument_httpx(capture_headers=False)
        _LOGFIRE_CONFIGURED = True

    if app is not None:
        logfire.instrument_fastapi(app, capture_headers=False)
    if db_engine is not None:
        logfire.instrument_sqlalchemy(engine=db_engine)
    return True


class ObservabilityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = (request.headers.get("x-request-id") or "").strip()[:64] or uuid4().hex[:16]
        started = time.perf_counter()
        response: Response = await call_next(request)
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        response.headers.setdefault("X-Request-ID", request_id)

        path = request.url.path
        if not path.endswith("/health"):
            log_record = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "level": "ERROR" if response.status_code >= 500 else "INFO",
                "service": settings.logfire_service_name or "Aigonic-backend",
                "env": settings.app_env,
                "request_id": request_id,
                "method": request.method.upper(),
                "path": normalize_path(path),
                "status": response.status_code,
                "latency_ms": latency_ms,
            }
            logger.info(json.dumps(log_record))
        return response
