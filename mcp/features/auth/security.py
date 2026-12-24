from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from fastmcp.server.dependencies import get_http_headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from config.logging_setup import get_logger, set_request_stage
from config.settings import settings

logger = get_logger("auth")


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Verified user identity extracted from a validated MCP JWT."""

    user_id: str
    role: str
    organization_id: str | None
    token_type: str
    raw_token: str


_request_principal: ContextVar[AuthenticatedPrincipal | None] = ContextVar("mcp_request_principal", default=None)


def verify_service_token(token: str | None, *, expected_issuer: str = "aigonic-bow") -> dict[str, Any]:
    """Validate service-to-service JWT when SERVICE_AUTH_SECRET is configured."""
    if not settings.service_auth_secret:
        raise PermissionError("SERVICE_AUTH_SECRET is not configured on MCP server")
    if not token:
        raise PermissionError("Missing X-Service-Token header")
    try:
        return jwt.decode(
            token,
            settings.service_auth_secret,
            algorithms=[settings.jwt_algorithm],
            audience=settings.mcp_jwt_audience,
            issuer=expected_issuer,
            options={"require": ["exp", "sub", "iss", "aud"]},
        )
    except jwt.InvalidTokenError as exc:
        raise PermissionError("Invalid or expired service token") from exc


def verify_user_bearer_token(auth_header: str | None) -> AuthenticatedPrincipal:
    """Validate the Authorization: Bearer <jwt> header strictly."""
    if not settings.jwt_secret:
        raise PermissionError("JWT_SECRET is not configured on MCP server")
    if not auth_header or not auth_header.lower().startswith("bearer "):
        raise PermissionError("Missing or malformed Authorization Bearer token")
    raw_token = auth_header[7:].strip()
    if not raw_token:
        raise PermissionError("Empty Bearer token")

    try:
        payload = jwt.decode(
            raw_token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            audience=settings.mcp_jwt_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "sub", "iss", "aud", "role"]},
        )
    except jwt.InvalidTokenError as exc:
        raise PermissionError("Invalid or expired MCP access token") from exc

    user_id = str(payload.get("sub") or "").strip()
    role = str(payload.get("role") or "").strip()
    if not user_id or not role:
        raise PermissionError("Token missing required identity claims")

    org_id = payload.get("org_id")
    return AuthenticatedPrincipal(
        user_id=user_id,
        role=role,
        organization_id=str(org_id) if org_id else None,
        token_type=str(payload.get("token_type") or "mcp"),
        raw_token=raw_token,
    )


def create_mcp_to_backend_service_token() -> str:
    """Mint a short-lived service JWT from MCP to Backend."""
    if not settings.service_auth_secret:
        raise RuntimeError("SERVICE_AUTH_SECRET is not configured on MCP server")
    now = datetime.now(timezone.utc)
    payload = {
        "sub": "svc:aigonic-mcp",
        "iss": "aigonic-mcp",
        "aud": settings.api_jwt_audience,
        "iat": now,
        "exp": now + timedelta(seconds=60),
    }
    return jwt.encode(payload, settings.service_auth_secret, algorithm=settings.jwt_algorithm)


def authenticate_headers(headers: dict[str, str]) -> AuthenticatedPrincipal:
    """Authenticate both service-to-service and delegated user JWT headers."""
    normalized = {k.lower(): v for k, v in headers.items()}
    # Fail closed when the shared secret is missing or the service header is
    # absent. A delegated user token alone is not sufficient for MCP access.
    verify_service_token(normalized.get("x-service-token"), expected_issuer="aigonic-bow")
    return verify_user_bearer_token(normalized.get("authorization"))


def require_authenticated_principal() -> AuthenticatedPrincipal:
    """Resolve verified user identity inside a FastMCP tool call."""
    cached = _request_principal.get()
    if cached is not None:
        return cached
    headers = get_http_headers(include_all=True)
    return authenticate_headers(headers)


class AuthASGIMiddleware:
    """Reject unauthenticated MCP HTTP requests before FastMCP tool dispatch."""

    def __init__(self, app: ASGIApp, *, exempt_paths: set[str] | None = None) -> None:
        self.app = app
        self.exempt_paths = exempt_paths or {"/health"}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path in self.exempt_paths:
            await self.app(scope, receive, send)
            return

        raw_headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        set_request_stage("auth.verify_headers")
        try:
            principal = authenticate_headers(raw_headers)
        except PermissionError as exc:
            logger.warning("MCP auth rejected path=%s reason=%s", path, exc)
            response = JSONResponse(status_code=401, content={"detail": str(exc)})
            await response(scope, receive, send)
            return
        set_request_stage(f"mcp.dispatch:user={principal.user_id}")

        reset_tok = _request_principal.set(principal)
        try:
            await self.app(scope, receive, send)
        finally:
            _request_principal.reset(reset_tok)
