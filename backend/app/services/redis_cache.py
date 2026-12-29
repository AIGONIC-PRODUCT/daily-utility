"""Shared Redis client, health probe, and cache-aside helpers.

PostgreSQL is always the permanent source of truth. Any missing Redis package,
disabled flag, empty REDIS_URL, timeout, or connection error falls back silently
without interrupting API traffic. Never store PII, payment data, or secrets here.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from app.core.config import settings

try:
    import redis  # type: ignore
except ImportError:  # pragma: no cover - optional dependency fallback
    redis = None  # type: ignore

_client: Any = None
_client_url: str | None = None

CATEGORIES_KEY = "du:catalog:categories"
CAMPAIGNS_KEY = "du:catalog:campaigns"
SERVICES_PREFIX = "du:catalog:services:"


def get_redis_client() -> Any | None:
    """Return a shared pooled Redis client, or None when unavailable/disabled."""
    global _client, _client_url
    if not settings.redis_enabled:
        return None
    url = (settings.redis_url or "").strip()
    if not url or redis is None:
        return None
    if _client is not None and _client_url == url:
        return _client
    try:
        _client = redis.Redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=1.5,
            socket_timeout=1.5,
            health_check_interval=30,
        )
        _client_url = url
        return _client
    except Exception:
        _client = None
        _client_url = None
        return None


def reset_redis_client() -> None:
    """Reset the cached client instance (used in tests and shutdown)."""
    global _client, _client_url
    if _client is not None:
        try:
            _client.close()
        except Exception:
            pass
    _client = None
    _client_url = None


def check_redis_health() -> dict[str, Any]:
    """Return credential-free Redis connectivity status and latency."""
    enabled = bool(settings.redis_enabled and (settings.redis_url or "").strip())
    if not enabled:
        return {"enabled": False, "reachable": False, "latency_ms": None}
    client = get_redis_client()
    if client is None:
        return {"enabled": True, "reachable": False, "latency_ms": None}
    started = time.perf_counter()
    try:
        ok = bool(client.ping())
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return {"enabled": True, "reachable": ok, "latency_ms": latency_ms}
    except Exception:
        return {"enabled": True, "reachable": False, "latency_ms": None}


def get_json(key: str) -> Any | None:
    client = get_redis_client()
    if client is None:
        return None
    try:
        raw = client.get(key)
        if not raw:
            return None
        return json.loads(raw)
    except Exception:
        return None


def set_json(key: str, payload: Any, ttl_seconds: int) -> None:
    client = get_redis_client()
    if client is None:
        return
    ttl = max(10, int(ttl_seconds))
    try:
        client.setex(key, ttl, json.dumps(payload, default=str))
    except Exception:
        return


def delete_keys(*keys: str) -> None:
    client = get_redis_client()
    if client is None or not keys:
        return
    try:
        client.delete(*keys)
    except Exception:
        return


def delete_by_pattern(pattern: str) -> None:
    """Delete keys matching a pattern using non-blocking SCAN."""
    client = get_redis_client()
    if client is None:
        return
    try:
        batch = list(client.scan_iter(match=pattern, count=100))
        if batch:
            client.delete(*batch)
    except Exception:
        return


def services_cache_key(*, q: str | None, category: str | None, subcategory: str | None) -> str:
    raw = json.dumps(
        {
            "q": (q or "").strip().casefold(),
            "category": (category or "").strip().casefold(),
            "subcategory": (subcategory or "").strip().casefold(),
        },
        sort_keys=True,
    )
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]
    return f"{SERVICES_PREFIX}{digest}"


def invalidate_catalog_cache() -> None:
    """Invalidate public catalog caches after admin writes."""
    delete_keys(CATEGORIES_KEY, CAMPAIGNS_KEY)
    delete_by_pattern(f"{SERVICES_PREFIX}*")
