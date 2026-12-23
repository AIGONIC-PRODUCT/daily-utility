import asyncio
from contextvars import ContextVar
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys
import time
from typing import Any
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from config.settings import Settings, settings

_CONFIGURED = False
_request_ctx: ContextVar[dict[str, str] | None] = ContextVar("bow_debug_request_ctx", default=None)


def get_request_id() -> str:
    ctx = _request_ctx.get()
    return ctx["req_id"] if ctx else "-"


def set_request_stage(stage: str) -> None:
    ctx = _request_ctx.get()
    if ctx is not None:
        ctx["stage"] = stage


def bind_turn_context(req_id: str | None = None, stage: str = "turn.enter"):
    """Bind a per-turn request context (useful for background WebSocket turn tasks)."""
    state = {"req_id": (req_id or uuid4().hex[:12]), "stage": stage}
    return _request_ctx.set(state), state


def reset_turn_context(token: Any) -> None:
    _request_ctx.reset(token)


async def run_stall_watchdog(
    logger: logging.Logger,
    label: str,
    started: float,
    ctx_state: dict[str, str],
    stall_seconds: float,
) -> None:
    """Emit periodic STALLED warnings while an operation remains in flight past stall_seconds."""
    if stall_seconds <= 0:
        return
    await asyncio.sleep(stall_seconds)
    while True:
        elapsed = round((time.perf_counter() - started) * 1000, 1)
        logger.warning(
            "STALLED (>%.1fs, elapsed_ms=%.1f) %s still running at stage=%s",
            stall_seconds,
            elapsed,
            label,
            ctx_state["stage"],
        )
        await asyncio.sleep(10.0)


class _RequestContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        ctx = _request_ctx.get()
        record.req_id = ctx["req_id"] if ctx else "-"
        record.stage = ctx["stage"] if ctx else "-"
        return True


def configure_logging(s: Settings = settings) -> logging.Logger:
    """Configure structured console + rotating file debug logging for BOW."""
    global _CONFIGURED
    root_logger = logging.getLogger("bow")
    if _CONFIGURED:
        return root_logger

    level_name = (s.log_level or "DEBUG").upper()
    level = getattr(logging, level_name, logging.DEBUG) if s.debug_log_enabled else logging.INFO
    root_logger.setLevel(level)
    root_logger.propagate = False

    formatter = logging.Formatter(
        fmt="%(asctime)s.%(msecs)03d | %(levelname)-7s | %(name)s | req=%(req_id)s | stage=%(stage)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    ctx_filter = _RequestContextFilter()

    console = logging.StreamHandler(sys.stdout)
    console.setLevel(level)
    console.setFormatter(formatter)
    console.addFilter(ctx_filter)
    root_logger.addHandler(console)

    if s.debug_log_enabled and s.debug_log_file:
        try:
            log_path = Path(s.debug_log_file)
            log_path.parent.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                log_path,
                maxBytes=5 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
            file_handler.setLevel(level)
            file_handler.setFormatter(formatter)
            file_handler.addFilter(ctx_filter)
            root_logger.addHandler(file_handler)
        except OSError as exc:
            root_logger.warning("Failed to open debug log file %s: %s", s.debug_log_file, exc)

    _CONFIGURED = True
    root_logger.info(
        "Logging initialized (level=%s, debug_log_enabled=%s, file=%s)",
        logging.getLevelName(level),
        s.debug_log_enabled,
        s.debug_log_file if s.debug_log_enabled else "disabled",
    )
    return root_logger


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name if name.startswith("bow.") else f"bow.{name}")


def _extract_req_id(headers: dict[str, str]) -> str:
    req_id = headers.get("x-request-id", "").strip()
    if req_id:
        return req_id[:32]
    traceparent = headers.get("traceparent", "").strip()
    if traceparent and "-" in traceparent:
        parts = traceparent.split("-")
        if len(parts) >= 2 and parts[1]:
            return parts[1][:16]
    return uuid4().hex[:12]


class RequestDebugASGIMiddleware:
    """Log every HTTP/WebSocket entry, exit, error, and stalled in-flight stage."""

    def __init__(self, app: ASGIApp, *, stall_seconds: float | None = None) -> None:
        self.app = app
        self.stall_seconds = stall_seconds if stall_seconds is not None else settings.stall_warn_seconds
        self.logger = get_logger("http")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope_type = scope.get("type")
        if scope_type not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        raw_headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers", [])
        }
        req_id = _extract_req_id(raw_headers)
        method = scope.get("method", "WS") if scope_type == "http" else "WS"
        path = scope.get("path", "")
        shallow = b"shallow=true" in (scope.get("query_string") or b"")
        ctx_state: dict[str, str] = {"req_id": req_id, "stage": "asgi.enter"}
        token = _request_ctx.set(ctx_state)
        started = time.perf_counter()
        status_holder: dict[str, Any] = {"status": 101 if scope_type == "websocket" else None}

        if not (path == "/health" and shallow):
            self.logger.debug("IN  %s %s", method, path)

        async def _watchdog() -> None:
            await run_stall_watchdog(
                self.logger,
                f"{method} {path}",
                started,
                ctx_state,
                self.stall_seconds,
            )

        watchdog_task = asyncio.create_task(_watchdog()) if (self.stall_seconds > 0 and scope_type == "http") else None

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = message.get("status")
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", req_id.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
            elapsed = round((time.perf_counter() - started) * 1000, 2)
            if not (path == "/health" and shallow):
                self.logger.debug(
                    "OUT %s %s status=%s elapsed_ms=%.2f",
                    method,
                    path,
                    status_holder["status"],
                    elapsed,
                )
        except Exception as exc:
            elapsed = round((time.perf_counter() - started) * 1000, 2)
            self.logger.exception(
                "ERR %s %s stage=%s error=%s: %s elapsed_ms=%.2f",
                method,
                path,
                ctx_state["stage"],
                type(exc).__name__,
                exc,
                elapsed,
            )
            raise
        finally:
            if watchdog_task is not None:
                watchdog_task.cancel()
                try:
                    await watchdog_task
                except asyncio.CancelledError:
                    pass
            _request_ctx.reset(token)
