import asyncio
from pathlib import Path
import sys
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

WORKSPACE = Path(__file__).resolve().parents[2]
BOW_DIR = WORKSPACE / "bow"
BACKEND_DIR = WORKSPACE / "backend"
sys.path.insert(0, str(BOW_DIR))
sys.path.insert(0, str(BACKEND_DIR))

from config import settings as bow_settings  # noqa: E402
from features.agent.context import build_system_prompt, get_static_system_prefix  # noqa: E402
from features.agent.conversation_store import ConversationStore  # noqa: E402
from features.agent.dependencies import get_agent_context, get_agent_service  # noqa: E402
from features.agent.memory import UserMemoryData  # noqa: E402
from features.agent.optimizer import (  # noqa: E402
    AgentCacheSuite,
    apply_token_budget,
    prune_stale_tool_messages,
    prune_tool_payload_for_llm,
)
from features.agent.schemas import AgentChatRequest  # noqa: E402
from features.agent.service import AgentService  # noqa: E402
from features.agent.summarizer import ConversationSummaryAgent  # noqa: E402
from features.mcp_bridge import mcp_client  # noqa: E402
import main as bow_main  # noqa: E402


class _MeteredToolThenAnswerLLM:
    """Fake LLM that executes a read tool first, then replies with provider usage_metadata."""

    def __init__(self, max_output_tokens: int | None = None):
        self.calls = 0
        self.max_output_tokens = max_output_tokens
        self.seen_system_prompts: list[str] = []

    def bind_tools(self, _tools):
        return self

    async def ainvoke(self, messages):
        self.calls += 1
        if messages:
            self.seen_system_prompts.append(str(messages[0].content))
        last = messages[-1]
        if isinstance(last, HumanMessage) and "plumber" in str(last.content).lower():
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call-tool-1",
                        "name": "find_services_and_professionals",
                        "args": {"query": "plumber"},
                    }
                ],
                usage_metadata={
                    "input_tokens": 210,
                    "output_tokens": 28,
                    "total_tokens": 238,
                    "input_token_details": {"cache_read": 90},
                },
            )
        return AIMessage(
            content="Deep Home Plumbing is INR 499.",
            usage_metadata={
                "input_tokens": 240,
                "output_tokens": 18,
                "total_tokens": 258,
                "input_token_details": {"cache_read": 120},
            },
        )


async def run_tests() -> None:
    # 1. Verify static prompt prefix is stable across users/times & selective context prunes noise.
    from features.agent.context import AgentUserContext
    from features.agent.router import classify_intent_and_sentiment

    p_text_1 = get_static_system_prefix("text")
    p_text_2 = get_static_system_prefix("text")
    assert p_text_1 == p_text_2

    ctx = AgentUserContext(
        user_id="u1",
        name="Anita",
        role="customer",
        saved_addresses=[{"label": f"Addr {i}", "address": f"{i} Main Rd"} for i in range(5)],
        recent_bookings=[{"id": f"b{i}", "code": f"WC-{i}", "service": "Clean", "status": "completed", "date": "2026-12-01"} for i in range(5)],
        user_memory=UserMemoryData(preferred_category="Plumbing"),
    )
    intent_book = classify_intent_and_sentiment("find plumber prices")
    prompt_book = build_system_prompt(
        ctx,
        "text",
        intent_book,
        rolling_summary="User wants quick repair",
        active_state={"category": "Plumbing"},
        retrieved_knowledge=["Pricing rule"],
    )
    assert prompt_book.startswith(p_text_1)
    assert "WC-" not in prompt_book, "Recent bookings should be excluded when intent is service_search"
    assert "Summary: User wants quick repair" in prompt_book

    # 2. Verify tool payload pruning and stale ToolMessage compaction.
    raw_catalog = {
        "services": [
            {
                "id": i,
                "name": f"Plumbing Fix {i}",
                "category": "Plumbing",
                "worker_category": "Plumbing",
                "description": "Long description " * 20,
                "base_price": 499.0,
                "duration": "1 hr",
                "rating": 4.9,
                "extra_unused": "X" * 200,
            }
            for i in range(8)
        ],
        "professionals": [
            {"id": f"w{i}", "name": f"Worker {i}", "category": "Plumbing", "is_available": True, "unused": "Y" * 100}
            for i in range(8)
        ],
    }
    compact_str, saved = prune_tool_payload_for_llm("find_services_and_professionals", raw_catalog)
    assert saved > 500, f"Expected substantial pruning, saved={saved}"
    assert "extra_unused" not in compact_str

    long_history = [
        HumanMessage(content="turn 1"),
        AIMessage(content="", tool_calls=[{"id": "c1", "name": "find_services_and_professionals", "args": {}}]),
        ToolMessage(content="{" + ("\"x\":1," * 60) + "}", tool_call_id="c1", name="find_services_and_professionals"),
        AIMessage(content="Found it."),
        HumanMessage(content="turn 2"),
        AIMessage(content="Second answer"),
        HumanMessage(content="turn 3"),
    ]
    pruned_history = prune_stale_tool_messages(long_history, keep_recent_messages=3)
    assert "[Archived tool output: find_services_and_professionals]" in str(pruned_history[2].content)
    budgeted = apply_token_budget(long_history, system_prompt=prompt_book, max_input_tokens=1500, max_messages=6)
    assert budgeted.messages[-1].content == "turn 3"
    print("[PASS] Prompt prefix, selective context, tool pruning, and token budget window verified")

    # 3. Verify ConversationStore + ConversationSummaryAgent + Caching + Metrics against real PostgreSQL.
    orig_trigger = bow_settings.summary_trigger_messages
    orig_keep = bow_settings.sliding_window_keep_messages
    orig_summary_llm = bow_settings.summary_use_llm
    orig_secret = bow_settings.service_auth_secret
    bow_settings.summary_trigger_messages = 4
    bow_settings.sliding_window_keep_messages = 2
    bow_settings.summary_use_llm = False
    bow_settings.service_auth_secret = ""

    uid = f"u-conv-{uuid4().hex[:8]}"
    engine = create_engine(bow_settings.sqlalchemy_database_url, pool_pre_ping=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    created_thread = f"thr-{uuid4().hex[:10]}"
    try:
        store = ConversationStore(session_factory=SessionLocal)
        llm_instances: list[_MeteredToolThenAnswerLLM] = []

        def _make_llm(max_output_tokens: int | None = None):
            inst = _MeteredToolThenAnswerLLM(max_output_tokens=max_output_tokens)
            llm_instances.append(inst)
            return inst

        svc = AgentService(llm_factory=_make_llm, conversation_store=store)
        profile = {"id": uid, "name": "Devika", "role": "customer", "is_verified": True}

        tool_calls_seen: list[str] = []

        async def _fake_call_tool(name: str, args: dict, _token: str):
            tool_calls_seen.append(name)
            if name == "find_services_and_professionals":
                return raw_catalog
            return []

        with patch.object(mcp_client, "fetch_user_profile", new=AsyncMock(return_value=profile)), \
             patch.object(mcp_client, "call_tool", side_effect=_fake_call_tool):

            # Turn 1: tool + answer -> hits LLM & MCP, populates ToolCache and conversation tables.
            r1 = await svc.handle_message(
                AgentChatRequest(message="Check plumber service pricing WC-261214-ABC123", thread_id=created_thread),
                "tok",
            )
            assert r1.token_usage is not None
            assert r1.token_usage["input_tokens"] == 450
            assert r1.token_usage["output_tokens"] == 46
            assert r1.token_usage["cached_input_tokens"] == 210
            assert llm_instances[-1].max_output_tokens == bow_settings.llm_max_output_tokens
            assert tool_calls_seen.count("find_services_and_professionals") == 1

            # Turn 2: repeated tool query -> hits ToolCache (no extra MCP call!).
            r2 = await svc.handle_message(
                AgentChatRequest(message="Check plumber service pricing WC-261214-ABC123", thread_id=created_thread),
                "tok",
            )
            assert tool_calls_seen.count("find_services_and_professionals") == 1, "ToolCache should prevent duplicate MCP calls"
            assert r2.token_usage["cache_hits"].get("tool", 0) >= 1

            # Turn 3 & 4: general/service_search question -> populates then hits SemanticCache (0 LLM tokens on repeat!).
            r3 = await svc.handle_message(
                AgentChatRequest(message="What are your service prices and available hours?", thread_id=created_thread),
                "tok",
            )
            calls_before = len(llm_instances)
            r4 = await svc.handle_message(
                AgentChatRequest(message="What are your service prices and available hours?", thread_id=created_thread),
                "tok",
            )
            assert len(llm_instances) == calls_before, "SemanticCache should bypass LLM on repeat info query"
            assert r4.token_usage["input_tokens"] == 0
            assert r4.token_usage["cache_hits"].get("semantic") is True

            # Turn 5: new query after total >= trigger (8 messages already stored) triggers ConversationSummaryAgent!
            r5 = await svc.handle_message(
                AgentChatRequest(message="Also check AC repair availability tomorrow morning", thread_id=created_thread),
                "tok",
            )
            assert r5.status == "completed"
            assert any("Summary:" in sp for sp in llm_instances[-1].seen_system_prompts), (
                "Summarized rolling_summary must be injected into system prompt"
            )
            history = await svc.get_session_history(uid, created_thread)
            assert history is not None
            sess = history["session"]
            msgs = history["messages"]
            assert len(msgs) == 10
            assert sess["summary_through_seq"] >= 6
            assert sess["rolling_summary"] != ""
            assert sess["active_state"].get("last_booking_code") == "WC-261214-ABC123"
            assert any(m["is_summarized"] for m in msgs[:6])
            assert any(m["metadata"] and m["metadata"]["input_tokens"] == 450 for m in msgs if m["role"] == "assistant")

            # Verify metrics aggregation
            metrics = await svc.get_usage_metrics(user_id=uid)
            assert metrics["executions"] == 5
            assert metrics["sessions"] == 1
            assert metrics["total_cached_input_tokens"] >= 210
            assert metrics["task_success_rate"] == 1.0
            assert metrics["tokens_per_tool_call"] > 0

        # 4. Verify REST endpoints (/agent/sessions, /agent/sessions/{id}/messages, /agent/metrics)
        from features.auth.tokens import verify_backend_service_token
        import jwt as _jwt
        from datetime import datetime, timedelta, timezone

        bow_settings.service_auth_secret = orig_secret or "test-shared-service-secret-32-bytes"
        now_dt = datetime.now(timezone.utc)
        svc_tok = _jwt.encode(
            {
                "sub": "svc:aigonic-backend",
                "iss": bow_settings.jwt_issuer,
                "aud": bow_settings.bow_jwt_audience,
                "iat": now_dt,
                "exp": now_dt + timedelta(seconds=60),
            },
            bow_settings.service_auth_secret,
            algorithm=bow_settings.jwt_algorithm,
        )
        verify_backend_service_token(svc_tok)
        ctx_api = AgentUserContext(user_id=uid, name="Devika", role="customer")
        bow_main.app.dependency_overrides[get_agent_service] = lambda: svc
        bow_main.app.dependency_overrides[get_agent_context] = lambda: ctx_api
        client = TestClient(bow_main.app)
        try:
            svc_hdrs = {"X-Service-Token": svc_tok}
            res_s = client.get("/agent/sessions", headers=svc_hdrs)
            assert res_s.status_code == 200, res_s.text
            assert len(res_s.json()["sessions"]) == 1

            res_m = client.get(f"/agent/sessions/{created_thread}/messages", headers=svc_hdrs)
            assert res_m.status_code == 200, res_m.text
            assert len(res_m.json()["messages"]) == 10

            res_metrics = client.get("/agent/metrics", headers=svc_hdrs)
            assert res_metrics.status_code == 200, res_metrics.text
            assert res_metrics.json()["executions"] == 5
        finally:
            bow_main.app.dependency_overrides.clear()

        print("[PASS] PostgreSQL conversation_session/message/message_metadata, summary agent, caches & metrics verified")
    finally:
        bow_settings.summary_trigger_messages = orig_trigger
        bow_settings.sliding_window_keep_messages = orig_keep
        bow_settings.summary_use_llm = orig_summary_llm
        bow_settings.service_auth_secret = orig_secret
        with SessionLocal() as db:
            db.execute(
                text("DELETE FROM conversation_session WHERE scoped_thread_id = :st"),
                {"st": f"{uid}:{created_thread}"},
            )
            db.execute(text("DELETE FROM agent_pending_actions WHERE user_id = :uid"), {"uid": uid})
            db.execute(text("DELETE FROM agent_user_memories WHERE user_id = :uid"), {"uid": uid})
            db.commit()


if __name__ == "__main__":
    asyncio.run(run_tests())
