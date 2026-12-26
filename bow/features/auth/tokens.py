from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, status
import jwt
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from config.logging_setup import get_logger, set_request_stage
from config.settings import settings

logger = get_logger("auth")
_request_mcp_token: ContextVar[str | None] = ContextVar("bow_request_mcp_token", default=None)


def get_request_mcp_token() -> str | None:
    """Return pre-minted MCP JWT propagated from the Backend gateway for this request."""
    return _request_mcp_token.get()


def extract_bearer_token(authorization: str | None) -> str:
    """Extract and validate presence of an Authorization Bearer token."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or malformed Authorization Bearer token",
        )
    token = authorization[7:].strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Empty Bearer token",
        )
    return token


def create_bow_service_token() -> str:
    """Mint a short-lived service-to-service JWT for BOW -> MCP requests."""
    if not settings.service_auth_secret:
        raise RuntimeError("SERVICE_AUTH_SECRET is not configured in BOW")
    now = datetime.now(timezone.utc)
    payload = {
        "sub": "svc:aigonic-bow",
        "iss": "aigonic-bow",
        "aud": settings.mcp_jwt_audience,
        "iat": now,
        "exp": now + timedelta(seconds=60),
    }
    return jwt.encode(payload, settings.service_auth_secret, algorithm=settings.jwt_algorithm)


def verify_backend_service_token(token: str | None) -> dict[str, Any]:
    """Validate service-to-service JWT issued by Backend gateway."""
    if not settings.service_auth_secret:
        raise PermissionError("SERVICE_AUTH_SECRET is not configured in BOW")
    if not token:
        raise PermissionError("Missing X-Service-Token header")
    try:
        return jwt.decode(
            token,
            settings.service_auth_secret,
            algorithms=[settings.jwt_algorithm],
            audience=settings.bow_jwt_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "sub", "iss", "aud"]},
        )
    except jwt.InvalidTokenError as exc:
        raise PermissionError("Invalid or expired gateway service token") from exc


def decode_pre_minted_mcp_token(token: str) -> dict[str, Any]:
    """Verify a pre-minted delegated MCP token sent from Backend."""
    if not settings.jwt_secret:
        raise PermissionError("JWT_SECRET is not configured in BOW")
    return jwt.decode(
        token,
        settings.jwt_secret,
        algorithms=[settings.jwt_algorithm],
        audience=settings.mcp_jwt_audience,
        issuer=settings.jwt_issuer,
        options={"require": ["exp", "sub", "iss", "aud", "role"]},
    )


class GatewayAuthASGIMiddleware:
    """Enforce Backend service-to-service auth on HTTP and WebSocket calls to BOW."""

    def __init__(self, app: ASGIApp, *, exempt_paths: set[str] | None = None) -> None:
        self.app = app
        self.exempt_paths = exempt_paths or {"/health"}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope_type = scope.get("type")
        if scope_type not in {"http", "websocket"}:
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
        if settings.service_auth_secret or settings.app_env.lower() == "production":
            set_request_stage("auth.verify_gateway_service_token")
            try:
                verify_backend_service_token(raw_headers.get("x-service-token"))
            except PermissionError as exc:
                logger.warning("Gateway auth rejected on %s %s: %s", scope_type, path, exc)
                if scope_type == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                response = JSONResponse(status_code=401, content={"detail": str(exc)})
                await response(scope, receive, send)
                return

        pre_minted = raw_headers.get("x-mcp-token")
        reset_tok = _request_mcp_token.set(pre_minted.strip() if pre_minted else None)
        try:
            await self.app(scope, receive, send)
        finally:
            _request_mcp_token.reset(reset_tok)
