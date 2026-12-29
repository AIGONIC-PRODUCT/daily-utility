"""Optional Redis read-through cache for chatbot conversation history.

Delegates connection management to the shared pool in ``redis_cache``.
PostgreSQL is always the permanent source of truth; any Redis error falls back
silently to PostgreSQL.
"""
from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.services import redis_cache


def _messages_key(user_id: str, thread_id: str) -> str:
    return f"du:chat:msgs:{user_id}:{thread_id}"


def _sessions_key(user_id: str, status_filter: str) -> str:
    return f"du:chat:sessions:{user_id}:{status_filter}"


def get_cached_json(key: str) -> dict[str, Any] | None:
    parsed = redis_cache.get_json(key)
    return parsed if isinstance(parsed, dict) else None


def set_cached_json(key: str, payload: dict[str, Any]) -> None:
    ttl = max(30, int(settings.conversation_cache_ttl_seconds or 900))
    redis_cache.set_json(key, payload, ttl)


def get_cached_session_messages(user_id: str, thread_id: str) -> dict[str, Any] | None:
    return get_cached_json(_messages_key(user_id, thread_id))


def set_cached_session_messages(user_id: str, thread_id: str, payload: dict[str, Any]) -> None:
    set_cached_json(_messages_key(user_id, thread_id), payload)


def get_cached_user_sessions(user_id: str, status_filter: str = "all") -> dict[str, Any] | None:
    return get_cached_json(_sessions_key(user_id, status_filter))


def set_cached_user_sessions(user_id: str, status_filter: str, payload: dict[str, Any]) -> None:
    set_cached_json(_sessions_key(user_id, status_filter), payload)


def invalidate_conversation_cache(user_id: str, thread_id: str | None = None) -> None:
    keys = [
        _sessions_key(user_id, "all"),
        _sessions_key(user_id, "active"),
        _sessions_key(user_id, "completed"),
    ]
    if thread_id:
        keys.append(_messages_key(user_id, thread_id))
    redis_cache.delete_keys(*keys)
