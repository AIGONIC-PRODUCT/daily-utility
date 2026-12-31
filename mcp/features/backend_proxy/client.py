import asyncio
import random
import time
from typing import Any

import httpx
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_http_headers
from opentelemetry.propagate import inject

from config.logging_setup import get_logger, get_request_id, set_request_stage
from config.settings import settings
from features.auth import AuthenticatedPrincipal, create_mcp_to_backend_service_token

logger = get_logger("backend_proxy")

_backend_client: httpx.AsyncClient | None = None
_backend_client_loop: asyncio.AbstractEventLoop | None = None
_RETRYABLE_STATUS_CODES = frozenset({502, 503, 504})


def get_backend_client() -> httpx.AsyncClient:
    """Return a shared, loop-safe pooled async HTTPX client for Backend API calls."""
    global _backend_client, _backend_client_loop
    current_loop = asyncio.get_running_loop()
    if (
        _backend_client is None
        or _backend_client.is_closed
        or _backend_client_loop is not current_loop
    ):
        timeout = httpx.Timeout(
            timeout=settings.backend_timeout_seconds,
            connect=settings.backend_connect_timeout_seconds,
        )
        limits = httpx.Limits(max_connections=50, max_keepalive_connections=20)
        _backend_client = httpx.AsyncClient(
            base_url=settings.backend_url.rstrip("/"),
            timeout=timeout,
            limits=limits,
            headers=(
                {"x-vercel-protection-bypass": settings.backend_vercel_protection_bypass_secret}
                if settings.backend_vercel_protection_bypass_secret
                else None
            ),
        )
        _backend_client_loop = current_loop
    return _backend_client


async def close_backend_client() -> None:
    """Gracefully close the pooled HTTPX client on shutdown."""
    global _backend_client, _backend_client_loop
    if _backend_client is not None and not _backend_client.is_closed:
        if _backend_client_loop is asyncio.get_running_loop():
            await _backend_client.aclose()
        _backend_client = None
        _backend_client_loop = None


def build_backend_headers(
    principal: AuthenticatedPrincipal | None = None,
    *,
    idempotency_key: str | None = None,
    multipart: bool = False,
) -> dict[str, str]:
    """Build outbound headers with auth and W3C trace context propagation."""
    headers: dict[str, str] = {} if multipart else {"Content-Type": "application/json"}

    inject(headers)
    try:
        inbound = {k.lower(): v for k, v in get_http_headers(include_all=True).items()}
        if "traceparent" not in headers and inbound.get("traceparent"):
            headers["traceparent"] = inbound["traceparent"]
        if "tracestate" not in headers and inbound.get("tracestate"):
            headers["tracestate"] = inbound["tracestate"]
    except Exception:
        pass

    if principal is not None:
        headers["Authorization"] = f"Bearer {principal.raw_token}"
        headers["X-Service-Token"] = create_mcp_to_backend_service_token()

    req_id = get_request_id()
    if req_id and req_id != "-":
        headers["X-Request-ID"] = req_id

    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key.strip()[:128]

    return headers


async def backend_request(
    method: str,
    path: str,
    principal: AuthenticatedPrincipal,
    *,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    form_data: dict[str, Any] | None = None,
    files: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
) -> Any:
    """Execute an authenticated Backend HTTP call over the shared pooled client."""
    if not settings.backend_url:
        raise ToolError("BACKEND_URL is not configured on MCP server")
    client = get_backend_client()
    is_multipart = files is not None or form_data is not None
    headers = build_backend_headers(principal, idempotency_key=idempotency_key, multipart=is_multipart)
    set_request_stage(f"backend_request:{method} {path}")
    started = time.perf_counter()
    logger.debug(
        "Backend request start %s %s base_url=%s user=%s multipart=%s",
        method,
        path,
        settings.backend_url,
        principal.user_id,
        is_multipart,
    )
    req_kwargs: dict[str, Any] = {"headers": headers, "params": params}
    if is_multipart:
        if form_data is not None:
            req_kwargs["data"] = form_data
        if files is not None:
            req_kwargs["files"] = files
    else:
        req_kwargs["json"] = json_body

    can_retry = method.upper() == "GET" or (method.upper() == "POST" and bool(idempotency_key))
    max_attempts = 2 if can_retry else 1
    response: httpx.Response | None = None
    for attempt in range(max_attempts):
        try:
            response = await client.request(method, path, **req_kwargs)
            if response.status_code in _RETRYABLE_STATUS_CODES and attempt + 1 < max_attempts:
                await asyncio.sleep(0.15 + random.uniform(0.0, 0.1))
                continue
            break
        except httpx.TimeoutException as exc:
            if attempt + 1 < max_attempts:
                await asyncio.sleep(0.15 + random.uniform(0.0, 0.1))
                continue
            logger.error(
                "Backend request TIMED OUT %s %s base_url=%s elapsed_ms=%.2f error=%s",
                method,
                path,
                settings.backend_url,
                (time.perf_counter() - started) * 1000,
                type(exc).__name__,
            )
            raise ToolError("Backend request timed out; please retry safely.") from exc
        except httpx.HTTPError as exc:
            if attempt + 1 < max_attempts:
                await asyncio.sleep(0.15 + random.uniform(0.0, 0.1))
                continue
            logger.error(
                "Backend request UNREACHABLE %s %s base_url=%s elapsed_ms=%.2f error=%s: %s",
                method,
                path,
                settings.backend_url,
                (time.perf_counter() - started) * 1000,
                type(exc).__name__,
                exc,
            )
            raise ToolError(f"Backend service unavailable: {type(exc).__name__}") from exc

    assert response is not None
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    if 300 <= response.status_code < 400:
        logger.error("Backend returned redirect %s for %s %s", response.status_code, method, path)
        raise ToolError("Backend returned a redirect; check BACKEND_URL and its Vercel protection bypass secret")
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = None
        logger.warning(
            "Backend rejected %s %s status=%s detail=%s elapsed_ms=%.2f",
            method,
            path,
            response.status_code,
            detail,
            elapsed_ms,
        )
        message = detail if isinstance(detail, str) else (
            "; ".join(str(item.get("msg", item)) if isinstance(item, dict) else str(item) for item in detail)
            if isinstance(detail, list)
            else f"Backend rejected request ({response.status_code})"
        )
        raise ToolError(message)

    logger.debug("Backend request done %s %s status=%s elapsed_ms=%.2f", method, path, response.status_code, elapsed_ms)
    if response.status_code == 204 or not response.content:
        return {"status": "ok"}
    if "application/json" not in response.headers.get("content-type", "").lower():
        raise ToolError("Backend returned non-JSON content; check BACKEND_URL deployment routing")
    return response.json()
