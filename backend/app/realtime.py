from collections import defaultdict

from fastapi import WebSocket


class BookingSocketHub:
    def __init__(self) -> None:
        self.connections: dict[str, set[WebSocket]] = defaultdict(set)
        self.public_connections: dict[str, set[WebSocket]] = defaultdict(set)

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

    async def publish(self, booking_id: str, message: dict) -> None:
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


booking_sockets = BookingSocketHub()
