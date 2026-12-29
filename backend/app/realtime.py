"""Scalable WebSocket hub with optional Redis Pub/Sub fan-out across API replicas.

Single-instance deployments and environments without Redis fall back silently
to local in-memory delivery. When REDIS_URL is configured and reachable, every
``publish()`` fans out to peer API replicas via Redis Pub/Sub channel
``du:ws:booking_events`` while deduplicating the originating instance's echo.
"""
from __future__ import annotations

import asyncio
from collections import defaultdict
import json
import logging
from uuid import uuid4

from fastapi import WebSocket

from app.core.config import settings

try:
    import redis.asyncio as aioredis  # type: ignore
except ImportError:  # pragma: no cover
    aioredis = None  # type: ignore

logger = logging.getLogger("daily_utility.realtime")

PUBSUB_CHANNEL = "du:ws:booking_events"


class BookingSocketHub:
    def __init__(self) -> None:
        self.connections: dict[str, set[WebSocket]] = defaultdict(set)
        self.public_connections: dict[str, set[WebSocket]] = defaultdict(set)
        self._instance_id = uuid4().hex
        self._pub_client = None
        self._sub_client = None
        self._listener_task: asyncio.Task | None = None

    async def start_pubsub(self) -> None:
        """Start optional background Redis Pub/Sub listener for multi-replica fan-out."""
        url = (settings.redis_url or "").strip()
        if not settings.redis_enabled or not url or aioredis is None:
            return
        if self._listener_task is not None and not self._listener_task.done():
            return
        try:
            self._pub_client = aioredis.from_url(url, decode_responses=True, socket_connect_timeout=1.5)
            self._sub_client = aioredis.from_url(url, decode_responses=True, socket_connect_timeout=1.5)
            self._listener_task = asyncio.create_task(self._listen_loop(), name="booking-sockets-pubsub")
        except Exception:
            logger.warning("Redis Pub/Sub unavailable; using local WebSocket broadcast only.")
            await self.stop_pubsub()

    async def stop_pubsub(self) -> None:
        if self._listener_task is not None:
            self._listener_task.cancel()
            try:
                await self._listener_task
            except (asyncio.CancelledError, Exception):
                pass
            self._listener_task = None
        for client in (self._sub_client, self._pub_client):
            if client is not None:
                try:
                    await client.aclose()
                except Exception:
                    pass
        self._sub_client = None
        self._pub_client = None

    async def _listen_loop(self) -> None:
        if self._sub_client is None:
            return
        pubsub = self._sub_client.pubsub()
        try:
            await pubsub.subscribe(PUBSUB_CHANNEL)
            async for item in pubsub.listen():
                if item.get("type") != "message":
                    continue
                raw = item.get("data")
                if not isinstance(raw, str):
                    continue
                await self.handle_remote_envelope(raw)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Redis Pub/Sub listener disconnected; local delivery remains active.")
        finally:
            try:
                await pubsub.unsubscribe(PUBSUB_CHANNEL)
                await pubsub.aclose()
            except Exception:
                pass

    async def handle_remote_envelope(self, raw_payload: str) -> bool:
        """Deliver a message received from Redis Pub/Sub if originated by a peer."""
        try:
            envelope = json.loads(raw_payload)
        except ValueError:
            return False
        if envelope.get("origin") == self._instance_id:
            return False
        booking_id = str(envelope.get("booking_id") or "")
        message = envelope.get("message")
        if not booking_id or not isinstance(message, dict):
            return False
        await self._broadcast_local(booking_id, message)
        return True

    async def connect(self, booking_id: str, websocket: WebSocket, public: bool = False) -> None:
        await websocket.accept()
        target = self.public_connections if public else self.connections
        target[booking_id].add(websocket)

    def disconnect(self, booking_id: str, websocket: WebSocket) -> None:
        for bucket in (self.connections, self.public_connections):
            bucket[booking_id].discard(websocket)
            if not bucket[booking_id]:
                bucket.pop(booking_id, None)

    async def revoke_public(self, booking_id: str) -> None:
        sockets = list(self.public_connections.get(booking_id, set()))
        for websocket in sockets:
            try:
                await websocket.send_json({"type": "share_revoked"})
                await websocket.close(code=1008)
            except Exception:
                pass
            self.disconnect(booking_id, websocket)

    async def _broadcast_local(self, booking_id: str, message: dict) -> None:
        stale: list[WebSocket] = []
        for websocket in list(self.connections.get(booking_id, ())):
            try:
                await websocket.send_json(message)
            except Exception:
                stale.append(websocket)
        for websocket in stale:
            self.disconnect(booking_id, websocket)

        public_sockets = list(self.public_connections.get(booking_id, ()))
        if not public_sockets:
            return
        public_message = dict(message)
        if isinstance(public_message.get("data"), dict):
            sanitized = {k: v for k, v in public_message["data"].items() if k != "booking_id"}
            public_message["data"] = sanitized
        stale_public: list[WebSocket] = []
        for websocket in public_sockets:
            try:
                await websocket.send_json(public_message)
            except Exception:
                stale_public.append(websocket)
        for websocket in stale_public:
            self.disconnect(booking_id, websocket)

    async def publish(self, booking_id: str, message: dict) -> None:
        await self._broadcast_local(booking_id, message)
        if self._pub_client is not None:
            envelope = json.dumps(
                {
                    "origin": self._instance_id,
                    "booking_id": booking_id,
                    "message": message,
                },
                default=str,
            )
            try:
                await self._pub_client.publish(PUBSUB_CHANNEL, envelope)
            except Exception:
                pass


booking_sockets = BookingSocketHub()
