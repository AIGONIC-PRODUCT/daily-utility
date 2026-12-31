import asyncio
import inspect
import os
import time
from typing import Any, Callable
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage
import logfire

from config.llm import get_gemini_llm
from config.logging_setup import get_logger, get_request_id, set_request_stage
from config.settings import settings

logger = get_logger("agent.service")
from features.agent.checkpointer import CheckpointManager, PendingActionStore
from features.agent.context import (
    AgentUserContext,
    build_agent_context,
    build_mcp_tools,
    build_system_prompt,
    get_static_system_prefix,
)
from features.agent.conversation_store import ConversationStore
from features.agent.formatter import (
    build_degraded_response,
    build_ui_card,
    extract_ai_text,
    format_spoken_text,
)
from features.agent.graph import build_agent_graph
from features.agent.memory import ContextCache, MemoryStore
from features.agent.optimizer import AgentCacheSuite, estimate_tokens, extract_turn_usage
from features.agent.router import IntentSentimentResult, classify_intent_and_sentiment
from features.agent.schemas import (
    AgentChatRequest,
    AgentConfirmRequest,
    AgentResponse,
    PendingAction,
    UICard,
)
from features.agent.summarizer import ConversationSummaryAgent
from features.mcp_bridge import (
    MCPAuthError,
    MCPToolCallError,
    MCPUnavailableError,
    mcp_client,
)


def _build_llm(llm_factory: Callable[..., Any], *, max_output_tokens: int) -> Any:
    """Invoke llm_factory passing max_output_tokens only when accepted by its signature."""
    try:
        sig = inspect.signature(llm_factory)
        if "max_output_tokens" in sig.parameters or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        ):
            return llm_factory(max_output_tokens=max_output_tokens)
    except (ValueError, TypeError):
        pass
    return llm_factory()


class AgentService:
    """Manages PostgreSQL checkpoints, conversation/telemetry tables, token budgeting, and HITL."""

    def __init__(
        self,
        llm_factory: Callable[..., Any] = get_gemini_llm,
        conversation_store: ConversationStore | None = None,
    ) -> None:
        self._checkpoint_mgr = CheckpointManager()
        self._pending_store = PendingActionStore()
        self._context_cache = ContextCache(ttl_seconds=30.0)
        self._memory_store = MemoryStore()
        self._caches = AgentCacheSuite()
        self._conv_store = conversation_store or ConversationStore()
        self._summary_agent = ConversationSummaryAgent(
            store=self._conv_store,
            caches=self._caches,
            llm_factory=llm_factory,
        )
        self._graph = build_agent_graph(self._checkpoint_mgr.checkpointer)
        self._llm_factory = llm_factory
        self._startup_lock: asyncio.Lock | None = None
        self._startup_lock_loop: asyncio.AbstractEventLoop | None = None

    @property
    def using_postgres_checkpointer(self) -> bool:
        return self._checkpoint_mgr.using_postgres

    async def startup(self) -> None:
        loop = asyncio.get_running_loop()
        if self._startup_lock is None or self._startup_lock_loop is not loop:
            self._startup_lock = asyncio.Lock()
            self._startup_lock_loop = loop
        async with self._startup_lock:
            checkpointer = await self._checkpoint_mgr.startup()
            self._graph = build_agent_graph(checkpointer)

    async def _ensure_serverless_started(self) -> None:
        if os.getenv("VERCEL") == "1" and not self._checkpoint_mgr.is_loop_ready:
            await self.startup()

    async def shutdown(self) -> None:
        await self._checkpoint_mgr.shutdown()

    @staticmethod
    def _scoped_thread_id(user_id: str, thread_id: str | None) -> tuple[str, str]:
        public_thread = (thread_id or f"thr-{uuid4().hex[:12]}").strip()
        return public_thread, f"{user_id}:{public_thread}"

    async def get_thread_state(self, user_id: str, thread_id: str) -> dict[str, Any]:
        await self._ensure_serverless_started()
        scoped = f"{user_id}:{thread_id}"
        pending = await self._pending_store.get(scoped)
        sess_data = await self._conv_store.get_session_with_messages(scoped)
        sess = sess_data.get("session") if sess_data else None
        snapshot = await self._graph.aget_state({"configurable": {"thread_id": scoped}})
        ckpt_count = len((snapshot.values or {}).get("messages", [])) if snapshot else 0
        db_count = int(sess.get("message_count") or 0) if sess else 0
        return {
            "thread_id": thread_id,
            "has_pending_action": pending is not None,
            "pending_action": pending.model_dump() if pending else None,
            "message_count": max(ckpt_count, db_count),
            "checkpointer": "postgres" if self.using_postgres_checkpointer else "memory",
            "last_status": sess.get("status") if sess else None,
            "last_model": (sess.get("last_model") if sess else None) or settings.gemini_model,
        }

    async def list_user_sessions(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        return await self._conv_store.list_sessions(user_id, limit=limit)

    async def get_session_history(self, user_id: str, thread_id: str) -> dict[str, Any] | None:
        scoped = f"{user_id}:{thread_id}"
        return await self._conv_store.get_session_with_messages(scoped)

    async def get_usage_metrics(self, user_id: str | None = None) -> dict[str, Any]:
        return await self._conv_store.get_metrics(user_id=user_id)

    async def _record_turn(self, scoped_thread: str, user_text: str, reply_text: str) -> None:
        """Persist a completed confirmation or degraded turn to the thread checkpoint."""
        cfg = {"configurable": {"thread_id": scoped_thread}}
        try:
            snapshot = await self._graph.aget_state(cfg)
            msgs = (snapshot.values or {}).get("messages", []) if snapshot else []
            last_msg = msgs[-1] if msgs else None
            to_append: list[Any] = []
            if not (isinstance(last_msg, HumanMessage) and last_msg.content == user_text):
                to_append.append(HumanMessage(content=user_text))
            to_append.append(AIMessage(content=reply_text))
            await self._graph.aupdate_state(cfg, {"messages": to_append, "pending_action": None})
        except Exception as exc:
            logfire.warn("bow.agent.checkpoint_record_failed", error_type=type(exc).__name__)

    @staticmethod
    def _fast_path_reply_text(
        ctx: AgentUserContext,
        intent_info: IntentSentimentResult,
        language: str = "en",
    ) -> str:
        if ctx.role == "worker":
            if intent_info.intent == "help":
                return (
                    f"Hi {ctx.name}, I can check your job offers, help accept or reject assignments, "
                    "update job progress with customer OTPs, and read/send booking messages."
                )
            return (
                f"Hi {ctx.name}! Ready to help with your jobs. "
                "Ask me to show your offers, accept a booking, or update a job status."
            )
        if language == "ta":
            if intent_info.intent == "help":
                return f"வணக்கம் {ctx.name}, பிளம்பர் அல்லது வீட்டு சேவைகளைத் தேடவும், முன்பதிவு செய்யவும், மாற்றவும் அல்லது ரத்து செய்யவும் நான் உதவுவேன்."
            return f"வணக்கம் {ctx.name}! இன்று நான் உங்களுக்கு எவ்வாறு உதவலாம்? சேவைகளைத் தேட அல்லது உங்கள் முன்பதிவுகளைப் பார்க்கக் கேளுங்கள்."
        if language == "hi":
            if intent_info.intent == "help":
                return f"नमस्ते {ctx.name}, मैं प्लंबर या घरेलू सेवाएं खोजने, बुकिंग शेड्यूल करने, बदलने या रद्द करने में आपकी मदद कर सकता हूँ।"
            return f"नमस्ते {ctx.name}! आज मैं आपकी क्या मदद कर सकता हूँ? आप सेवाएं खोजने या अपनी बुकिंग देखने के लिए कह सकते हैं।"
        if intent_info.intent == "help":
            return (
                f"Hi {ctx.name}, I can help you find plumbers or home services, "
                "schedule or update appointments, check invoices/payments, and review completed services."
            )
        if ctx.user_memory.preferred_category:
            return (
                f"Hi {ctx.name}! How can I help you today? "
                f"You can ask me to book {ctx.user_memory.preferred_category.lower()} or check your bookings."
            )
        return (
            f"Hi {ctx.name}! How can I help you today? "
            "You can ask me to order a plumber, find a service, or check your bookings."
        )

    async def handle_message(
        self,
        request: AgentChatRequest,
        user_bearer_token: str,
    ) -> AgentResponse:
        """Process a voice/text message through the Customer or Worker agent."""
        await self._ensure_serverless_started()
        started = time.perf_counter()
        set_request_stage("agent.fetch_profile")
        profile = await mcp_client.fetch_user_profile(user_bearer_token)
        user_id = str(profile["id"])
        role = str(profile.get("role") or "customer")
        public_thread_id, scoped_thread = self._scoped_thread_id(user_id, request.thread_id)
        req_id = get_request_id()

        session_row = await self._conv_store.ensure_session(
            scoped_thread_id=scoped_thread,
            user_id=user_id,
            thread_id=public_thread_id,
            organization_id=profile.get("organization_id"),
            mode=request.mode,
            language=request.language,
            model=settings.gemini_model,
            booking_id=request.booking_id,
        )

        set_request_stage("agent.check_pending")
        existing_pending = await self._pending_store.get(scoped_thread)
        intent_info = classify_intent_and_sentiment(
            request.message,
            has_pending_action=(existing_pending is not None),
            role=role,
        )
        logger.debug(
            "handle_message agent=%s user=%s thread=%s mode=%s lang=%s intent=%s sentiment=%s fast_path=%s has_pending=%s",
            "worker_agent" if role == "worker" else "customer_agent",
            user_id,
            public_thread_id,
            request.mode,
            request.language,
            intent_info.intent,
            intent_info.sentiment,
            intent_info.fast_path,
            existing_pending is not None,
        )

        if existing_pending and intent_info.intent in {"confirm", "reject"}:
            decision = "approve" if intent_info.intent == "confirm" else "reject"
            return await self.handle_confirmation(
                AgentConfirmRequest(
                    thread_id=public_thread_id,
                    action_id=existing_pending.action_id,
                    decision=decision,
                    mode=request.mode,
                    note=request.message,
                ),
                user_bearer_token,
                user_id=user_id,
                user_role=role,
                intent_info=intent_info,
            )

        with logfire.span(
            "bow.agent.handle_message",
            user_id=user_id,
            role=profile.get("role"),
            thread_id=public_thread_id,
            mode=request.mode,
            intent=intent_info.intent,
            sentiment=intent_info.sentiment,
            fast_path=intent_info.fast_path,
            checkpointer="postgres" if self.using_postgres_checkpointer else "memory",
        ):
            set_request_stage("agent.build_context")
            ctx = await build_agent_context(
                user_bearer_token,
                profile=profile,
                location_hint=request.location,
                include_mcp_context=intent_info.needs_full_context,
                context_cache=self._context_cache,
                memory_store=self._memory_store,
            )

            rolling_summary, active_state, summary_cache_hit = await self._summary_agent.prepare_context_summary(
                session=session_row,
                scoped_thread_id=scoped_thread,
            )

            if intent_info.fast_path:
                set_request_stage("agent.fast_path")
                if existing_pending:
                    await self._pending_store.delete(scoped_thread)
                fast_reply = self._fast_path_reply_text(ctx, intent_info, request.language)
                await self._graph.ainvoke(
                    {
                        "messages": [HumanMessage(content=request.message)],
                        "system_prompt": "",
                        "pending_action": None,
                        "tools_used": [],
                        "last_tool_payload": None,
                        "fast_path_reply": fast_reply,
                    },
                    config={"configurable": {"thread_id": scoped_thread}},
                )
                latency_ms = round((time.perf_counter() - started) * 1000, 2)
                fast_card = UICard(
                    type="info",
                    title=f"Welcome, {ctx.name}",
                    subtitle="Ready to help with services and bookings.",
                )
                token_usage = {
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cached_input_tokens": 0,
                    "total_tokens": 0,
                    "agent_iterations": 0,
                    "estimated_cost_usd": 0.0,
                    "cache_hits": {"fast_path": True},
                }
                fast_persisted = False
                if session_row:
                    fast_persisted = (
                        await self._conv_store.record_turn(
                            session_id=session_row["id"],
                            user_text=request.message,
                            assistant_text=fast_reply,
                            spoken_text=format_spoken_text(fast_reply),
                            status="completed",
                            model=settings.gemini_model,
                            mode=request.mode,
                            language=request.language,
                            request_id=req_id,
                            intent=intent_info.intent,
                            sentiment=intent_info.sentiment,
                            fast_path_used=True,
                            input_tokens=0,
                            output_tokens=0,
                            cached_input_tokens=0,
                            total_tokens=0,
                            agent_iterations=0,
                            tools_used=[],
                            latency_ms=latency_ms,
                            estimated_cost_usd=0.0,
                            cache_hits=token_usage["cache_hits"],
                            budget_snapshot={"summary_tokens": estimate_tokens(rolling_summary)},
                            ui_card=fast_card.model_dump(mode="json"),
                            pending_action=None,
                            active_state_patch={"last_intent": intent_info.intent},
                            task_succeeded=True,
                        )
                    ) is not None
                logfire.info(
                    "bow.agent.fast_path_completed",
                    user_id=ctx.user_id,
                    thread_id=public_thread_id,
                    intent=intent_info.intent,
                    sentiment=intent_info.sentiment,
                    latency_ms=latency_ms,
                )
                return AgentResponse(
                    thread_id=public_thread_id,
                    status="completed",
                    mode=request.mode,
                    reply=fast_reply,
                    spoken_text=format_spoken_text(fast_reply),
                    ui_card=fast_card,
                    model=settings.gemini_model,
                    intent=intent_info.intent,
                    sentiment=intent_info.sentiment,
                    fast_path_used=True,
                    agent_role=ctx.role,
                    token_usage=token_usage,
                    turn_persisted=fast_persisted,
                )

            # Check Semantic Cache for repeatable informational/general catalog queries (0 LLM tokens).
            semantic_hit_payload = self._caches.get_semantic_reply(
                role=ctx.role,
                language=request.language,
                intent=intent_info.intent,
                message=request.message,
                user_id=ctx.user_id,
                location=request.location,
            )
            if semantic_hit_payload is not None and not existing_pending:
                set_request_stage("agent.semantic_cache_hit")
                cached_reply = str(semantic_hit_payload.get("reply") or "")
                cached_card = semantic_hit_payload.get("ui_card")
                cached_tools = list(semantic_hit_payload.get("tools_used") or [])
                await self._record_turn(scoped_thread, request.message, cached_reply)
                latency_ms = round((time.perf_counter() - started) * 1000, 2)
                token_usage = {
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cached_input_tokens": 0,
                    "total_tokens": 0,
                    "agent_iterations": 0,
                    "estimated_cost_usd": 0.0,
                    "cache_hits": {"semantic": True, "summary": summary_cache_hit},
                }
                sem_persisted = False
                if session_row:
                    sem_persisted = (
                        await self._conv_store.record_turn(
                            session_id=session_row["id"],
                            user_text=request.message,
                            assistant_text=cached_reply,
                            spoken_text=format_spoken_text(cached_reply),
                            status="completed",
                            model=settings.gemini_model,
                            mode=request.mode,
                            language=request.language,
                            request_id=req_id,
                            intent=intent_info.intent,
                            sentiment=intent_info.sentiment,
                            fast_path_used=True,
                            input_tokens=0,
                            output_tokens=0,
                            cached_input_tokens=0,
                            total_tokens=0,
                            agent_iterations=0,
                            tools_used=cached_tools,
                            latency_ms=latency_ms,
                            estimated_cost_usd=0.0,
                            cache_hits=token_usage["cache_hits"],
                            budget_snapshot={"summary_tokens": estimate_tokens(rolling_summary)},
                            ui_card=cached_card,
                            pending_action=None,
                            active_state_patch={"last_intent": intent_info.intent},
                            task_succeeded=True,
                        )
                    ) is not None
                return AgentResponse(
                    thread_id=public_thread_id,
                    status="completed",
                    mode=request.mode,
                    reply=cached_reply,
                    spoken_text=format_spoken_text(cached_reply),
                    ui_card=UICard(**cached_card) if cached_card else None,
                    model=settings.gemini_model,
                    tools_used=cached_tools,
                    intent=intent_info.intent,
                    sentiment=intent_info.sentiment,
                    fast_path_used=True,
                    agent_role=ctx.role,
                    token_usage=token_usage,
                    turn_persisted=sem_persisted,
                )

            retrieved_knowledge, retrieval_cache_hit = self._caches.retrieve_knowledge(
                request.message,
                intent_info.intent,
                intent_info.detected_category,
            )
            _, prompt_prefix_hit = self._caches.record_prompt_prefix(
                f"{ctx.role}:{request.mode}",
                get_static_system_prefix(request.mode, role=ctx.role),
            )
            system_prompt = build_system_prompt(
                ctx,
                request.mode,
                intent_info,
                language=request.language,
                rolling_summary=rolling_summary,
                active_state=active_state,
                retrieved_knowledge=retrieved_knowledge,
            )
            tools = build_mcp_tools(user_bearer_token, role=ctx.role) if ctx.mcp_available else []
            prior_snapshot = await self._graph.aget_state({"configurable": {"thread_id": scoped_thread}})
            prior_msg_count = len((prior_snapshot.values or {}).get("messages", [])) if prior_snapshot else 0

            max_out_tokens = (
                settings.llm_voice_max_output_tokens
                if request.mode == "voice"
                else settings.llm_max_output_tokens
            )

            try:
                llm = _build_llm(self._llm_factory, max_output_tokens=max_out_tokens)
                result = await self._graph.ainvoke(
                    {
                        "messages": [HumanMessage(content=request.message)],
                        "system_prompt": system_prompt,
                        "pending_action": None,
                        "tools_used": [],
                        "last_tool_payload": None,
                        "fast_path_reply": None,
                        "tool_cache_hits": 0,
                        "budget_stats": None,
                        "iterations": 0,
                    },
                    config={
                        "configurable": {
                            "thread_id": scoped_thread,
                            "llm": llm,
                            "tools": tools,
                            "cache_suite": self._caches,
                            "user_id": ctx.user_id,
                            "organization_id": ctx.organization_id,
                        },
                        "recursion_limit": 12,
                    },
                )
            except MCPAuthError:
                raise
            except Exception as exc:
                logger.warning(
                    "LLM execution failed, using degraded MCP fallback user=%s thread=%s error=%s: %s",
                    ctx.user_id,
                    public_thread_id,
                    type(exc).__name__,
                    exc,
                )
                logfire.warn(
                    "bow.agent.llm_fallback",
                    user_id=ctx.user_id,
                    thread_id=public_thread_id,
                    error_type=type(exc).__name__,
                )
                set_request_stage("agent.degraded_fallback")
                if existing_pending:
                    await self._pending_store.delete(scoped_thread)
                degraded = await build_degraded_response(
                    ctx=ctx,
                    public_thread_id=public_thread_id,
                    mode=request.mode,
                    intent_info=intent_info,
                    user_bearer_token=user_bearer_token,
                    user_message=request.message,
                )
                await self._record_turn(scoped_thread, request.message, degraded.reply)
                if session_row:
                    degraded.turn_persisted = (
                        await self._conv_store.record_turn(
                            session_id=session_row["id"],
                            user_text=request.message,
                            assistant_text=degraded.reply,
                            spoken_text=degraded.spoken_text,
                            status=degraded.status,
                            model=settings.gemini_model,
                            mode=request.mode,
                            language=request.language,
                            request_id=req_id,
                            intent=intent_info.intent,
                            sentiment=intent_info.sentiment,
                            fast_path_used=False,
                            input_tokens=0,
                            output_tokens=0,
                            cached_input_tokens=0,
                            total_tokens=0,
                            agent_iterations=0,
                            tools_used=degraded.tools_used,
                            latency_ms=round((time.perf_counter() - started) * 1000, 2),
                            estimated_cost_usd=0.0,
                            cache_hits={"prompt": prompt_prefix_hit, "retrieval": retrieval_cache_hit, "summary": summary_cache_hit},
                            budget_snapshot={"summary_tokens": estimate_tokens(rolling_summary)},
                            ui_card=degraded.ui_card.model_dump(mode="json") if degraded.ui_card else None,
                            pending_action=None,
                            active_state_patch={"last_intent": intent_info.intent},
                            task_succeeded=False,
                            error_code=type(exc).__name__,
                        )
                    ) is not None
                return degraded

            pending_dict = result.get("pending_action")
            if pending_dict:
                pending_obj = PendingAction(**pending_dict)
                status_val = "awaiting_confirmation"
                await self._pending_store.save(
                    scoped_thread,
                    ctx.user_id,
                    public_thread_id,
                    pending_obj,
                    status_val,
                    settings.gemini_model,
                )
            else:
                if existing_pending:
                    await self._pending_store.delete(scoped_thread)
                pending_obj = None
                status_val = "completed"

            all_msgs = result.get("messages", [])
            new_turn_msgs = all_msgs[prior_msg_count:] if prior_msg_count < len(all_msgs) else all_msgs
            reply_text = extract_ai_text(all_msgs)
            ui_card = build_ui_card(result.get("last_tool_payload"), pending_dict)
            tools_used = list(dict.fromkeys(result.get("tools_used", [])))
            budget_stats = result.get("budget_stats") or {}
            usage = extract_turn_usage(
                new_turn_msgs,
                fallback_input_tokens=int(budget_stats.get("estimated_prompt_tokens") or estimate_tokens(system_prompt + request.message)),
                fallback_output_text=reply_text,
                iterations=int(result.get("iterations") or 1),
            )
            cache_hits = {
                "prompt": prompt_prefix_hit,
                "retrieval": retrieval_cache_hit,
                "summary": summary_cache_hit,
                "tool": int(result.get("tool_cache_hits") or 0),
                "semantic": False,
            }
            token_usage = {
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "cached_input_tokens": usage.cached_input_tokens,
                "total_tokens": usage.total_tokens,
                "agent_iterations": usage.agent_iterations,
                "estimated_cost_usd": usage.estimated_cost_usd,
                "from_provider": usage.from_provider,
                "cache_hits": cache_hits,
            }
            latency_ms = round((time.perf_counter() - started) * 1000, 2)

            if not pending_obj and reply_text:
                self._caches.set_semantic_reply(
                    role=ctx.role,
                    language=request.language,
                    intent=intent_info.intent,
                    message=request.message,
                    payload={
                        "reply": reply_text,
                        "ui_card": ui_card.model_dump(mode="json") if ui_card else None,
                        "tools_used": tools_used,
                    },
                    user_id=ctx.user_id,
                    location=request.location,
                )

            turn_persisted = False
            if session_row:
                state_patch: dict[str, Any] = {
                    "last_intent": intent_info.intent,
                    "agent_type": "worker_agent" if ctx.role == "worker" else "customer_agent",
                }
                if intent_info.detected_category:
                    state_patch["category"] = intent_info.detected_category
                turn_persisted = (
                    await self._conv_store.record_turn(
                        session_id=session_row["id"],
                        user_text=request.message,
                        assistant_text=reply_text,
                        spoken_text=format_spoken_text(reply_text),
                        status=status_val,
                        model=settings.gemini_model,
                        mode=request.mode,
                        language=request.language,
                        request_id=req_id,
                        intent=intent_info.intent,
                        sentiment=intent_info.sentiment,
                        fast_path_used=False,
                        input_tokens=usage.input_tokens,
                        output_tokens=usage.output_tokens,
                        cached_input_tokens=usage.cached_input_tokens,
                        total_tokens=usage.total_tokens,
                        agent_iterations=usage.agent_iterations,
                        tools_used=tools_used,
                        latency_ms=latency_ms,
                        estimated_cost_usd=usage.estimated_cost_usd,
                        cache_hits=cache_hits,
                        budget_snapshot={**budget_stats, "summary_tokens": estimate_tokens(rolling_summary)},
                        ui_card=ui_card.model_dump(mode="json") if ui_card else None,
                        pending_action=pending_obj.model_dump(mode="json") if pending_obj else None,
                        active_state_patch=state_patch,
                        task_succeeded=True,
                    )
                ) is not None

            logfire.info(
                "bow.agent.message_completed",
                user_id=ctx.user_id,
                thread_id=public_thread_id,
                status=status_val,
                intent=intent_info.intent,
                sentiment=intent_info.sentiment,
                tools_used=tools_used,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cached_input_tokens=usage.cached_input_tokens,
                latency_ms=latency_ms,
            )
            return AgentResponse(
                thread_id=public_thread_id,
                status=status_val,
                mode=request.mode,
                reply=reply_text,
                spoken_text=format_spoken_text(reply_text),
                ui_card=ui_card,
                pending_action=pending_obj,
                model=settings.gemini_model,
                tools_used=tools_used,
                intent=intent_info.intent,
                sentiment=intent_info.sentiment,
                fast_path_used=False,
                agent_role=ctx.role,
                token_usage=token_usage,
                turn_persisted=turn_persisted,
            )

    async def handle_confirmation(
        self,
        request: AgentConfirmRequest,
        user_bearer_token: str,
        *,
        user_id: str | None = None,
        user_role: str | None = None,
        intent_info: IntentSentimentResult | None = None,
    ) -> AgentResponse:
        """Execute or reject a persisted pending mutating MCP action and update verified memory."""
        await self._ensure_serverless_started()
        set_request_stage("agent.confirm.lookup")
        started = time.perf_counter()
        if user_id and user_role:
            resolved_uid = user_id
            resolved_role = user_role
        else:
            prof = await mcp_client.fetch_user_profile(user_bearer_token)
            resolved_uid = user_id or str(prof["id"])
            resolved_role = user_role or str(prof.get("role") or "customer")
        scoped_thread = f"{resolved_uid}:{request.thread_id}"
        session_row = await self._conv_store.ensure_session(
            scoped_thread_id=scoped_thread,
            user_id=resolved_uid,
            thread_id=request.thread_id,
            organization_id=None,
            mode=request.mode,
            language=request.language,
            model=settings.gemini_model,
        )
        resolved_lang = request.language or (session_row.get("language") if session_row else None) or "en"
        pending = await self._pending_store.get(scoped_thread)
        logger.debug(
            "handle_confirmation user=%s thread=%s action_id=%s decision=%s has_pending=%s",
            resolved_uid,
            request.thread_id,
            request.action_id,
            request.decision,
            pending is not None,
        )

        if pending is None or pending.action_id != request.action_id:
            raise MCPToolCallError("No matching pending confirmation action found for this thread")

        if request.decision == "reject":
            await self._pending_store.delete(scoped_thread)
            reply = {
                "ta": "சரி, அந்தச் செயலை ரத்து செய்துவிட்டேன்; எந்த மாற்றமும் செய்யப்படவில்லை.",
                "hi": "ठीक है, मैंने वह कार्रवाई रद्द कर दी है और कोई बदलाव नहीं किया गया है।",
            }.get(resolved_lang, "Okay, I cancelled that action and made no changes.")
            user_note = request.note.strip() or "Reject action"
            await self._record_turn(scoped_thread, user_note, reply)
            reject_card = UICard(type="info", title="Action Cancelled", subtitle=pending.summary)
            reject_persisted = False
            if session_row:
                reject_persisted = (
                    await self._conv_store.record_turn(
                        session_id=session_row["id"],
                        user_text=user_note,
                        assistant_text=reply,
                        spoken_text=reply,
                        status="completed",
                        model=settings.gemini_model,
                        mode=request.mode,
                        language=resolved_lang,
                        request_id=get_request_id(),
                        intent=intent_info.intent if intent_info else "reject",
                        sentiment=intent_info.sentiment if intent_info else "neutral",
                        fast_path_used=True,
                        input_tokens=0,
                        output_tokens=0,
                        cached_input_tokens=0,
                        total_tokens=0,
                        agent_iterations=0,
                        tools_used=[],
                        latency_ms=round((time.perf_counter() - started) * 1000, 2),
                        estimated_cost_usd=0.0,
                        cache_hits={"fast_path": True},
                        budget_snapshot={},
                        ui_card=reject_card.model_dump(mode="json"),
                        pending_action=None,
                        active_state_patch={"last_intent": "reject"},
                        task_succeeded=True,
                    )
                ) is not None
            return AgentResponse(
                thread_id=request.thread_id,
                status="completed",
                mode=request.mode,
                reply=reply,
                spoken_text=reply,
                ui_card=reject_card,
                model=settings.gemini_model,
                intent=intent_info.intent if intent_info else "reject",
                sentiment=intent_info.sentiment if intent_info else "neutral",
                fast_path_used=True,
                agent_role=resolved_role,
                turn_persisted=reject_persisted,
            )

        args = dict(pending.arguments)
        if pending.tool_name == "create_booking" and not args.get("idempotency_key"):
            args["idempotency_key"] = f"bow-{pending.action_id}"

        set_request_stage(f"agent.confirm.exec:{pending.tool_name}")
        try:
            result = await mcp_client.call_tool(pending.tool_name, args, user_bearer_token)
        except MCPToolCallError as exc:
            logger.warning("Confirmation tool error tool=%s error=%s", pending.tool_name, exc)
            await self._pending_store.delete(scoped_thread)
            raise
        except MCPUnavailableError as exc:
            logger.warning("Confirmation MCP unavailable (pending action preserved for retry) tool=%s error=%s", pending.tool_name, exc)
            # Preserve the pending action so the user can retry confirmation once MCP recovers.
            raise

        await self._pending_store.delete(scoped_thread)
        self._context_cache.invalidate(resolved_uid)
        self._caches.invalidate_user_tools(resolved_uid)
        if isinstance(result, dict) and resolved_role == "customer":
            await self._memory_store.record_verified_booking(resolved_uid, booking=result)

        res_booking = result.get("booking") if isinstance(result, dict) and isinstance(result.get("booking"), dict) else result
        code = res_booking.get("code") if isinstance(res_booking, dict) else None
        if pending.tool_name == "create_booking" and code:
            svc_label = res_booking.get("service_name") or res_booking.get("service") or ""
            sched = res_booking.get("scheduled_at") or pending.arguments.get("scheduled_at") or ""
            addr = res_booking.get("address") or pending.arguments.get("address") or ""
            price_val = res_booking.get("base_amount") if res_booking.get("base_amount") is not None else res_booking.get("total_amount")
            b_status = res_booking.get("status") or "pending"
            details = [
                part
                for part in (
                    f"Service: {svc_label}" if svc_label else "",
                    f"Scheduled: {sched}" if sched else "",
                    f"Address: {addr}" if addr else "",
                    f"Pricing: INR {float(price_val):.0f}" if price_val is not None else "",
                    f"Status: {b_status}" if b_status else "",
                )
                if part
            ]
            if resolved_lang == "ta":
                reply = f"உங்கள் முன்பதிவு {code} உறுதி செய்யப்பட்டது." + (f" {' | '.join(details)}." if details else "")
            elif resolved_lang == "hi":
                reply = f"आपकी बुकिंग {code} की पुष्टि हो गई है।" + (f" {' | '.join(details)}." if details else "")
            else:
                reply = f"Your booking {code} is confirmed." + (f" {' | '.join(details)}." if details else "")
        elif pending.tool_name == "reschedule_booking" and code:
            reply = {
                "ta": f"முன்பதிவு {code} மறுஅட்டவணை செய்யப்பட்டது.",
                "hi": f"बुकिंग {code} का समय बदल दिया गया है।",
            }.get(resolved_lang, f"Booking {code} has been rescheduled.")
        elif pending.tool_name == "decide_additional_charge" and isinstance(result, dict):
            charge_status = result.get("status", "updated")
            reply = {
                "ta": f"கூடுதல் கட்டணக் கோரிக்கை {charge_status}.",
                "hi": f"अतिरिक्त शुल्क अनुरोध {charge_status} हो गया है।",
            }.get(resolved_lang, f"Additional charge request has been {charge_status}.")
        elif pending.tool_name == "cancel_booking" and code:
            reply = {
                "ta": f"முன்பதிவு {code} ரத்து செய்யப்பட்டது.",
                "hi": f"बुकिंग {code} रद्द कर दी गई है।",
            }.get(resolved_lang, f"Booking {code} has been cancelled.")
        elif pending.tool_name == "accept_job" and code:
            reply = {
                "ta": f"பணி {code}-ஐ ஏற்றுக்கொண்டீர்கள்.",
                "hi": f"आपने कार्य {code} स्वीकार कर लिया है।",
            }.get(resolved_lang, f"You have accepted job {code}.")
        elif pending.tool_name == "reject_job" and code:
            reply = {
                "ta": f"பணி {code} நிராகரிக்கப்பட்டது.",
                "hi": f"कार्य {code} अस्वीकार कर दिया गया है।",
            }.get(resolved_lang, f"Job {code} has been declined.")
        elif code:
            reply = {
                "ta": f"முன்பதிவு {code} புதுப்பிக்கப்பட்டது.",
                "hi": f"बुकिंग {code} अपडेट हो गई है।",
            }.get(resolved_lang, f"Booking {code} has been updated.")
        else:
            reply = {
                "ta": "நீங்கள் கேட்ட செயல் நிறைவடைந்தது.",
                "hi": "आपका अनुरोधित कार्य पूरा हो गया है।",
            }.get(resolved_lang, "Your requested action is complete.")

        user_note = request.note.strip() or "Confirm action"
        await self._record_turn(scoped_thread, user_note, reply)
        confirm_card = build_ui_card(result, None)
        confirm_persisted = False
        if session_row:
            confirm_persisted = (
                await self._conv_store.record_turn(
                    session_id=session_row["id"],
                    user_text=user_note,
                    assistant_text=reply,
                    spoken_text=reply,
                    status="completed",
                    model=settings.gemini_model,
                    mode=request.mode,
                    language=resolved_lang,
                    request_id=get_request_id(),
                    intent=intent_info.intent if intent_info else "confirm",
                    sentiment=intent_info.sentiment if intent_info else "neutral",
                    fast_path_used=True,
                    input_tokens=0,
                    output_tokens=0,
                    cached_input_tokens=0,
                    total_tokens=0,
                    agent_iterations=0,
                    tools_used=[pending.tool_name],
                    latency_ms=round((time.perf_counter() - started) * 1000, 2),
                    estimated_cost_usd=0.0,
                    cache_hits={"fast_path": True},
                    budget_snapshot={},
                    ui_card=confirm_card.model_dump(mode="json") if confirm_card else None,
                    pending_action=None,
                    active_state_patch={"last_intent": "confirm", "last_booking_code": code},
                    task_succeeded=True,
                )
            ) is not None
        logger.debug("Confirmation succeeded user=%s thread=%s tool=%s code=%s", resolved_uid, request.thread_id, pending.tool_name, code)
        return AgentResponse(
            thread_id=request.thread_id,
            status="completed",
            mode=request.mode,
            reply=reply,
            spoken_text=reply,
            ui_card=confirm_card,
            model=settings.gemini_model,
            tools_used=[pending.tool_name],
            intent=intent_info.intent if intent_info else "confirm",
            sentiment=intent_info.sentiment if intent_info else "neutral",
            fast_path_used=True,
            agent_role=resolved_role,
            turn_persisted=confirm_persisted,
        )
