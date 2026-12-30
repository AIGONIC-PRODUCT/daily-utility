"""Distributed Redis-backed rate limiting middleware with in-memory fallback."""
from __future__ import annotations

import hashlib
import math
import threading
import time

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings
from app.services import redis_cache

_EXEMPT_PATHS = {"/docs", "/redoc", "/openapi.json"}
_WINDOW_SECONDS = 60

_mem_lock = threading.Lock()
_mem_buckets: dict[str, tuple[int, float]] = {}


def _resolve_tier(method: str, path: str) -> tuple[str, int] | None:
    if method == "OPTIONS" or path in _EXEMPT_PATHS or path.endswith("/health"):
        return None
    if not path.startswith(settings.api_prefix):
        return None
    rel = path[len(settings.api_prefix):]
    if method == "POST" and rel == "/auth/otp/send":
        return ("otp_send", max(1, settings.rate_limit_otp_send_per_min))
    if method == "POST" and rel.startswith(("/auth/otp/verify", "/auth/login", "/auth/admin/login", "/auth/register")):
        return ("auth", max(1, settings.rate_limit_auth_per_min))
    if method == "POST" and rel in {"/agent/chat", "/agent/confirm"}:
        return ("chat", max(1, settings.rate_limit_chat_per_min))
    return ("api", max(1, settings.rate_limit_general_per_min))


def _client_key(request: Request, tier: str) -> str:
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    ip = forwarded or (request.client.host if request.client else "unknown")
    auth = (request.headers.get("authorization") or "").strip()
    if tier in {"api", "chat"} and auth.lower().startswith("bearer "):
        tok_hash = hashlib.sha256(auth[7:].strip().encode("utf-8")).hexdigest()[:16]
        return f"du:rl:{tier}:tok:{tok_hash}"
    ip_hash = hashlib.sha256(ip.encode("utf-8")).hexdigest()[:16]
    return f"du:rl:{tier}:ip:{ip_hash}"


def _consume_token(bucket_key: str, limit: int, window_seconds: int = _WINDOW_SECONDS) -> tuple[bool, int, int]:
    """Return (allowed, remaining, retry_after_seconds)."""
    client = redis_cache.get_redis_client()
    if client is not None:
        try:
            # Atomic INCR + conditional EXPIRE so a crash can't leave a permanent key.
            count, ttl = client.eval(
                "local c = redis.call('INCR', KEYS[1]); "
                "if c == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]); end; "
                "local t = redis.call('TTL', KEYS[1]); "
                "if t < 0 then redis.call('EXPIRE', KEYS[1], ARGV[1]); t = tonumber(ARGV[1]); end; "
                "return {c, t}",
                1,
                bucket_key,
                window_seconds,
            )
            count, ttl = int(count), int(ttl)
            return count <= limit, max(0, limit - count), max(1, ttl)
        except Exception:
            pass

    now = time.monotonic()
    with _mem_lock:
        count, reset_at = _mem_buckets.get(bucket_key, (0, now + window_seconds))
        if now >= reset_at:
            count, reset_at = 0, now + window_seconds
        count += 1
        _mem_buckets[bucket_key] = (count, reset_at)
        if len(_mem_buckets) > 10_000:
            for k in [k for k, (_c, r) in _mem_buckets.items() if now >= r]:
                _mem_buckets.pop(k, None)
            if len(_mem_buckets) > 10_000:
                _mem_buckets.clear()
        retry_after = max(1, int(math.ceil(reset_at - now)))
        return count <= limit, max(0, limit - count), retry_after


def reset_in_memory_rate_limits() -> None:
    with _mem_lock:
        _mem_buckets.clear()


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if not settings.rate_limit_enabled:
            return await call_next(request)
        tier_info = _resolve_tier(request.method.upper(), request.url.path)
        if tier_info is None:
            return await call_next(request)

        tier, limit = tier_info
        key = _client_key(request, tier)
        allowed, remaining, retry_after = _consume_token(key, limit)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Please slow down and try again shortly."},
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                },
            )

        response = await call_next(request)
        response.headers.setdefault("X-RateLimit-Limit", str(limit))
        response.headers.setdefault("X-RateLimit-Remaining", str(remaining))
        return response
