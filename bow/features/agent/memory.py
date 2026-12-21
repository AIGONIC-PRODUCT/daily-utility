from collections import OrderedDict
from dataclasses import dataclass, field
import json
import time
from typing import Any

import anyio
import logfire
from sqlalchemy import text

from config.database import SessionLocal


@dataclass(frozen=True)
class UserMemoryData:
    """Verified long-term user preferences persisted in PostgreSQL."""

    preferred_category: str | None = None
    preferred_address: str | None = None
    last_booking_code: str | None = None
    preferences: dict[str, Any] = field(default_factory=dict)


class ContextCache:
    """Short-TTL, bounded per-user cache for MCP bookings and saved addresses."""

    def __init__(self, ttl_seconds: float = 30.0, max_entries: int = 1000) -> None:
        self._ttl = ttl_seconds
        self._max_entries = max_entries
        self._entries: OrderedDict[str, tuple[float, list[dict[str, Any]], list[dict[str, Any]]]] = OrderedDict()

    def get(self, user_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]] | None:
        entry = self._entries.get(user_id)
        if not entry:
            return None
        expires_at, bookings, addresses = entry
        if time.monotonic() > expires_at:
            self._entries.pop(user_id, None)
            return None
        self._entries.move_to_end(user_id)
        return bookings, addresses

    def set(
        self,
        user_id: str,
        bookings: list[dict[str, Any]],
        addresses: list[dict[str, Any]],
    ) -> None:
        now = time.monotonic()
        self._entries[user_id] = (now + self._ttl, bookings, addresses)
        self._entries.move_to_end(user_id)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    def invalidate(self, user_id: str) -> None:
        self._entries.pop(user_id, None)


class MemoryStore:
    """PostgreSQL store for verified, compact long-term user preferences."""

    @staticmethod
    def _get_sync(user_id: str) -> UserMemoryData:
        if SessionLocal is None:
            return UserMemoryData()
        with SessionLocal() as db:
            row = db.execute(
                text(
                    """
                    SELECT preferred_category, preferred_address, last_booking_code, preferences
                    FROM agent_user_memories
                    WHERE user_id = :user_id
                    """
                ),
                {"user_id": user_id},
            ).mappings().first()
            if not row:
                return UserMemoryData()
            prefs = row["preferences"] if isinstance(row["preferences"], dict) else json.loads(row["preferences"] or "{}")
            return UserMemoryData(
                preferred_category=row["preferred_category"],
                preferred_address=row["preferred_address"],
                last_booking_code=row["last_booking_code"],
                preferences=prefs,
            )

    @staticmethod
    def _upsert_sync(
        user_id: str,
        *,
        preferred_category: str | None = None,
        preferred_address: str | None = None,
        last_booking_code: str | None = None,
        preferences_patch: dict[str, Any] | None = None,
    ) -> None:
        if SessionLocal is None:
            return
        with SessionLocal() as db:
            existing = db.execute(
                text(
                    "SELECT preferred_category, preferred_address, last_booking_code, preferences "
                    "FROM agent_user_memories WHERE user_id = :user_id"
                ),
                {"user_id": user_id},
            ).mappings().first()

            existing_prefs = {}
            if existing and existing["preferences"]:
                existing_prefs = (
                    existing["preferences"]
                    if isinstance(existing["preferences"], dict)
                    else json.loads(existing["preferences"])
                )
            merged_prefs = {**existing_prefs, **(preferences_patch or {})}

            cat = preferred_category or (existing["preferred_category"] if existing else None)
            addr = preferred_address or (existing["preferred_address"] if existing else None)
            code = last_booking_code or (existing["last_booking_code"] if existing else None)

            db.execute(
                text(
                    """
                    INSERT INTO agent_user_memories (
                        user_id, preferred_category, preferred_address, last_booking_code, preferences, updated_at
                    ) VALUES (
                        :user_id, :preferred_category, :preferred_address, :last_booking_code, CAST(:preferences AS JSON), now()
                    )
                    ON CONFLICT (user_id) DO UPDATE SET
                        preferred_category = EXCLUDED.preferred_category,
                        preferred_address = EXCLUDED.preferred_address,
                        last_booking_code = EXCLUDED.last_booking_code,
                        preferences = EXCLUDED.preferences,
                        updated_at = now()
                    """
                ),
                {
                    "user_id": user_id,
                    "preferred_category": cat,
                    "preferred_address": addr,
                    "last_booking_code": code,
                    "preferences": json.dumps(merged_prefs),
                },
            )
            db.commit()

    async def get(self, user_id: str) -> UserMemoryData:
        try:
            return await anyio.to_thread.run_sync(self._get_sync, user_id)
        except Exception:
            return UserMemoryData()

    async def record_verified_booking(
        self,
        user_id: str,
        *,
        booking: dict[str, Any],
    ) -> None:
        """Persist verified booking metadata (category/address/code) after tool completion."""
        try:
            await anyio.to_thread.run_sync(
                lambda: self._upsert_sync(
                    user_id,
                    preferred_category=booking.get("category") or booking.get("worker_category"),
                    preferred_address=booking.get("address"),
                    last_booking_code=booking.get("code"),
                )
            )
        except Exception as exc:
            logfire.warn("bow.memory.write_failed", user_id=user_id, error_type=type(exc).__name__)
