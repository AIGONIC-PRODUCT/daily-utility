from typing import Any

import httpx
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_http_headers
from opentelemetry.propagate import inject

from config.settings import settings
from features.auth import AuthenticatedPrincipal, create_mcp_to_backend_service_token

_backend_client: httpx.AsyncClient | None = None


def get_backend_client() -> httpx.AsyncClient:
    """Return a shared, pooled async HTTPX client for Backend API calls."""
    global _backend_client
    if _backend_client is None or _backend_client.is_closed:
        timeout = httpx.Timeout(
            timeout=settings.backend_timeout_seconds,
            connect=settings.backend_connect_timeout_seconds,
        )
        limits = httpx.Limits(max_connections=50, max_keepalive_connections=20)
        _backend_client = httpx.AsyncClient(
            base_url=settings.backend_url.rstrip("/"),
            timeout=timeout,
            limits=limits,
        )
    return _backend_client


async def close_backend_client() -> None:
    """Gracefully close the pooled HTTPX client on shutdown."""
    global _backend_client
    if _backend_client is not None and not _backend_client.is_closed:
        await _backend_client.aclose()
        _backend_client = None


def build_backend_headers(
    principal: AuthenticatedPrincipal | None = None,
    *,
    idempotency_key: str | None = None,
) -> dict[str, str]:
    """Build outbound headers with auth and W3C trace context propagation."""
    headers: dict[str, str] = {"Content-Type": "application/json"}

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

    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key.strip()[:128]

    return headers


async def backend_request(
    method: str,
    path: str,
    principal: AuthenticatedPrincipal,
    *,
    json_body: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
) -> Any:
    """Execute an authenticated Backend HTTP call over the shared pooled client."""
    client = get_backend_client()
    headers = build_backend_headers(principal, idempotency_key=idempotency_key)
    try:
        response = await client.request(method, path, headers=headers, json=json_body)
    except httpx.TimeoutException as exc:
        raise ToolError("Backend request timed out; please retry safely.") from exc
    except httpx.HTTPError as exc:
        raise ToolError(f"Backend service unavailable: {type(exc).__name__}") from exc

    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = None
        raise ToolError(detail or f"Backend rejected request ({response.status_code})")

    if response.status_code == 204 or not response.content:
        return {"status": "ok"}
    return response.json()
