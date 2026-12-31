import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.dependencies import get_db
from app.core.security import create_access_token
from app.db.session import Base
from app.endpoint.v1.shared import _seed
from app.main import app
from app.models import ConversationMessage, ConversationSession, MessageMetadata, User


class ConversationTablesAndGatewayTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        @event.listens_for(self.engine, "connect")
        def _fk_pragma(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        _seed(self.db)
        self.customer = self.db.scalar(select(User).where(User.role == "customer"))
        self.token = create_access_token(
            self.customer.id,
            self.customer.role,
            organization_id=self.customer.organization_id,
        )

        def _override_db():
            try:
                yield self.db
            finally:
                pass

        app.dependency_overrides[get_db] = _override_db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.db.close()

    def test_conversation_models_constraints_and_cascade_delete(self):
        sess = ConversationSession(
            scoped_thread_id=f"{self.customer.id}:thr-1",
            user_id=self.customer.id,
            thread_id="thr-1",
            mode="text",
            language="en",
            status="completed",
            rolling_summary="User requested plumbing help.",
            summary_through_seq=1,
            summary_token_count=6,
            active_state={"category": "Plumbing"},
            message_count=2,
            total_input_tokens=300,
            total_output_tokens=45,
            total_cached_input_tokens=100,
            total_tokens=345,
        )
        self.db.add(sess)
        self.db.flush()

        m1 = ConversationMessage(
            session_id=sess.id,
            seq=1,
            role="user",
            content="Need a plumber",
            token_estimate=4,
        )
        m2 = ConversationMessage(
            session_id=sess.id,
            seq=2,
            role="assistant",
            content="Pipe & Faucet Fix starts at INR 39.",
            token_estimate=9,
        )
        self.db.add_all([m1, m2])
        self.db.flush()

        meta = MessageMetadata(
            message_id=m2.id,
            session_id=sess.id,
            request_id="req-abc",
            model="gemini-4-live",
            intent="booking_create",
            sentiment="neutral",
            input_tokens=300,
            output_tokens=45,
            cached_input_tokens=100,
            total_tokens=345,
            agent_iterations=2,
            tool_call_count=1,
            tools_used=["plan_booking_context"],
            latency_ms=142.5,
            estimated_cost_usd=0.000061,
            cache_hits={"prompt": True, "tool": 0},
            budget_snapshot={"pruned_tool_messages": 0},
            task_succeeded=True,
        )
        self.db.add(meta)
        self.db.commit()

        # Verify duplicate (session_id, seq) is rejected by unique constraint
        self.db.add(ConversationMessage(session_id=sess.id, seq=1, role="user", content="dup"))
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()

        # Verify CASCADE delete removes messages and message_metadata cleanly
        self.db.delete(sess)
        self.db.commit()
        self.assertEqual(self.db.scalars(select(ConversationMessage)).all(), [])
        self.assertEqual(self.db.scalars(select(MessageMetadata)).all(), [])

    def test_agent_gateway_sessions_messages_and_metrics_routes(self):
        headers = {"Authorization": f"Bearer {self.token}"}
        sess = ConversationSession(
            scoped_thread_id=f"{self.customer.id}:thr-1",
            user_id=self.customer.id,
            thread_id="thr-1",
            mode="text",
            language="en",
            status="active",
            message_count=1,
            total_tokens=345,
        )
        self.db.add(sess)
        self.db.flush()
        self.db.add(ConversationMessage(session_id=sess.id, seq=1, role="user", content="hi", token_estimate=1))
        self.db.commit()

        mocked = AsyncMock(return_value={"executions": 1, "task_success_rate": 1.0})
        with patch("app.endpoint.v1.agent.router._proxy_bow_http", mocked):
            r_sessions = self.client.get("/api/agent/sessions?limit=10", headers=headers)
            r_msgs = self.client.get("/api/agent/sessions/thr-1/messages", headers=headers)
            r_metrics = self.client.get("/api/agent/metrics", headers=headers)

        self.assertEqual(r_sessions.status_code, 200)
        self.assertEqual(r_sessions.json()["sessions"][0]["thread_id"], "thr-1")
        self.assertEqual(r_msgs.status_code, 200)
        self.assertEqual(r_msgs.json()["messages"][0]["content"], "hi")
        self.assertEqual(r_metrics.status_code, 200)
        self.assertEqual(r_metrics.json()["executions"], 1)

        with patch(
            "app.endpoint.v1.agent.router._proxy_bow_http",
            AsyncMock(return_value={"thread_id": "thr-1", "status": "completed", "reply": "Hello!", "turn_persisted": True}),
        ):
            r_persisted = self.client.post(
                "/api/agent/chat",
                headers=headers,
                json={"thread_id": "thr-1", "message": "hello again"},
            )
        self.assertEqual(r_persisted.status_code, 200)
        self.assertEqual(len(self.db.scalars(select(ConversationMessage)).all()), 1)
