import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
import jwt
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

WORKSPACE = Path(__file__).resolve().parents[2]
BOW_DIR = WORKSPACE / "bow"
sys.path.insert(0, str(BOW_DIR))

from config import settings as bow_settings  # noqa: E402
from config.llm import GeminiLiveChatModel, _convert_messages, get_gemini_llm, is_live_model  # noqa: E402
from features.agent.context import build_mcp_tools  # noqa: E402
from features.agent.dependencies import get_agent_service  # noqa: E402
from features.agent.graph import trim_message_window  # noqa: E402
from features.agent.schemas import AgentChatRequest, AgentConfirmRequest  # noqa: E402
from features.agent.service import AgentService  # noqa: E402
from features.mcp_bridge import MCPAuthError, MCPUnavailableError, mcp_client  # noqa: E402
import main as bow_main  # noqa: E402


class StagedLLM:
    def __init__(self):
        self.calls = 0

    def bind_tools(self, _tools):
        return self

    async def ainvoke(self, messages):
        self.calls += 1
        last = messages[-1]
        content = str(getattr(last, "content", "")).lower()
        if "book" in content:
            sched = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
            return AIMessage(
                content="",
                tool_calls=[{
                    "id": f"call-{uuid4().hex[:6]}",
                    "name": "create_booking",
                    "args": {
                        "service_id": 1,
                        "scheduled_at": sched,
                        "address": "42 Marina Road, Chennai",
                        "instructions": "Pipe leak",
                    },
                }],
            )
        return AIMessage(content="Here is general information about electricians.")


class SlowLLM:
    def bind_tools(self, _tools):
        return self

    async def ainvoke(self, _messages):
        await asyncio.sleep(5.0)
        return AIMessage(content="Finished slowly")


async def run_regressions() -> None:
    # 1. trim_message_window keeps prior HumanMessage turn when tail ends with a fresh HumanMessage after tool calls
    msgs = [
        HumanMessage(content="turn 1"),
        AIMessage(content="reply 1"),
        HumanMessage(content="turn 2"),
        AIMessage(content="", tool_calls=[{"id": "c1", "name": "t", "args": {}}]),
        *[ToolMessage(content="ok", tool_call_id="c1", name="t") for _ in range(15)],
        HumanMessage(content="turn 3"),
    ]
    trimmed = trim_message_window(msgs, max_messages=10)
    assert any(isinstance(m, HumanMessage) and m.content == "turn 2" for m in trimmed), "Should keep turn 2 context"
    assert trimmed[-1].content == "turn 3"
    print("[PASS] trim_message_window preserves preceding HumanMessage turn after tool-call loop")

    # 2. Stale PendingAction cleared when user moves on, and preserved on MCPUnavailableError
    orig_secret = bow_settings.service_auth_secret
    bow_settings.service_auth_secret = ""
    uid = f"u-reg-{uuid4().hex[:8]}"
    engine = create_engine(bow_settings.sqlalchemy_database_url, pool_pre_ping=True)
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as db:
        db.execute(
            text(
                "INSERT INTO users (id, name, email, mobile, role, is_verified, is_active, created_at, updated_at) "
                "VALUES (:id, 'Reg Tester', :email, :mobile, 'customer', true, true, now(), now())"
            ),
            {"id": uid, "email": f"{uid}@test.local", "mobile": f"+919988{uuid4().hex[:6]}"[:20]},
        )
        db.commit()

    created_threads: list[str] = []
    try:
        svc = AgentService(llm_factory=StagedLLM)
        profile = {"id": uid, "name": "Tester", "role": "customer", "is_verified": True}

        with patch.object(mcp_client, "fetch_user_profile", new=AsyncMock(return_value=profile)), \
             patch.object(mcp_client, "call_tool", new=AsyncMock(return_value=[])):
            # Step A: trigger pending action
            res1 = await svc.handle_message(AgentChatRequest(message="book a plumber"), "tok")
            created_threads.append(f"{uid}:{res1.thread_id}")
            assert res1.status == "awaiting_confirmation"
            assert res1.pending_action is not None

            # Step B: user changes topic without confirming/rejecting -> pending action MUST be cleared
            res2 = await svc.handle_message(
                AgentChatRequest(message="actually tell me about electrical prices", thread_id=res1.thread_id),
                "tok",
            )
            assert res2.status == "completed"
            state2 = await svc.get_thread_state(uid, res1.thread_id)
            assert state2["has_pending_action"] is False, "Stale PendingAction was not cleared!"

            # Step C: trigger pending action again, simulate MCP 503 during confirmation -> pending action MUST survive
            res3 = await svc.handle_message(
                AgentChatRequest(message="book a plumber", thread_id=res1.thread_id),
                "tok",
            )
            assert res3.pending_action is not None

        with patch.object(mcp_client, "fetch_user_profile", new=AsyncMock(return_value=profile)), \
             patch.object(mcp_client, "call_tool", new=AsyncMock(side_effect=MCPUnavailableError("MCP down"))):
            failed = False
            try:
                await svc.handle_confirmation(
                    AgentConfirmRequest(
                        thread_id=res1.thread_id,
                        action_id=res3.pending_action.action_id,
                        decision="approve",
                    ),
                    "tok",
                )
            except MCPUnavailableError:
                failed = True
            assert failed
            state3 = await svc.get_thread_state(uid, res1.thread_id)
            assert state3["has_pending_action"] is True, "PendingAction must be preserved on transient MCPUnavailableError"

        # Retry succeeds and records confirmation turn in checkpoint!
        before_count = state3["message_count"]
        with patch.object(mcp_client, "fetch_user_profile", new=AsyncMock(return_value=profile)), \
             patch.object(mcp_client, "call_tool", new=AsyncMock(return_value={"id": "b-1", "code": "WC-261221-OK1", "status": "pending", "category": "Repairs", "address": "42 Marina Road"})):
            res4 = await svc.handle_confirmation(
                AgentConfirmRequest(
                    thread_id=res1.thread_id,
                    action_id=res3.pending_action.action_id,
                    decision="approve",
                ),
                "tok",
            )
            assert res4.status == "completed"
            state4 = await svc.get_thread_state(uid, res1.thread_id)
            assert state4["has_pending_action"] is False
            assert state4["message_count"] >= before_count + 2, "Confirmation turn must be recorded in checkpoint"
        print("[PASS] Stale PendingAction cleared on topic switch, preserved on 503 retry, and persisted to checkpoint")

        # 3. WebSocket /agent/ws auth validation, malformed JSON handling, and real barge_in cancellation
        gateway_secret = orig_secret or "test-gateway-secret-at-least-32-bytes"
        bow_settings.service_auth_secret = gateway_secret
        gateway_tok = jwt.encode(
            {
                "sub": "svc:aigonic-backend",
                "iss": bow_settings.jwt_issuer,
                "aud": bow_settings.bow_jwt_audience,
                "iat": datetime.now(timezone.utc),
                "exp": datetime.now(timezone.utc) + timedelta(seconds=60),
            },
            gateway_secret,
            algorithm=bow_settings.jwt_algorithm,
        )
        ws_headers = {"X-Service-Token": gateway_tok}
        slow_svc = AgentService(llm_factory=SlowLLM)
        bow_main.app.dependency_overrides[get_agent_service] = lambda: slow_svc
        try:
            with TestClient(bow_main.app) as client:
                # 3a. Invalid first-frame auth must be rejected with 401 before sending authenticated
                with patch.object(mcp_client, "fetch_user_profile", new=AsyncMock(side_effect=MCPAuthError("Invalid token"))):
                    with client.websocket_connect("/agent/ws", headers=ws_headers) as ws:
                        ws.send_json({"type": "auth", "token": "bad-token"})
                        err = ws.receive_json()
                        assert err["type"] == "error" and err["code"] == 401

                # 3b. Valid auth -> malformed JSON returns 400 without killing socket; barge_in cancels slow turn
                with patch.object(mcp_client, "fetch_user_profile", new=AsyncMock(return_value=profile)), \
                     patch.object(mcp_client, "call_tool", new=AsyncMock(return_value=[])):
                    with client.websocket_connect("/agent/ws", headers=ws_headers) as ws:
                        ws.send_json({"type": "auth", "token": "good-token"})
                        assert ws.receive_json()["type"] == "authenticated"

                        ws.send_text("not-json{")
                        bad_json = ws.receive_json()
                        assert bad_json["type"] == "error" and bad_json["code"] == 400

                        ws.send_json([1, 2, 3])
                        non_obj = ws.receive_json()
                        assert non_obj["type"] == "error" and non_obj["code"] == 400

                        ws.send_json({"message": "find an electrician", "mode": "voice"})
                        status_frame = ws.receive_json()
                        assert status_frame["type"] == "status"
                        ws.send_json({"type": "barge_in"})
                        ack = ws.receive_json()
                        assert ack["type"] == "barge_in_ack"
        finally:
            bow_main.app.dependency_overrides.clear()
        print("[PASS] WebSocket /agent/ws rejects invalid auth, handles bad payloads, and cancels slow turns on barge_in")

    # 4. GeminiLiveChatModel routing, message conversion, and Live WebSocket tool/text parsing
        assert is_live_model("gemini-4-live") is True
        assert is_live_model("gemini-2.5-flash") is False
        live_llm = get_gemini_llm(model="gemini-4-live")
        assert isinstance(live_llm, GeminiLiveChatModel)
        tools = build_mcp_tools("tok")
        bound_live = live_llm.bind_tools(tools)
        assert len(bound_live._tools) == len(tools)

        sys_inst, turns = _convert_messages([
            AIMessage(content="", tool_calls=[{"id": "c1", "name": "list_my_bookings", "args": {}}]),
            ToolMessage(content='[{"id": "b1"}]', tool_call_id="c1", name="list_my_bookings"),
        ])
        assert sys_inst is None and len(turns) == 2
        assert turns[0].role == "model" and turns[0].parts[0].function_call.name == "list_my_bookings"
        assert turns[1].role == "user" and turns[1].parts[0].function_response.response == {"result": [{"id": "b1"}]}

        from types import SimpleNamespace

        class FakeSession:
            def __init__(self, msgs):
                self._msgs = msgs
                self.sent = []

            async def send_client_content(self, *, turns, turn_complete):
                self.sent.append((turns, turn_complete))

            async def receive(self):
                for m in self._msgs:
                    yield m

        class FakeConnectCM:
            def __init__(self, session):
                self._session = session

            async def __aenter__(self):
                return self._session

            async def __aexit__(self, *_args):
                return False

        fake_tool_msg = SimpleNamespace(
            tool_call=SimpleNamespace(function_calls=[SimpleNamespace(id="fc1", name="plan_booking_context", args={"query": "plumber"})]),
            server_content=None,
            go_away=None,
        )
        fake_text_msg = SimpleNamespace(
            tool_call=None,
            server_content=SimpleNamespace(
                model_turn=None,
                output_transcription=SimpleNamespace(text="I found a plumbing service for you."),
                turn_complete=True,
            ),
            go_away=None,
        )
        for expected_kind, fake_msg in (("tool", fake_tool_msg), ("text", fake_text_msg)):
            sess = FakeSession([fake_msg])
            fake_client = SimpleNamespace(aio=SimpleNamespace(live=SimpleNamespace(connect=lambda **_kw: FakeConnectCM(sess))))
            with patch("config.llm.genai.Client", return_value=fake_client):
                out = await bound_live.ainvoke([HumanMessage(content="Book a plumber")])
                if expected_kind == "tool":
                    assert out.tool_calls and out.tool_calls[0]["name"] == "plan_booking_context"
                else:
                    assert out.content == "I found a plumbing service for you."
        print("[PASS] GeminiLiveChatModel bidiGenerateContent conversion and tool/text turns verified")

        # Regression: 'Create a booking for me' routes to booking_create (never 'general') and never leaks via global semantic cache
        from features.agent.router import classify_intent_and_sentiment
        from features.agent.optimizer import AgentCacheSuite

        create_intent = classify_intent_and_sentiment("Create a booking for me")
        assert create_intent.intent == "booking_create", f"Expected booking_create, got {create_intent}"
        cache_suite = AgentCacheSuite()
        cache_suite.set_semantic_reply(
            role="customer",
            language="en",
            intent=create_intent.intent,
            message="Create a booking for me",
            payload={"reply": "leaky reply"},
        )
        cache_suite.set_semantic_reply(
            role="customer",
            language="en",
            intent="general",
            message="Create a booking for me",
            payload={"reply": "leaky reply"},
        )
        assert cache_suite.get_semantic_reply(role="customer", language="en", intent="booking_create", message="Create a booking for me") is None
        assert cache_suite.get_semantic_reply(role="customer", language="en", intent="general", message="Create a booking for me") is None
        print("[PASS] Intent routing & semantic cache privacy guards verified")

        # Regression: DB-backed get_thread_state survives across fresh AgentService instances + Tamil confirm localized
        svc_ta = AgentService(llm_factory=StagedLLM)
        with patch.object(mcp_client, "fetch_user_profile", new=AsyncMock(return_value=profile)), \
             patch.object(mcp_client, "call_tool", new=AsyncMock(side_effect=lambda name, args, tok: (
                 {"id": "b-ta-1", "code": "WC-TA-001", "status": "pending", "service_name": "Plumbing", "address": "10 Anna Nagar", "base_amount": 299}
                 if name == "create_booking" else []
             ))):
            ta_turn = await svc_ta.handle_message(
                AgentChatRequest(message="book a plumber", language="ta"),
                "tok-ta",
            )
            created_threads.append(f"{uid}:{ta_turn.thread_id}")
            assert ta_turn.status == "awaiting_confirmation"
            # Fresh instance (no in-memory _thread_meta) still reads last_status from Postgres
            fresh_svc = AgentService(llm_factory=StagedLLM)
            remote_state = await fresh_svc.get_thread_state(uid, ta_turn.thread_id)
            assert remote_state["has_pending_action"] is True
            assert remote_state["last_status"] == "awaiting_confirmation"
            assert remote_state["last_model"] == bow_settings.gemini_model

            # Confirmation without passing language preserves Tamil thread language
            ta_confirm = await fresh_svc.handle_confirmation(
                AgentConfirmRequest(thread_id=ta_turn.thread_id, action_id=ta_turn.pending_action.action_id, decision="approve"),
                "tok-ta",
            )
            assert "உங்கள் முன்பதிவு WC-TA-001 உறுதி செய்யப்பட்டது." in ta_confirm.reply
            remote_after = await fresh_svc.get_thread_state(uid, ta_turn.thread_id)
            assert remote_after["last_status"] == "completed"

        # Verify tool payload pruner preserves explicit tool errors and passes up to 10 services
        import json
        from features.agent.optimizer import prune_tool_payload_for_llm

        pruned_err, _ = prune_tool_payload_for_llm("find_services_and_professionals", {"error": "Backend offline"})
        assert '"error":"Backend offline"' in pruned_err
        many_svcs = {
            "services": [
                {"id": i, "name": f"Svc {i}", "category": "Cat", "worker_category": "Cat", "base_price": 100}
                for i in range(1, 8)
            ],
            "professionals": [],
        }
        pruned_catalog, _ = prune_tool_payload_for_llm("find_services_and_professionals", many_svcs)
        assert len(json.loads(pruned_catalog)["services"]) == 7

        # Production GatewayAuthASGIMiddleware fails closed even if SERVICE_AUTH_SECRET is empty
        orig_env = bow_settings.app_env
        bow_settings.app_env = "production"
        bow_settings.service_auth_secret = ""
        try:
            with TestClient(bow_main.app) as prod_client:
                unauth_resp = prod_client.post("/agent/chat", json={"message": "hi"})
                assert unauth_resp.status_code == 401
        finally:
            bow_settings.app_env = orig_env
        print("[PASS] Multi-instance DB thread state, Tamil confirmation, and production auth fail-closed verified")
    finally:
        bow_settings.service_auth_secret = orig_secret
        with SessionLocal() as db:
            db.execute(text("DELETE FROM conversation_session WHERE user_id = :uid"), {"uid": uid})
            db.execute(text("DELETE FROM agent_user_memories WHERE user_id = :uid"), {"uid": uid})
            db.execute(text("DELETE FROM agent_pending_actions WHERE user_id = :uid"), {"uid": uid})
            if created_threads:
                db.execute(text("DELETE FROM checkpoint_writes WHERE thread_id = ANY(:tids)"), {"tids": created_threads})
                db.execute(text("DELETE FROM checkpoint_blobs WHERE thread_id = ANY(:tids)"), {"tids": created_threads})
                db.execute(text("DELETE FROM checkpoints WHERE thread_id = ANY(:tids)"), {"tids": created_threads})
            db.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": uid})
            db.commit()


if __name__ == "__main__":
    asyncio.run(run_regressions())
