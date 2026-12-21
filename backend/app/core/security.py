import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import HTTPException, status

from app.core.config import settings


def hash_password(password: str) -> str:
    if len(password.encode("utf-8")) > 72:
        raise HTTPException(status_code=422, detail="Password must be 72 bytes or fewer")
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(password: str, password_hash: str | None) -> bool:
    if not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(user_id: str, role: str, organization_id: str | None = None) -> str:
    now = datetime.now(timezone.utc)
    payload: dict = {
        "sub": user_id,
        "role": role,
        "iss": settings.jwt_issuer,
        "aud": settings.api_jwt_audience,
        "token_type": "user",
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_access_token_expire_minutes),
    }
    if organization_id:
        payload["org_id"] = organization_id
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_mcp_token(
    user_id: str,
    role: str,
    *,
    organization_id: str | None = None,
    name: str | None = None,
    is_verified: bool = True,
) -> str:
    """Mint a short-lived delegated JWT scoped to the MCP audience."""
    now = datetime.now(timezone.utc)
    payload: dict = {
        "sub": user_id,
        "role": role,
        "iss": settings.jwt_issuer,
        "aud": settings.mcp_jwt_audience,
        "token_type": "mcp",
        "is_verified": is_verified,
        "iat": now,
        "exp": now + timedelta(seconds=settings.mcp_token_expire_seconds),
    }
    if organization_id:
        payload["org_id"] = organization_id
    if name:
        payload["name"] = name
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_backend_to_bow_service_token() -> str:
    """Mint a short-lived service-to-service JWT for Backend -> BOW gateway requests."""
    if not settings.service_auth_secret:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="SERVICE_AUTH_SECRET is not configured")
    now = datetime.now(timezone.utc)
    payload = {
        "sub": "svc:aigonic-backend",
        "iss": settings.jwt_issuer,
        "aud": settings.bow_jwt_audience,
        "iat": now,
        "exp": now + timedelta(seconds=60),
    }
    return jwt.encode(payload, settings.service_auth_secret, algorithm=settings.jwt_algorithm)


def verify_mcp_service_token(token: str | None) -> dict:
    """Validate X-Service-Token sent by the MCP Server on delegated calls."""
    if not settings.service_auth_secret:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Service authentication is not configured")
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing X-Service-Token header")
    try:
        return jwt.decode(
            token,
            settings.service_auth_secret,
            algorithms=[settings.jwt_algorithm],
            audience=settings.api_jwt_audience,
            issuer="aigonic-mcp",
            options={"require": ["exp", "sub", "iss", "aud"]},
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired service token") from exc


def decode_access_token(token: str, service_token: str | None = None) -> dict:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            audience=[settings.api_jwt_audience, settings.mcp_jwt_audience],
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "sub", "iss", "aud"]},
        )
        if not payload.get("sub"):
            raise ValueError("Missing subject")
        if payload.get("aud") == settings.mcp_jwt_audience or payload.get("token_type") == "mcp":
            verify_mcp_service_token(service_token)
        return payload
    except HTTPException:
        raise
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired access token") from exc


def new_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def otp_hash(mobile: str, purpose: str, code: str) -> str:
    raw = f"{mobile}:{purpose}:{code}".encode("utf-8")
    return hmac.new(settings.jwt_secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


def verify_otp_hash(mobile: str, purpose: str, code: str, expected: str) -> bool:
    return hmac.compare_digest(otp_hash(mobile, purpose, code), expected)
