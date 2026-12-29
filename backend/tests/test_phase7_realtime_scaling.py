import asyncio
import json
import unittest
from unittest.mock import AsyncMock

from app.realtime import PUBSUB_CHANNEL, BookingSocketHub


class _FakeSocket:
    def __init__(self):
        self.sent: list[dict] = []

    async def accept(self):
        pass

    async def send_json(self, data: dict):
        self.sent.append(data)


class Phase7RealtimeScalingTests(unittest.TestCase):
    def test_cross_replica_pubsub_fanout_and_echo_dedup(self):
        async def run():
            hub_a = BookingSocketHub()
            hub_b = BookingSocketHub()
            sock_a = _FakeSocket()
            sock_b = _FakeSocket()
            pub_b = _FakeSocket()

            await hub_a.connect("bk-1", sock_a, public=False)
            await hub_b.connect("bk-1", sock_b, public=False)
            await hub_b.connect("bk-1", pub_b, public=True)

            published: list[tuple[str, str]] = []

            async def fake_publish(channel: str, raw: str):
                published.append((channel, raw))

            hub_a._pub_client = AsyncMock()
            hub_a._pub_client.publish.side_effect = fake_publish

            msg = {"type": "location", "data": {"booking_id": "bk-1", "lat": 11.01, "lng": 76.95}}
            await hub_a.publish("bk-1", msg)

            self.assertEqual(len(sock_a.sent), 1)
            self.assertEqual(len(published), 1)
            channel, raw = published[0]
            self.assertEqual(channel, PUBSUB_CHANNEL)

            # Origin replica must ignore its own echo
            self.assertFalse(await hub_a.handle_remote_envelope(raw))
            self.assertEqual(len(sock_a.sent), 1)

            # Peer replica delivers to both private & sanitized public sockets
            self.assertTrue(await hub_b.handle_remote_envelope(raw))
            self.assertEqual(len(sock_b.sent), 1)
            self.assertEqual(sock_b.sent[0]["data"]["booking_id"], "bk-1")
            self.assertEqual(len(pub_b.sent), 1)
            self.assertNotIn("booking_id", pub_b.sent[0]["data"])

        asyncio.run(run())

    def test_publish_works_without_redis(self):
        async def run():
            hub = BookingSocketHub()
            sock = _FakeSocket()
            await hub.connect("bk-2", sock)
            await hub.publish("bk-2", {"type": "status", "status": "arrived"})
            self.assertEqual(len(sock.sent), 1)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
