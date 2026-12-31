import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable
import hashlib
import json
import random
import time
from typing import Any, TypeVar
from urllib.parse import urlparse, urlunparse
from uuid import uuid4

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import (
    AuthorizationError,
    ClientError,
    McpError,
    NotFoundError,
    ToolError,
    ValidationError,
)
import httpx
import logfire
from opentelemetry.propagate import inject

from config.logging_setup import get_logger, get_request_id, set_request_stage
from config.settings import settings
from features.auth import (
    create_bow_service_token,
    decode_pre_minted_mcp_token,
    get_request_mcp_token,
)

logger = get_logger("mcp_bridge")

READ_ONLY_TOOLS = frozenset({
    "find_services_and_professionals",
    "get_user_addresses",
    "plan_booking_context",
    "list_my_bookings",
    "get_booking_details",
    "get_booking_status",
    "get_my_jobs",
    "get_worker_location",
    "get_work_photos",
    "get_earnings_summary",
    "get_payment_status",
    "get_invoice",
    "get_booking_messages",
})
IDEMPOTENT_WRITE_TOOLS = frozenset({"create_booking"})
NON_IDEMPOTENT_TOOLS = frozenset({"update_booking", "cancel_booking"})
_MAX_CACHE_ENTRIES = 1000
_T = TypeVar("_T")


class MCPAuthError(RuntimeError):
    """Raised when user authentication or MCP delegation fails."""


class MCPUnavailableError(RuntimeError):
    """Raised when the MCP server is unreachable or timed out."""


class MCPToolCallError(RuntimeError):
    """Raised when an MCP tool returns a functional error."""


class BowMCPClient:
    """Resilient, pooled MCP client for BOW -> MCP HTTP communication."""

    def __init__(self) -> None:
        self._http_client: httpx.AsyncClient | None = None
        self._http_client_loop: asyncio.AbstractEventLoop | None = None
        self._mcp_token_cache: OrderedDict[str, tuple[str, float]] = OrderedDict()
        self._profile_cache: OrderedDict[str, tuple[dict[str, Any], float]] = OrderedDict()

    @staticmethod
    def _cache_set(cache: OrderedDict[str, tuple[Any, float]], key: str, value: Any, expires_at: float) -> None:
        cache[key] = (value, expires_at)
        cache.move_to_end(key)
        while len(cache) > _MAX_CACHE_ENTRIES:
            cache.popitem(last=False)

    def _get_http_client(self) -> httpx.AsyncClient:
        current_loop = asyncio.get_running_loop()
        if (
            self._http_client is None
            or self._http_client.is_closed
            or self._http_client_loop is not current_loop
        ):
            timeout = httpx.Timeout(
                timeout=settings.mcp_request_timeout_seconds,
                connect=settings.mcp_connect_timeout_seconds,
            )
            limits = httpx.Limits(max_connections=50, max_keepalive_connections=20)
            self._http_client = httpx.AsyncClient(timeout=timeout, limits=limits)
            self._http_client_loop = current_loop
        return self._http_client

    async def aclose(self) -> None:
        self._mcp_token_cache.clear()
        self._profile_cache.clear()
        if self._http_client is not None and not self._http_client.is_closed:
            if self._http_client_loop is asyncio.get_running_loop():
                await self._http_client.aclose()
            self._http_client = None
            self._http_client_loop = None

    def _health_url(self) -> str:
        parsed = urlparse(settings.mcp_server_url)
        return urlunparse((parsed.scheme, parsed.netloc, "/health", "", "", ""))

    async def exchange_for_mcp_token(self, user_bearer_token: str) -> str:
        """Use pre-minted gateway MCP JWT or exchange user Bearer token via Backend."""
        pre_minted = get_request_mcp_token()
        if pre_minted:
            try:
                decode_pre_minted_mcp_token(pre_minted)
                return pre_minted
            except Exception:
                pass

        token = user_bearer_token.strip()
        if not token:
            raise MCPAuthError("Missing user authentication token")

        cache_key = hashlib.sha256(token.encode("utf-8")).hexdigest()
        cached = self._mcp_token_cache.get(cache_key)
        now_monotonic = time.monotonic()
        if cached and cached[1] > now_monotonic + 30:
            return cached[0]

        headers: dict[str, str] = {"Authorization": f"Bearer {token}"}
        req_id = get_request_id()
        if req_id and req_id != "-":
            headers["X-Request-ID"] = req_id
        inject(headers)
        if settings.backend_vercel_protection_bypass_secret:
            headers["x-vercel-protection-bypass"] = settings.backend_vercel_protection_bypass_secret
        url = f"{settings.backend_url.rstrip('/')}/api/auth/mcp-token"
        set_request_stage("backend.auth_mcp_token")
        t0 = time.perf_counter()
        logger.debug("Exchanging user token for MCP token at %s", url)

        try:
            resp = await self._get_http_client().post(url, headers=headers)
        except httpx.HTTPError as exc:
            logger.error("Backend token exchange failed (%s: %s) url=%s", type(exc).__name__, exc, url)
            raise MCPUnavailableError(f"Could not reach Backend auth endpoint: {type(exc).__name__}") from exc

        logger.debug("Backend token exchange status=%s elapsed_ms=%.2f", resp.status_code, (time.perf_counter() - t0) * 1000)
        if resp.status_code in (401, 403):
            raise MCPAuthError("User authentication token is invalid or expired")
        if not resp.is_success:
            logger.error("Backend token exchange returned %s", resp.status_code)
            if 300 <= resp.status_code < 400:
                raise MCPUnavailableError(
                    "Backend returned a redirect; check BACKEND_URL and its Vercel protection bypass secret"
                )
            raise MCPUnavailableError(f"Backend token exchange failed ({resp.status_code})")

        payload = resp.json()
        mcp_token = payload.get("access_token")
        expires_in = int(payload.get("expires_in_seconds") or 300)
        if not mcp_token:
            raise MCPAuthError("Backend returned an empty MCP token")

        self._cache_set(self._mcp_token_cache, cache_key, mcp_token, now_monotonic + max(30, expires_in))
        return mcp_token

    async def fetch_user_profile(self, user_bearer_token: str) -> dict[str, Any]:
        """Resolve verified user profile from gateway X-MCP-Token or cached Backend /api/auth/me."""
        pre_minted = get_request_mcp_token()
        if pre_minted:
            try:
                claims = decode_pre_minted_mcp_token(pre_minted)
                if claims.get("name"):
                    return {
                        "id": claims["sub"],
                        "role": claims["role"],
                        "organization_id": claims.get("org_id"),
                        "name": claims["name"],
                        "is_verified": bool(claims.get("is_verified", True)),
                    }
            except Exception:
                pass

        token = user_bearer_token.strip()
        if not token:
            raise MCPAuthError("Missing user authentication token")

        cache_key = hashlib.sha256(token.encode("utf-8")).hexdigest()
        cached = self._profile_cache.get(cache_key)
        now_monotonic = time.monotonic()
        if cached and cached[1] > now_monotonic:
            return cached[0]

        headers: dict[str, str] = {"Authorization": f"Bearer {token}"}
        req_id = get_request_id()
        if req_id and req_id != "-":
            headers["X-Request-ID"] = req_id
        inject(headers)
        if settings.backend_vercel_protection_bypass_secret:
            headers["x-vercel-protection-bypass"] = settings.backend_vercel_protection_bypass_secret
        url = f"{settings.backend_url.rstrip('/')}/api/auth/me"
        set_request_stage("backend.auth_me")
        t0 = time.perf_counter()
        logger.debug("Fetching user profile at %s", url)

        try:
            resp = await self._get_http_client().get(url, headers=headers)
        except httpx.HTTPError as exc:
            logger.error("Backend /api/auth/me failed (%s: %s) url=%s", type(exc).__name__, exc, url)
            raise MCPUnavailableError(f"Could not reach Backend profile endpoint: {type(exc).__name__}") from exc

        logger.debug("Backend /api/auth/me status=%s elapsed_ms=%.2f", resp.status_code, (time.perf_counter() - t0) * 1000)
        if resp.status_code in (401, 403):
            raise MCPAuthError("User authentication token is invalid or expired")
        if not resp.is_success:
            logger.error("Backend /api/auth/me returned %s", resp.status_code)
            if 300 <= resp.status_code < 400:
                raise MCPUnavailableError(
                    "Backend returned a redirect; check BACKEND_URL and its Vercel protection bypass secret"
                )
            raise MCPUnavailableError(f"Backend profile lookup failed ({resp.status_code})")
        profile = resp.json()
        self._cache_set(self._profile_cache, cache_key, profile, now_monotonic + 15.0)
        return profile

    async def _build_mcp_headers(self, user_bearer_token: str) -> dict[str, str]:
        mcp_token = await self.exchange_for_mcp_token(user_bearer_token)
        headers: dict[str, str] = {"Authorization": f"Bearer {mcp_token}"}
        try:
            headers["X-Service-Token"] = create_bow_service_token()
        except RuntimeError as exc:
            raise MCPAuthError(str(exc)) from exc
        if settings.mcp_vercel_protection_bypass_secret:
            headers["x-vercel-protection-bypass"] = settings.mcp_vercel_protection_bypass_secret
        req_id = get_request_id()
        if req_id and req_id != "-":
            headers["X-Request-ID"] = req_id
        inject(headers)
        return headers

    async def check_health(self) -> dict[str, Any]:
        """Non-throwing health probe for the external MCP HTTP server."""
        started = time.perf_counter()
        health_url = self._health_url()
        try:
            headers = {}
            if settings.mcp_vercel_protection_bypass_secret:
                headers["x-vercel-protection-bypass"] = settings.mcp_vercel_protection_bypass_secret
            resp = await self._get_http_client().get(
                health_url,
                params={"shallow": "true"},
                headers=headers,
                timeout=settings.mcp_connect_timeout_seconds,
            )
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            if not resp.is_success:
                error = f"HTTP {resp.status_code}"
                if 300 <= resp.status_code < 400:
                    error += " redirect; check deployment access protection and MCP_SERVER_URL"
                return {
                    "reachable": False,
                    "status_code": resp.status_code,
                    "latency_ms": latency_ms,
                    "error": error,
                }
            if "application/json" not in resp.headers.get("content-type", "").lower():
                return {
                    "reachable": False,
                    "status_code": resp.status_code,
                    "latency_ms": latency_ms,
                    "error": "MCP health endpoint returned non-JSON content",
                }
            body = resp.json()
            return {
                "reachable": True,
                "status_code": resp.status_code,
                "latency_ms": latency_ms,
                "details": body,
            }
        except Exception as exc:
            logger.warning("MCP health check failed url=%s error=%s: %s", health_url, type(exc).__name__, exc)
            return {
                "reachable": False,
                "status_code": None,
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "error": type(exc).__name__,
            }

    @staticmethod
    def _is_retryable_exception(exc: Exception) -> bool:
        return isinstance(
            exc,
            (
                httpx.ConnectError,
                httpx.ConnectTimeout,
                httpx.ReadTimeout,
                httpx.RemoteProtocolError,
                ConnectionError,
                TimeoutError,
            ),
        ) or any(
            marker in f"{type(exc).__name__}: {exc}".lower()
            for marker in (
                "connecterror",
                "connection refused",
                "connection reset",
                "session",
                "timed out",
                "timeout",
                "502",
                "503",
                "504",
            )
        )

    @staticmethod
    def _extract_tool_data(result: Any) -> Any:
        if getattr(result, "data", None) is not None:
            return result.data
        if getattr(result, "structured_content", None) is not None:
            return result.structured_content
        content = getattr(result, "content", None) or []
        if content and hasattr(content[0], "text"):
            text = content[0].text
            try:
                return json.loads(text)
            except (TypeError, ValueError):
                return text
        return None

    async def _run_with_mcp_client(
        self,
        user_bearer_token: str,
        operation: Callable[[Client, int], Awaitable[_T]],
        *,
        max_attempts: int,
        tool_name: str | None = None,
    ) -> tuple[_T | None, Exception | None]:
        if not settings.mcp_server_url:
            raise MCPUnavailableError("MCP_SERVER_URL is not configured")
        last_exc: Exception | None = None
        for attempt in range(max_attempts):
            try:
                set_request_stage(f"mcp.build_headers:{tool_name or 'list_tools'}")
                headers = await self._build_mcp_headers(user_bearer_token)
                set_request_stage(f"mcp.connect:{tool_name or 'list_tools'}:attempt={attempt + 1}")
                logger.debug(
                    "Opening MCP HTTP session url=%s op=%s attempt=%d/%d",
                    settings.mcp_server_url,
                    tool_name or "list_tools",
                    attempt + 1,
                    max_attempts,
                )
                transport = StreamableHttpTransport(url=settings.mcp_server_url, headers=headers)
                async with Client(
                    transport,
                    timeout=settings.mcp_request_timeout_seconds,
                    init_timeout=settings.mcp_connect_timeout_seconds,
                ) as client:
                    set_request_stage(f"mcp.exec:{tool_name or 'list_tools'}")
                    return await operation(client, attempt), None
            except (MCPAuthError, AuthorizationError) as exc:
                logger.warning("MCP auth rejected (%s: %s) op=%s", type(exc).__name__, exc, tool_name or "list_tools")
                raise MCPAuthError(str(exc)) from exc
            except MCPToolCallError as exc:
                logger.warning("MCP tool error (%s) op=%s", exc, tool_name or "list_tools")
                raise
            except (ClientError, ToolError, ValidationError, NotFoundError, McpError) as exc:
                logger.warning("MCP protocol/tool error (%s: %s) op=%s", type(exc).__name__, exc, tool_name or "list_tools")
                raise MCPToolCallError(str(exc)) from exc
            except Exception as exc:
                last_exc = exc
                err_str = str(exc)
                logger.warning(
                    "MCP transport/call exception attempt=%d/%d op=%s url=%s error=%s: %s",
                    attempt + 1,
                    max_attempts,
                    tool_name or "list_tools",
                    settings.mcp_server_url,
                    type(exc).__name__,
                    exc,
                )
                if "302" in err_str or "307" in err_str or "redirect" in err_str.lower():
                    raise MCPUnavailableError(
                        "MCP server returned a redirect; check MCP_SERVER_URL and its Vercel protection bypass secret"
                    ) from exc
                if tool_name and ("401" in err_str or "unauthorized" in err_str.lower()):
                    cache_key = hashlib.sha256(user_bearer_token.strip().encode("utf-8")).hexdigest()
                    self._mcp_token_cache.pop(cache_key, None)
                    raise MCPAuthError("MCP rejected user credentials") from exc
                if attempt + 1 >= max_attempts or not self._is_retryable_exception(exc):
                    break
                delay = 0.15 * (2**attempt) + random.uniform(0.0, 0.1)
                if tool_name:
                    logfire.warn(
                        "bow.mcp.retrying_call",
                        tool=tool_name,
                        attempt=attempt + 1,
                        delay_seconds=round(delay, 3),
                        error_type=type(exc).__name__,
                    )
                await asyncio.sleep(delay)
        return None, last_exc

    async def list_tools(self, user_bearer_token: str) -> list[dict[str, str]]:
        """List available MCP tools using bounded retry + trace propagation."""
        async def _list(client: Client, _attempt: int) -> list[dict[str, str]]:
            tools = await client.list_tools()
            return [{"name": t.name, "description": t.description or ""} for t in tools]

        result, last_exc = await self._run_with_mcp_client(
            user_bearer_token,
            _list,
            max_attempts=settings.mcp_max_retries + 1,
        )
        if result is not None:
            return result
        raise MCPUnavailableError(
            f"MCP server is temporarily unavailable ({type(last_exc).__name__ if last_exc else 'unknown'})"
        ) from last_exc

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        user_bearer_token: str,
    ) -> Any:
        """Invoke an MCP tool with safe retry semantics and W3C trace propagation."""
        safe_args = dict(arguments)
        safe_args.pop("user_id", None)
        safe_args.pop("organization_id", None)

        if tool_name in IDEMPOTENT_WRITE_TOOLS and not safe_args.get("idempotency_key"):
            safe_args["idempotency_key"] = f"bow-{uuid4()}"

        can_retry = (
            tool_name in READ_ONLY_TOOLS
            or (tool_name in IDEMPOTENT_WRITE_TOOLS and bool(safe_args.get("idempotency_key")))
        )
        max_attempts = (settings.mcp_max_retries + 1) if can_retry else 1

        started = time.perf_counter()

        async def _call(client: Client, attempt: int) -> Any:
            result = await client.call_tool(tool_name, safe_args)
            if getattr(result, "is_error", False):
                msg = self._extract_tool_data(result) or "MCP tool returned an error"
                raise MCPToolCallError(str(msg))
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            logfire.info(
                "bow.mcp.tool_succeeded",
                tool=tool_name,
                attempt=attempt + 1,
                latency_ms=latency_ms,
            )
            return self._extract_tool_data(result)

        with logfire.span("bow.mcp.call_tool", tool=tool_name, retryable=can_retry):
            data, last_exc = await self._run_with_mcp_client(
                user_bearer_token,
                _call,
                max_attempts=max_attempts,
                tool_name=tool_name,
            )
            if last_exc is None:
                return data

        logger.error(
            "MCP call failed permanently tool=%s url=%s error=%s: %s",
            tool_name,
            settings.mcp_server_url,
            type(last_exc).__name__ if last_exc else "UnknownError",
            last_exc,
        )
        logfire.error(
            "bow.mcp.call_failed",
            tool=tool_name,
            error_type=type(last_exc).__name__ if last_exc else "UnknownError",
        )
        raise MCPUnavailableError(
            "The automation tool service is temporarily unavailable. Please try again shortly."
        ) from last_exc


mcp_client = BowMCPClient()
