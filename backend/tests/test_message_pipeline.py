import asyncio
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.security import create_access_token
from app.db.session import Base, get_db
from app.main import app
from app.models import Booking, Service, User
from app.realtime import BookingSocketHub


class MessagePipelineTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.TestingSessionLocal = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)

        with self.TestingSessionLocal() as db:
            self.customer = User(
                id="cust-1",
                name="Customer One",
                mobile="+919876543210",
                role="customer",
                is_verified=True,
                is_active=True,
            )
            self.other_customer = User(
                id="cust-2",
                name="Customer Two",
                mobile="+919876543211",
                role="customer",
                is_verified=True,
                is_active=True,
            )
            self.service = Service(
                id=1,
                name="Plumbing",
                category="Repairs",
                worker_category="Plumbing",
                description="Pipe and tap repair",
                base_price=299,
                active=True,
            )
            db.add_all([self.customer, self.other_customer, self.service])
            db.commit()

        def override_get_db():
            db = self.TestingSessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)
        self.token_1 = create_access_token(self.customer.id, "customer")
        self.token_2 = create_access_token(self.other_customer.id, "customer")

        self._orig_secret = settings.service_auth_secret
        self._orig_bow_url = settings.bow_url
        settings.service_auth_secret = "test-shared-service-secret-32-bytes"
        settings.bow_url = ""

    def tearDown(self):
        settings.service_auth_secret = self._orig_secret
        settings.bow_url = self._orig_bow_url
        app.dependency_overrides.clear()
        self.engine.dispose()

    def test_mcp_token_requires_service_token_on_backend(self):
        exch = self.client.post(
            "/api/auth/mcp-token",
            headers={"Authorization": f"Bearer {self.token_1}"},
        )
        self.assertEqual(exch.status_code, 200, exch.text)
        mcp_token = exch.json()["access_token"]

        # Direct call using delegated mcp_token without X-Service-Token must be rejected.
        rejected = self.client.get(
            "/api/bookings",
            headers={"Authorization": f"Bearer {mcp_token}"},
        )
        self.assertEqual(rejected.status_code, 401)

        # Delegated call with valid X-Service-Token from aigonic-mcp succeeds.
        import jwt
        now = datetime.now(timezone.utc)
        svc_tok = jwt.encode(
            {
                "sub": "svc:aigonic-mcp",
                "iss": "aigonic-mcp",
                "aud": settings.api_jwt_audience,
                "iat": now,
                "exp": now + timedelta(seconds=60),
            },
            settings.service_auth_secret,
            algorithm=settings.jwt_algorithm,
        )
        allowed = self.client.get(
            "/api/bookings",
            headers={"Authorization": f"Bearer {mcp_token}", "X-Service-Token": svc_tok},
        )
        self.assertEqual(allowed.status_code, 200, allowed.text)

    def test_booking_create_idempotency_and_update_and_cancel(self):
        sched = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        payload = {
            "service_id": 1,
            "scheduled_at": sched,
            "address": "42 Marina Road, Chennai",
            "instructions": "Kitchen sink leak",
        }
        headers = {"Authorization": f"Bearer {self.token_1}", "Idempotency-Key": "idem-abc-1"}

        r1 = self.client.post("/api/bookings", json=payload, headers=headers)
        self.assertEqual(r1.status_code, 201, r1.text)
        r2 = self.client.post("/api/bookings", json=payload, headers=headers)
        self.assertEqual(r2.status_code, 201, r2.text)
        self.assertEqual(r1.json()["id"], r2.json()["id"])

        conflict = self.client.post(
            "/api/bookings",
            json={**payload, "address": "Different Address 99"},
            headers=headers,
        )
        self.assertEqual(conflict.status_code, 409)

        booking_id = r1.json()["id"]
        with self.TestingSessionLocal() as db:
            rows = db.scalars(select(Booking)).all()
            self.assertEqual(len(rows), 1)

        # Other customer cannot update
        other_patch = self.client.patch(
            f"/api/bookings/{booking_id}",
            json={"address": "Hacked Address"},
            headers={"Authorization": f"Bearer {self.token_2}"},
        )
        self.assertEqual(other_patch.status_code, 404)

        # Owning customer updates address
        upd = self.client.patch(
            f"/api/bookings/{booking_id}",
            json={"address": "10 Anna Nagar, Chennai"},
            headers={"Authorization": f"Bearer {self.token_1}"},
        )
        self.assertEqual(upd.status_code, 200, upd.text)
        self.assertEqual(upd.json()["address"], "10 Anna Nagar, Chennai")

        # Owning customer cancels via /cancel
        can = self.client.post(
            f"/api/bookings/{booking_id}/cancel",
            json={"reason": "No longer needed"},
            headers={"Authorization": f"Bearer {self.token_1}"},
        )
        self.assertEqual(can.status_code, 200, can.text)
        self.assertEqual(can.json()["status"], "cancelled")

    def test_backend_uses_persistent_bow_gateway_only(self):
        # Legacy backend AI endpoints are removed
        removed = self.client.post("/api/ai/chat", json={"message": "hello", "language": "ta"})
        self.assertIn(removed.status_code, {404, 405})

        # Unauthenticated /api/agent/chat is rejected
        unauth = self.client.post("/api/agent/chat", json={"message": "hi"})
        self.assertEqual(unauth.status_code, 401)

        with patch.object(settings, "bow_url", "http://bow.test"), \
             patch("app.endpoint.v1.agent.router._proxy_bow_http", new=AsyncMock(return_value={
            "thread_id": "thr-123",
            "status": "completed",
            "mode": "text",
            "reply": "BOW handled your message.",
            "spoken_text": "BOW handled your message.",
            "model": "gemini-4-live",
        })):
            res = self.client.post(
                "/api/agent/chat",
                headers={"Authorization": f"Bearer {self.token_1}"},
                json={"message": "hi"},
            )
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertEqual(body["status"], "completed")
            self.assertEqual(body["thread_id"], "thr-123")

    def test_booking_socket_hub_publish_is_safe_during_concurrent_disconnect(self):
        hub = BookingSocketHub()

        class FakeWS:
            def __init__(self, on_send=None):
                self.sent = []
                self.on_send = on_send

            async def accept(self):
                pass

            async def send_json(self, msg):
                self.sent.append(msg)
                if self.on_send:
                    self.on_send()

        ws2 = FakeWS()
        ws1 = FakeWS(on_send=lambda: hub.disconnect("b-1", ws2))

        async def run():
            await hub.connect("b-1", ws1)
            await hub.connect("b-1", ws2)
            await hub.publish("b-1", {"type": "location", "data": {}})

        asyncio.run(run())
        self.assertEqual(len(ws1.sent), 1)

    def test_agent_gateway_supports_cookie_auth_and_thread_forwarding(self):
        from app.core.dependencies import AUTH_COOKIE_NAME

        self.client.cookies.set(AUTH_COOKIE_NAME, self.token_1)
        try:
            with patch.object(settings, "bow_url", "http://bow.test"), \
                 patch("app.endpoint.v1.agent.router._proxy_bow_http", new=AsyncMock(return_value={
                "thread_id": "thr-cookie-1",
                "status": "awaiting_confirmation",
                "mode": "text",
                "reply": "Please confirm before I proceed.",
                "spoken_text": "Please confirm before I proceed.",
                "pending_action": {
                    "action_id": "act-123",
                    "tool_name": "create_booking",
                    "summary": "Create booking for service #1",
                    "arguments": {"service_id": 1},
                },
                "model": "gemini-4-live",
            })) as mock_proxy:
                chat_res = self.client.post(
                    "/api/agent/chat",
                    json={"message": "book a plumber", "thread_id": "thr-cookie-1", "mode": "voice", "language": "en"},
                )
                self.assertEqual(chat_res.status_code, 200, chat_res.text)
                self.assertEqual(chat_res.json()["thread_id"], "thr-cookie-1")
                self.assertEqual(chat_res.json()["pending_action"]["action_id"], "act-123")
                self.assertEqual(mock_proxy.call_args.kwargs["json_body"]["thread_id"], "thr-cookie-1")
                self.assertEqual(mock_proxy.call_args.kwargs["json_body"]["mode"], "voice")

                confirm_res = self.client.post(
                    "/api/agent/confirm",
                    json={"thread_id": "thr-cookie-1", "action_id": "act-123", "decision": "approve", "mode": "text"},
                )
                self.assertEqual(confirm_res.status_code, 200, confirm_res.text)
                thread_res = self.client.get("/api/agent/threads/thr-cookie-1")
                self.assertEqual(thread_res.status_code, 200, thread_res.text)
        finally:
            self.client.cookies.clear()

    def test_booking_location_websocket_accepts_header_and_query_token_and_rejects_invalid(self):
        with self.TestingSessionLocal() as db:
            booking = Booking(
                code="WC-WS-1",
                customer_id=self.customer.id,
                service_id=self.service.id,
                scheduled_at=datetime.now(timezone.utc) + timedelta(hours=2),
                address="42 Marina Road, Chennai",
                base_amount=299,
                status="accepted",
            )
            db.add(booking)
            db.commit()
            booking_id = booking.id

        # Query token connects cleanly
        with self.client.websocket_connect(f"/api/ws/bookings/{booking_id}/location?token={self.token_1}") as ws:
            self.assertIsNotNone(ws)

        # Authorization header connects cleanly without query token
        with self.client.websocket_connect(
            f"/api/ws/bookings/{booking_id}/location",
            headers={"Authorization": f"Bearer {self.token_1}"},
        ) as ws:
            self.assertIsNotNone(ws)

        # Other customer is rejected with 1008
        from starlette.websockets import WebSocketDisconnect
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect(f"/api/ws/bookings/{booking_id}/location?token={self.token_2}"):
                pass

    def test_vercel_localhost_bow_url_normalizes_and_reports_diagnostic_503(self):
        from app.core.config import Settings

        with patch.dict("os.environ", {"VERCEL": "1", "BOW_URL": "http://127.0.0.1:8002"}):
            vercel_settings = Settings(_env_file=None)
            self.assertEqual(vercel_settings.bow_url, "")

        with patch.dict("os.environ", {"VERCEL": "1", "BOW_URL": "bow.example.com/"}):
            schemeless_settings = Settings(_env_file=None)
            self.assertEqual(schemeless_settings.bow_url, "https://bow.example.com")

        with patch.object(settings, "bow_url", ""):
            res = self.client.post(
                "/api/agent/chat",
                headers={"Authorization": f"Bearer {self.token_1}"},
                json={"message": "hi"},
            )
            self.assertEqual(res.status_code, 503)
            self.assertIn("BOW_URL", res.json()["detail"])

            health_res = self.client.get("/api/health")
            self.assertEqual(health_res.status_code, 200)
            self.assertNotIn("ai_configured", health_res.json())
            self.assertFalse(health_res.json()["bow"]["reachable"])
            self.assertIn("BOW_URL", health_res.json()["bow"]["error"])

    def test_production_startup_rejects_default_or_weak_jwt_secret(self):
        from app.main import validate_production_security

        with patch.object(settings, "app_env", "production"), \
             patch.object(settings, "jwt_secret", "change-this-development-secret-before-deployment"):
            with self.assertRaises(RuntimeError):
                validate_production_security()

        with patch.object(settings, "app_env", "production"), \
             patch.object(settings, "jwt_secret", "short-secret"):
            with self.assertRaises(RuntimeError):
                validate_production_security()

        with patch.object(settings, "app_env", "production"), \
             patch.object(settings, "jwt_secret", "a-strong-production-secret-at-least-32-bytes"), \
             patch.object(settings, "admin_password", "A-Strong-Unique-Admin-Password!"):
            validate_production_security()

    def test_startup_validates_service_auth_secret_without_leaking(self):
        from app.main import validate_service_auth_config

        with patch.object(settings, "app_env", "development"), \
             patch.object(settings, "service_auth_secret", ""):
            with self.assertRaises(RuntimeError) as ctx:
                validate_service_auth_config()
            self.assertIn("SERVICE_AUTH_SECRET", str(ctx.exception))

        short_val = "short-secret-value"
        with patch.object(settings, "app_env", "production"), \
             patch.object(settings, "service_auth_secret", short_val):
            with self.assertRaises(RuntimeError) as ctx:
                validate_service_auth_config()
            self.assertNotIn(short_val, str(ctx.exception))

        with patch.object(settings, "app_env", "production"), \
             patch.object(settings, "service_auth_secret", "replace-with-shared-service-secret"):
            with self.assertRaises(RuntimeError):
                validate_service_auth_config()

        with patch.object(settings, "app_env", "development"), \
             patch.object(settings, "service_auth_secret", "a-strong-dev-service-secret-at-least-32-bytes"):
            validate_service_auth_config()


if __name__ == "__main__":
    unittest.main()
