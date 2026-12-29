"""Optional Redis read-through cache for chatbot conversation history.

PostgreSQL is always the permanent source of truth. Any missing Redis package,
empty REDIS_URL, timeout, or connection error falls back silently to PostgreSQL.
"""
from __future__ import annotations

import json
from typing import Any

from app.core.config import settings

try:
    import redis  # type: ignore
except ImportError:  # pragma: no cover - optional dependency fallback
    redis = None  # type: ignore

_client: Any = None
_client_url: str | None = None


def _get_client() -> Any | None:
    global _client, _client_url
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
        )
        _client_url = url
        return _client
    except Exception:
        _client = None
        _client_url = None
        return None


def _messages_key(user_id: str, thread_id: str) -> str:
    return f"du:chat:msgs:{user_id}:{thread_id}"


def _sessions_key(user_id: str, status_filter: str) -> str:
    return f"du:chat:sessions:{user_id}:{status_filter}"


def get_cached_json(key: str) -> dict[str, Any] | None:
    client = _get_client()
    if client is None:
        return None
    try:
        raw = client.get(key)
        if not raw:
            return None
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def set_cached_json(key: str, payload: dict[str, Any]) -> None:
    client = _get_client()
    if client is None:
        return
    ttl = max(30, int(settings.conversation_cache_ttl_seconds or 900))
    try:
        client.setex(key, ttl, json.dumps(payload, default=str))
    except Exception:
        return


def get_cached_session_messages(user_id: str, thread_id: str) -> dict[str, Any] | None:
    return get_cached_json(_messages_key(user_id, thread_id))


def set_cached_session_messages(user_id: str, thread_id: str, payload: dict[str, Any]) -> None:
    set_cached_json(_messages_key(user_id, thread_id), payload)


def get_cached_user_sessions(user_id: str, status_filter: str = "all") -> dict[str, Any] | None:
    return get_cached_json(_sessions_key(user_id, status_filter))


def set_cached_user_sessions(user_id: str, status_filter: str, payload: dict[str, Any]) -> None:
    set_cached_json(_sessions_key(user_id, status_filter), payload)


def invalidate_conversation_cache(user_id: str, thread_id: str | None = None) -> None:
    client = _get_client()
    if client is None:
        return
    keys = [
        _sessions_key(user_id, "all"),
        _sessions_key(user_id, "active"),
        _sessions_key(user_id, "completed"),
    ]
    if thread_id:
        keys.append(_messages_key(user_id, thread_id))
    try:
        client.delete(*keys)
    except Exception:
        return
