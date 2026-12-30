from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.security import create_access_token
from app.db.session import Base, get_db
from app.main import app
from app.models import Booking, ConversationSession, Service, User
from app.services import conversation_cache, conversation_memory


class PersistentChatbotMemoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        cls.TestingSession = sessionmaker(bind=cls.engine, autoflush=False, expire_on_commit=False)
        Base.metadata.create_all(bind=cls.engine)
        with cls.TestingSession() as db:
            cls.svc = Service(name="AC Repair", category="AC", worker_category="AC technician", description="Repair", base_price=499, duration="1 hour", active=True)
            cls.c1 = User(name="Alice", mobile="+919876522201", role="customer", is_verified=True, is_active=True)
            cls.c2 = User(name="Bob", mobile="+919876522202", role="customer", is_verified=True, is_active=True)
            cls.w1 = User(name="Worker One", mobile="+919876522203", role="worker", is_verified=True, is_active=True)
            db.add_all([cls.svc, cls.c1, cls.c2, cls.w1])
            db.flush()
            cls.b1 = Booking(
                code="BK-CHAT-1",
                customer_id=cls.c1.id,
                worker_id=cls.w1.id,
                service_id=cls.svc.id,
                scheduled_at=datetime.now(timezone.utc) + timedelta(days=1),
                address="RS Puram",
                base_amount=499,
                status="in_progress",
            )
            cls.b2 = Booking(
                code="BK-CHAT-2",
                customer_id=cls.c1.id,
                worker_id=cls.w1.id,
                service_id=cls.svc.id,
                scheduled_at=datetime.now(timezone.utc) + timedelta(days=2),
                address="Saibaba Colony",
                base_amount=499,
                status="accepted",
            )
            db.add_all([cls.b1, cls.b2])
            db.commit()
            cls.c1_id, cls.c2_id, cls.w1_id = cls.c1.id, cls.c2.id, cls.w1.id
            cls.b1_id, cls.b2_id = cls.b1.id, cls.b2.id

        def override_get_db():
            db = cls.TestingSession()
            try:
                yield db
            finally:
                db.close()

        cls._prev_override = app.dependency_overrides.get(get_db)
        app.dependency_overrides[get_db] = override_get_db
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        if cls._prev_override is not None:
            app.dependency_overrides[get_db] = cls._prev_override
        else:
            app.dependency_overrides.pop(get_db, None)
        cls.engine.dispose()

    def _headers(self, user_id: str, role: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_access_token(user_id, role)}"}

    def test_unauthenticated_cannot_access_chatbot_apis(self):
        self.assertEqual(self.client.get("/api/agent/sessions").status_code, 401)
        self.assertEqual(self.client.get("/api/agent/sessions/any-thread/messages").status_code, 401)
        self.assertEqual(self.client.post("/api/agent/sessions/any-thread/messages", json={"content": "hi"}).status_code, 401)
        self.assertEqual(self.client.post("/api/agent/chat", json={"message": "hi"}).status_code, 401)

    def test_persistent_isolated_booking_conversations_and_redis_fallback(self):
        h1 = self._headers(self.c1_id, "customer")
        h2 = self._headers(self.c2_id, "customer")
        hw = self._headers(self.w1_id, "worker")

        # Redis unavailable -> falls back seamlessly to PostgreSQL
        with patch.object(settings, "redis_url", "redis://127.0.0.1:6399/0"):
            m1 = self.client.post(
                "/api/agent/sessions/bk1-thread/messages",
                headers=h1,
                json={"role": "user", "content": "AC is leaking water", "booking_id": self.b1_id},
            )
            self.assertEqual(m1.status_code, 201, m1.text)
            # Users cannot spoof assistant messages via the client append endpoint
            m2 = self.client.post(
                "/api/agent/sessions/bk1-thread/messages",
                headers=h1,
                json={"role": "assistant", "content": "The technician will check the drain line."},
            )
            self.assertEqual(m2.status_code, 422, m2.text)

            # Separate booking has a separate conversation
            m3 = self.client.post(
                "/api/agent/sessions/bk2-thread/messages",
                headers=h1,
                json={"role": "user", "content": "When will arrival happen?", "booking_id": self.b2_id},
            )
            self.assertEqual(m3.status_code, 201, m3.text)

            # Restore full chronological history (cross-device / refresh simulation)
            hist1 = self.client.get("/api/agent/sessions/bk1-thread/messages", headers=h1)
            self.assertEqual(hist1.status_code, 200, hist1.text)
            body1 = hist1.json()
            self.assertEqual(body1["booking_code"], "BK-CHAT-1")
            self.assertEqual(body1["service_name"], "AC Repair")
            self.assertEqual([m["content"] for m in body1["messages"]], [
                "AC is leaking water",
            ])

            hist2 = self.client.get("/api/agent/sessions/bk2-thread/messages", headers=h1)
            self.assertEqual(hist2.status_code, 200)
            self.assertEqual([m["content"] for m in hist2.json()["messages"]], [
                "When will arrival happen?",
            ])

            # Cross-customer access blocked (cannot read or link another user's booking)
            self.assertEqual(self.client.get("/api/agent/sessions/bk1-thread/messages", headers=h2).status_code, 404)
            self.assertEqual(self.client.post(
                "/api/agent/sessions/bob-thread/messages",
                headers=h2,
                json={"role": "user", "content": "sneak", "booking_id": self.b1_id},
            ).status_code, 403)

            # Complete booking BK-CHAT-1 -> conversation archived, messages preserved!
            comp = self.client.patch(
                f"/api/bookings/{self.b1_id}/status",
                headers=hw,
                json={"status": "completed", "note": "Done"},
            )
            self.assertEqual(comp.status_code, 200, comp.text)

            after = self.client.get("/api/agent/sessions/bk1-thread/messages", headers=h1).json()
            self.assertEqual(after["status"], "completed")
            self.assertEqual(len(after["messages"]), 1)
            self.assertIsNotNone(after["closed_at"])

            # Active vs completed filtering works
            completed_list = self.client.get("/api/agent/sessions?status_filter=completed", headers=h1).json()["sessions"]
            active_list = self.client.get("/api/agent/sessions?status_filter=active", headers=h1).json()["sessions"]
            active_ids = [s["thread_id"] for s in active_list]
            self.assertEqual([s["thread_id"] for s in completed_list], ["bk1-thread"])
            self.assertIn("bk2-thread", active_ids)
            self.assertNotIn("bk1-thread", active_ids)

    def test_long_conversation_updates_rolling_summary_without_losing_rows(self):
        with self.TestingSession() as db:
            user = db.get(User, self.c1_id)
            session = conversation_memory.get_or_create_session(db, user, "long-summary-thread")
            for i in range(20):
                conversation_memory.append_message(db, session, "user" if i % 2 == 0 else "assistant", f"Message number {i}")
            db.refresh(session)
            self.assertEqual(session.message_count, 20)
            self.assertTrue(bool(session.rolling_summary))
            window = conversation_memory.build_context_window(db, session)
            self.assertEqual(len(window["messages"]), conversation_memory.CONTEXT_WINDOW_MESSAGES)
            self.assertTrue(bool(window["summary"]))


if __name__ == "__main__":
    unittest.main()
