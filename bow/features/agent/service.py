from collections import OrderedDict
import time
from typing import Any, Callable
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage
import logfire

from config.llm import get_gemini_llm
from config.logging_setup import get_logger, set_request_stage
from config.settings import settings

logger = get_logger("agent.service")
from features.agent.checkpointer import CheckpointManager, PendingActionStore
from features.agent.context import (
    AgentUserContext,
    build_agent_context,
    build_mcp_tools,
    build_system_prompt,
)
from features.agent.formatter import (
    build_degraded_response,
    build_ui_card,
    extract_ai_text,
    format_spoken_text,
)
from features.agent.graph import build_agent_graph
from features.agent.memory import ContextCache, MemoryStore
from features.agent.router import IntentSentimentResult, classify_intent_and_sentiment
from features.agent.schemas import (
    AgentChatRequest,
    AgentConfirmRequest,
    AgentResponse,
    PendingAction,
    UICard,
)
from features.mcp_bridge import (
    MCPAuthError,
    MCPToolCallError,
    MCPUnavailableError,
    mcp_client,
)


class AgentService:
    """Manages PostgreSQL checkpoints, memory/TTL cache, fast-path routing, and HITL."""

    def __init__(self, llm_factory: Callable[[], Any] = get_gemini_llm) -> None:
        self._checkpoint_mgr = CheckpointManager()
        self._pending_store = PendingActionStore()
        self._context_cache = ContextCache(ttl_seconds=30.0)
        self._memory_store = MemoryStore()
        self._graph = build_agent_graph(self._checkpoint_mgr.checkpointer)
        self._llm_factory = llm_factory
        self._thread_meta: OrderedDict[str, dict[str, Any]] = OrderedDict()

    def _set_thread_meta(self, scoped_thread: str, status: str) -> None:
        self._thread_meta[scoped_thread] = {"status": status, "model": settings.gemini_model}
        self._thread_meta.move_to_end(scoped_thread)
        while len(self._thread_meta) > 1000:
            self._thread_meta.popitem(last=False)

    @property
    def using_postgres_checkpointer(self) -> bool:
        return self._checkpoint_mgr.using_postgres

    async def startup(self) -> None:
        checkpointer = await self._checkpoint_mgr.startup()
        self._graph = build_agent_graph(checkpointer)

    async def shutdown(self) -> None:
        await self._checkpoint_mgr.shutdown()

    @staticmethod
    def _scoped_thread_id(user_id: str, thread_id: str | None) -> tuple[str, str]:
        public_thread = (thread_id or f"thr-{uuid4().hex[:12]}").strip()
        return public_thread, f"{user_id}:{public_thread}"

    async def get_thread_state(self, user_id: str, thread_id: str) -> dict[str, Any]:
        scoped = f"{user_id}:{thread_id}"
        pending = await self._pending_store.get(scoped)
        meta = self._thread_meta.get(scoped, {})
        snapshot = await self._graph.aget_state({"configurable": {"thread_id": scoped}})
        message_count = len((snapshot.values or {}).get("messages", [])) if snapshot else 0
        return {
            "thread_id": thread_id,
            "has_pending_action": pending is not None,
            "pending_action": pending.model_dump() if pending else None,
            "message_count": message_count,
            "checkpointer": "postgres" if self.using_postgres_checkpointer else "memory",
            "last_status": meta.get("status"),
            "last_model": meta.get("model", settings.gemini_model),
        }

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
                "schedule or update appointments, and check or cancel your bookings."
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
        """Process a voice/text message with PostgreSQL checkpoints, memory, and fast-path routing."""
        started = time.perf_counter()
        set_request_stage("agent.fetch_profile")
        profile = await mcp_client.fetch_user_profile(user_bearer_token)
        user_id = str(profile["id"])
        public_thread_id, scoped_thread = self._scoped_thread_id(user_id, request.thread_id)

        set_request_stage("agent.check_pending")
        existing_pending = await self._pending_store.get(scoped_thread)
        intent_info = classify_intent_and_sentiment(
            request.message,
            has_pending_action=(existing_pending is not None),
        )
        logger.debug(
            "handle_message user=%s thread=%s mode=%s lang=%s intent=%s sentiment=%s fast_path=%s has_pending=%s",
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
                self._set_thread_meta(scoped_thread, "completed")
                logfire.info(
                    "bow.agent.fast_path_completed",
                    user_id=ctx.user_id,
                    thread_id=public_thread_id,
                    intent=intent_info.intent,
                    sentiment=intent_info.sentiment,
                    latency_ms=round((time.perf_counter() - started) * 1000, 2),
                )
                return AgentResponse(
                    thread_id=public_thread_id,
                    status="completed",
                    mode=request.mode,
                    reply=fast_reply,
                    spoken_text=format_spoken_text(fast_reply),
                    ui_card=UICard(
                        type="info",
                        title=f"Welcome, {ctx.name}",
                        subtitle="Ready to help with services and bookings.",
                    ),
                    model=settings.gemini_model,
                    intent=intent_info.intent,
                    sentiment=intent_info.sentiment,
                    fast_path_used=True,
                )

            system_prompt = build_system_prompt(ctx, request.mode, intent_info, language=request.language)
            tools = build_mcp_tools(user_bearer_token) if ctx.mcp_available else []

            try:
                llm = self._llm_factory()
                result = await self._graph.ainvoke(
                    {
                        "messages": [HumanMessage(content=request.message)],
                        "system_prompt": system_prompt,
                        "pending_action": None,
                        "tools_used": [],
                        "last_tool_payload": None,
                        "fast_path_reply": None,
                    },
                    config={
                        "configurable": {
                            "thread_id": scoped_thread,
                            "llm": llm,
                            "tools": tools,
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
                self._set_thread_meta(scoped_thread, degraded.status)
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

            reply_text = extract_ai_text(result.get("messages", []))
            ui_card = build_ui_card(result.get("last_tool_payload"), pending_dict)
            tools_used = list(dict.fromkeys(result.get("tools_used", [])))

            self._set_thread_meta(scoped_thread, status_val)
            logfire.info(
                "bow.agent.message_completed",
                user_id=ctx.user_id,
                thread_id=public_thread_id,
                status=status_val,
                intent=intent_info.intent,
                sentiment=intent_info.sentiment,
                tools_used=tools_used,
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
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
            )

    async def handle_confirmation(
        self,
        request: AgentConfirmRequest,
        user_bearer_token: str,
        *,
        user_id: str | None = None,
        intent_info: IntentSentimentResult | None = None,
    ) -> AgentResponse:
        """Execute or reject a persisted pending mutating MCP action and update verified memory."""
        resolved_uid = user_id or str((await mcp_client.fetch_user_profile(user_bearer_token))["id"])
        scoped_thread = f"{resolved_uid}:{request.thread_id}"
        pending = await self._pending_store.get(scoped_thread)

        if pending is None or pending.action_id != request.action_id:
            raise MCPToolCallError("No matching pending confirmation action found for this thread")

        if request.decision == "reject":
            await self._pending_store.delete(scoped_thread)
            reply = "Okay, I cancelled that action and made no changes."
            user_note = request.note.strip() or "Reject action"
            await self._record_turn(scoped_thread, user_note, reply)
            self._set_thread_meta(scoped_thread, "completed")
            return AgentResponse(
                thread_id=request.thread_id,
                status="completed",
                mode=request.mode,
                reply=reply,
                spoken_text=reply,
                ui_card=UICard(type="info", title="Action Cancelled", subtitle=pending.summary),
                model=settings.gemini_model,
                intent=intent_info.intent if intent_info else "reject",
                sentiment=intent_info.sentiment if intent_info else "neutral",
                fast_path_used=True,
            )

        args = dict(pending.arguments)
        if pending.tool_name == "create_booking" and not args.get("idempotency_key"):
            args["idempotency_key"] = f"bow-{pending.action_id}"

        try:
            result = await mcp_client.call_tool(pending.tool_name, args, user_bearer_token)
        except MCPToolCallError:
            await self._pending_store.delete(scoped_thread)
            raise
        except MCPUnavailableError:
            # Preserve the pending action so the user can retry confirmation once MCP recovers.
            raise

        await self._pending_store.delete(scoped_thread)
        self._context_cache.invalidate(resolved_uid)
        if isinstance(result, dict):
            await self._memory_store.record_verified_booking(resolved_uid, booking=result)

        code = result.get("code") if isinstance(result, dict) else None
        if pending.tool_name == "create_booking" and code:
            reply = f"Your booking {code} is confirmed."
        elif pending.tool_name == "cancel_booking" and code:
            reply = f"Booking {code} has been cancelled."
        elif code:
            reply = f"Booking {code} has been updated."
        else:
            reply = "Your requested action is complete."

        user_note = request.note.strip() or "Confirm action"
        await self._record_turn(scoped_thread, user_note, reply)
        self._set_thread_meta(scoped_thread, "completed")
        return AgentResponse(
            thread_id=request.thread_id,
            status="completed",
            mode=request.mode,
            reply=reply,
            spoken_text=reply,
            ui_card=build_ui_card(result, None),
            model=settings.gemini_model,
            tools_used=[pending.tool_name],
            intent=intent_info.intent if intent_info else "confirm",
            sentiment=intent_info.sentiment if intent_info else "neutral",
            fast_path_used=True,
        )
