import asyncio
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import jwt
from langchain_core.messages import AIMessage
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

WORKSPACE = Path(__file__).resolve().parents[2]
BACKEND_DIR = WORKSPACE / "backend"
MCP_DIR = WORKSPACE / "mcp"
BOW_DIR = WORKSPACE / "bow"

sys.path.insert(0, str(BOW_DIR))

from config import settings as bow_settings  # noqa: E402
from features.agent.context import build_agent_context, build_system_prompt  # noqa: E402
from features.agent.dependencies import get_agent_service  # noqa: E402
from features.agent.graph import trim_message_window  # noqa: E402
from features.agent.memory import ContextCache, MemoryStore  # noqa: E402
from features.agent.router import classify_intent_and_sentiment  # noqa: E402
from features.agent.schemas import AgentChatRequest  # noqa: E402
from features.agent.service import AgentService  # noqa: E402
import main as bow_main  # noqa: E402

BACKEND_PORT = 18010
MCP_PORT = 18011
BACKEND_URL = f"http://127.0.0.1:{BACKEND_PORT}"
MCP_URL = f"http://127.0.0.1:{MCP_PORT}/mcp"
MCP_HEALTH_URL = f"http://127.0.0.1:{MCP_PORT}/health"


class FakeGeminiToolLLM:
    """Deterministic fake chat model simulating gemini-4-live tool calls and greetings."""

    def __init__(self, service_id: int) -> None:
        self.service_id = service_id
        self._tools = []

    def bind_tools(self, tools):
        clone = FakeGeminiToolLLM(self.service_id)
        clone._tools = list(tools)
        return clone

    async def ainvoke(self, messages):
        last_msg = messages[-1]
        content = str(getattr(last_msg, "content", "")).strip().lower()
        if last_msg.__class__.__name__ == "ToolMessage":
            sched = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": f"call-{uuid4().hex[:8]}",
                        "name": "create_booking",
                        "args": {
                            "service_id": self.service_id,
                            "scheduled_at": sched,
                            "address": "42 Marina Road, Chennai",
                            "instructions": "Kitchen sink leak",
                        },
                    }
                ],
            )
        if "plumber" in content:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": f"call-{uuid4().hex[:8]}",
                        "name": "plan_booking_context",
                        "args": {"query": "plumbing"},
                    }
                ],
            )
        return AIMessage(content="How can I assist you with Daily utility today?")


def wait_for_http(url: str, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            r = httpx.get(url, timeout=1.5)
            if r.status_code < 500 or r.status_code == 503:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Service at {url} did not start within {timeout}s")


def start_process(cwd: Path, cmd: list[str], extra_env: dict[str, str]) -> subprocess.Popen:
    env = os.environ.copy()
    env.update(extra_env)
    return subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def stop_process(proc: subprocess.Popen | None) -> None:
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def make_gateway_service_token() -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": "svc:aigonic-backend",
            "iss": "aigonic-backend",
            "aud": "aigonic-bow",
            "iat": now,
            "exp": now + timedelta(seconds=60),
        },
        bow_settings.service_auth_secret,
        algorithm="HS256",
    )


def make_user_jwt(user_id: str, role: str) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": user_id,
            "role": role,
            "iss": "aigonic-backend",
            "aud": "aigonic-api",
            "token_type": "user",
            "iat": now,
            "exp": now + timedelta(minutes=15),
        },
        bow_settings.jwt_secret,
        algorithm="HS256",
    )


async def run_agent_tests() -> None:
    # 0. Unit checks on intent/sentiment-aware fast-path router
    r_hi = classify_intent_and_sentiment("hi!")
    assert r_hi.intent == "greeting" and r_hi.fast_path is True and r_hi.needs_full_context is False

    r_urg = classify_intent_and_sentiment("hi, pipe burst urgently!")
    assert r_urg.sentiment == "urgent" and r_urg.fast_path is False and r_urg.detected_category == "Plumbing"

    r_frust = classify_intent_and_sentiment("still waiting, nobody came, terrible")
    assert r_frust.sentiment == "frustrated" and r_frust.fast_path is False

    r_conf = classify_intent_and_sentiment("yes", has_pending_action=True)
    assert r_conf.intent == "confirm" and r_conf.fast_path is True
    print("[PASS] Intent & sentiment-aware fast-path router checks passed")

    engine = create_engine(bow_settings.sqlalchemy_database_url, pool_pre_ping=True)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as db:
        plumbing_id = db.execute(
            text(
                "SELECT id FROM services WHERE active = true "
                "AND (lower(name) LIKE '%plumb%' OR lower(category) LIKE '%plumb%') LIMIT 1"
            )
        ).scalar()
        assert plumbing_id is not None, "Expected active Plumbing service in DB"

    uid_a = f"agent-user-a-{uuid4().hex[:8]}"
    uid_b = f"agent-user-b-{uuid4().hex[:8]}"
    scoped_threads: list[str] = []

    with SessionLocal() as db:
        for uid, mob_end in [(uid_a, "811"), (uid_b, "812")]:
            db.execute(
                text(
                    "INSERT INTO users (id, name, email, mobile, role, is_verified, is_active, created_at, updated_at) "
                    "VALUES (:id, :name, :email, :mobile, 'customer', true, true, now(), now())"
                ),
                {
                    "id": uid,
                    "name": f"Agent Tester {uid[-4:]}",
                    "email": f"{uid}@test.local",
                    "mobile": f"+9199999{uuid4().hex[:4]}{mob_end}"[:20],
                },
            )
        db.commit()

    bow_settings.backend_url = BACKEND_URL
    bow_settings.mcp_server_url = MCP_URL

    backend_proc = None
    mcp_proc = None
    created_booking_ids: list[str] = []

    try:
        backend_proc = start_process(
            BACKEND_DIR,
            [str(BACKEND_DIR / ".venv/bin/python"), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(BACKEND_PORT)],
            {"LOGFIRE_SEND_TO_LOGFIRE": "false"},
        )
        wait_for_http(f"{BACKEND_URL}/api/health")

        mcp_proc = start_process(
            MCP_DIR,
            [str(MCP_DIR / ".venv/bin/python"), "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(MCP_PORT)],
            {"BACKEND_URL": BACKEND_URL, "MCP_HOST": "127.0.0.1", "MCP_PORT": str(MCP_PORT), "LOGFIRE_SEND_TO_LOGFIRE": "false"},
        )
        wait_for_http(MCP_HEALTH_URL)

        token_a = make_user_jwt(uid_a, "customer")
        token_b = make_user_jwt(uid_b, "customer")

        # 1. Context builder with urgency sentiment guidance
        ctx_a = await build_agent_context(token_a, location_hint="Chennai")
        sys_prompt = build_system_prompt(ctx_a, "voice", r_urg)
        assert ctx_a.name in sys_prompt and "URGENCY DETECTED" in sys_prompt
        print("[PASS] Context builder hydrated profile and urgency-aware prompt")

        # 2. FastAPI + PostgreSQL checkpointer + Fast-path routing via TestClient
        fake_service = AgentService(llm_factory=lambda: FakeGeminiToolLLM(plumbing_id))
        bow_main.app.dependency_overrides[get_agent_service] = lambda: fake_service

        with TestClient(bow_main.app) as client:
            health_res = client.get("/health")
            assert health_res.status_code == 200 and health_res.json()["checkpointer"] == "postgres", health_res.text

            # 2a. Missing auth and missing gateway X-Service-Token rejected
            assert client.post("/agent/chat", json={"message": "hi"}).status_code == 401
            assert client.post(
                "/agent/chat",
                headers={"Authorization": f"Bearer {token_a}"},
                json={"message": "hi"},
            ).status_code == 401

            svc_headers_a = {
                "Authorization": f"Bearer {token_a}",
                "X-Service-Token": make_gateway_service_token(),
            }
            svc_headers_b = {
                "Authorization": f"Bearer {token_b}",
                "X-Service-Token": make_gateway_service_token(),
            }

            # 2b. Fast-path greeting ("hi") skips Gemini & MCP context while persisting to Postgres checkpoint
            hi_res = client.post(
                "/agent/chat",
                headers=svc_headers_a,
                json={"message": "hi", "mode": "voice"},
            )
            assert hi_res.status_code == 200, hi_res.text
            hi_body = hi_res.json()
            assert hi_body["status"] == "completed"
            assert hi_body["intent"] == "greeting"
            assert hi_body["fast_path_used"] is True
            thread_id = hi_body["thread_id"]
            scoped_threads.append(f"{uid_a}:{thread_id}")
            print(f"[PASS] Fast-path handled 'hi' on thread {thread_id} (fast_path_used=True)")

            # 2c. Full-path urgent plumber request -> HITL gate
            book_res = client.post(
                "/agent/chat",
                headers=svc_headers_a,
                json={"message": "order a plumber urgently", "thread_id": thread_id, "mode": "voice"},
            )
            assert book_res.status_code == 200, book_res.text
            book_body = book_res.json()
            assert book_body["status"] == "awaiting_confirmation"
            assert book_body["sentiment"] == "urgent"
            assert book_body["fast_path_used"] is False
            assert book_body["pending_action"]["tool_name"] == "create_booking"

            # 2d. Thread isolation: User B cannot see User A's pending action
            t_b = client.get(
                f"/agent/threads/{thread_id}",
                headers=svc_headers_b,
            )
            assert t_b.status_code == 200 and t_b.json()["has_pending_action"] is False

            # 2e. WebSocket streaming + barge_in / ping control frames
            with client.websocket_connect("/agent/ws", headers=svc_headers_a) as ws:
                ws.send_json({"type": "ping"})
                assert ws.receive_json()["type"] == "pong"
                ws.send_json({"type": "barge_in"})
                assert ws.receive_json()["type"] == "barge_in_ack"
                ws.send_json({"message": "hi", "mode": "text"})
                msg1 = ws.receive_json()
                msg2 = ws.receive_json()
                assert msg1["type"] == "status"
                assert msg2["type"] == "response" and msg2["data"]["fast_path_used"] is True
                scoped_threads.append(f"{uid_a}:{msg2['data']['thread_id']}")
            print("[PASS] WebSocket /agent/ws streamed ping, barge_in, status + response")

        # 3. Restart survival test: create a BRAND-NEW AgentService pointing at Postgres
        restarted_service = AgentService(llm_factory=lambda: FakeGeminiToolLLM(plumbing_id))
        await restarted_service.startup()
        try:
            assert restarted_service.using_postgres_checkpointer is True
            state_after_restart = await restarted_service.get_thread_state(uid_a, thread_id)
            assert state_after_restart["checkpointer"] == "postgres"
            assert state_after_restart["has_pending_action"] is True
            assert state_after_restart["message_count"] >= 4

            # Voice fast-path confirmation ("yes") on the restarted service creates the booking!
            confirm_res = await restarted_service.handle_message(
                AgentChatRequest(message="yes", thread_id=thread_id, mode="voice"),
                token_a,
            )
            assert confirm_res.status == "completed" and confirm_res.fast_path_used is True
            assert confirm_res.ui_card and confirm_res.ui_card.type == "booking"
            created_booking = confirm_res.ui_card.items[0]
            created_booking_ids.append(created_booking["id"])
            assert created_booking["customer_id"] == uid_a
            print(f"[PASS] Postgres checkpoint & HITL pending action survived restart -> booked {created_booking['code']}")

            # Verify long-term memory write-back & TTL context cache
            mem = await MemoryStore().get(uid_a)
            assert mem.last_booking_code == created_booking["code"]
            assert mem.preferred_address == "42 Marina Road, Chennai"
            print(f"[PASS] Verified long-term memory persisted: last_booking={mem.last_booking_code}, category={mem.preferred_category}")

            # Verify message window trimming keeps HumanMessage boundary
            from langchain_core.messages import HumanMessage
            long_msgs = [HumanMessage(content=f"msg {i}") for i in range(30)]
            assert len(trim_message_window(long_msgs, max_messages=10)) == 10
        finally:
            await restarted_service.shutdown()

        # 4. Real AgentService (with real Gemini config) handles live turn OR degrades gracefully with MCP service cards
        bow_main.app.dependency_overrides.clear()
        real_service = AgentService()
        await real_service.startup()
        try:
            real_urg = await real_service.handle_message(
                AgentChatRequest(message="my pipe burst urgently", mode="voice"),
                token_a,
            )
            assert real_urg.sentiment == "urgent" and real_urg.spoken_text
            assert real_urg.ui_card and real_urg.ui_card.type in {"services", "confirmation"} and len(real_urg.ui_card.items) >= 1
            scoped_threads.append(f"{uid_a}:{real_urg.thread_id}")
            print(f"[PASS] Real AgentService handled urgent request cleanly (status={real_urg.status}, card={real_urg.ui_card.type}, model={real_urg.model})")
        finally:
            await real_service.shutdown()

        # 5. Deterministic degraded fallback when LLM fails still surfaces MCP service cards
        class FailingLLM:
            def bind_tools(self, _tools):
                return self

            async def ainvoke(self, _messages):
                raise RuntimeError("Simulated LLM outage")

        degraded_service = AgentService(llm_factory=FailingLLM)
        await degraded_service.startup()
        try:
            deg_urg = await degraded_service.handle_message(
                AgentChatRequest(message="my pipe burst urgently", mode="voice"),
                token_a,
            )
            assert deg_urg.status == "degraded" and deg_urg.sentiment == "urgent"
            assert deg_urg.ui_card and deg_urg.ui_card.type == "services" and len(deg_urg.ui_card.items) >= 1
            scoped_threads.append(f"{uid_a}:{deg_urg.thread_id}")
            print("[PASS] Degraded fallback returned MCP service cards when LLM failed")
        finally:
            await degraded_service.shutdown()

    finally:
        bow_main.app.dependency_overrides.clear()
        stop_process(mcp_proc)
        stop_process(backend_proc)
        with SessionLocal() as db:
            if created_booking_ids:
                db.execute(text("DELETE FROM booking_events WHERE booking_id = ANY(:ids)"), {"ids": created_booking_ids})
                db.execute(text("DELETE FROM notifications WHERE booking_id = ANY(:ids)"), {"ids": created_booking_ids})
                db.execute(text("DELETE FROM bookings WHERE id = ANY(:ids)"), {"ids": created_booking_ids})
            if scoped_threads:
                db.execute(text("DELETE FROM checkpoint_writes WHERE thread_id = ANY(:tids)"), {"tids": scoped_threads})
                db.execute(text("DELETE FROM checkpoint_blobs WHERE thread_id = ANY(:tids)"), {"tids": scoped_threads})
                db.execute(text("DELETE FROM checkpoints WHERE thread_id = ANY(:tids)"), {"tids": scoped_threads})
            db.execute(text("DELETE FROM conversation_session WHERE user_id = ANY(:uids)"), {"uids": [uid_a, uid_b]})
            db.execute(text("DELETE FROM agent_user_memories WHERE user_id = ANY(:uids)"), {"uids": [uid_a, uid_b]})
            db.execute(text("DELETE FROM agent_pending_actions WHERE user_id = ANY(:uids)"), {"uids": [uid_a, uid_b]})
            db.execute(text("DELETE FROM idempotency_records WHERE user_id = ANY(:uids)"), {"uids": [uid_a, uid_b]})
            db.execute(text("DELETE FROM users WHERE id = ANY(:uids)"), {"uids": [uid_a, uid_b]})
            db.commit()
        print("[PASS] Cleaned up synthetic test checkpoints and user rows")


if __name__ == "__main__":
    asyncio.run(run_agent_tests())
