from collections import defaultdict

from fastapi import WebSocket


class BookingSocketHub:
    def __init__(self) -> None:
        self.connections: dict[str, set[WebSocket]] = defaultdict(set)

    async def connect(self, booking_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self.connections[booking_id].add(websocket)

    def disconnect(self, booking_id: str, websocket: WebSocket) -> None:
        self.connections[booking_id].discard(websocket)
        if not self.connections[booking_id]:
            self.connections.pop(booking_id, None)

    async def publish(self, booking_id: str, message: dict) -> None:
        stale: list[WebSocket] = []
        for websocket in list(self.connections.get(booking_id, ())):
            try:
                await websocket.send_json(message)
            except Exception:
                stale.append(websocket)
        for websocket in stale:
            self.disconnect(booking_id, websocket)


booking_sockets = BookingSocketHub()
