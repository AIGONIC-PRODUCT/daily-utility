from __future__ import annotations

import re
from typing import Any, Callable

from langchain_core.messages import HumanMessage, SystemMessage

from config.llm import get_gemini_llm, is_live_model
from config.logging_setup import get_logger, set_request_stage
from config.settings import settings
from features.agent.conversation_store import ConversationStore
from features.agent.optimizer import AgentCacheSuite, estimate_tokens

logger = get_logger("agent.summarizer")

_BOOKING_CODE_RE = re.compile(r"\bWC-\d{4,8}-[A-Z0-9]{4,10}\b")


def extract_active_state(
    existing_state: dict[str, Any] | None,
    messages: list[dict[str, Any]],
) -> dict[str, Any]:
    """Extract compact external state slots from conversation messages."""
    state = dict(existing_state or {})
    for msg in messages:
        content = str(msg.get("content") or "")
        code_match = _BOOKING_CODE_RE.search(content)
        if code_match:
            state["last_booking_code"] = code_match.group(0)
        if msg.get("tool_name"):
            state["last_tool"] = msg["tool_name"]
    return state


def _extractive_summarize(
    prior_summary: str,
    messages_to_compact: list[dict[str, Any]],
    *,
    max_summary_tokens: int,
) -> str:
    """Zero-token deterministic summary compaction preserving goals, decisions, and codes."""
    bullets: list[str] = []
    if prior_summary.strip():
        bullets.append(prior_summary.strip())

    for m in messages_to_compact:
        role = m.get("role", "user")
        txt = re.sub(r"\s+", " ", str(m.get("content") or "")).strip()
        if not txt:
            continue
        snippet = txt[:140] + ("..." if len(txt) > 140 else "")
        tag = "U" if role == "user" else "A"
        tool = f"[{m['tool_name']}]" if m.get("tool_name") else ""
        bullets.append(f"{tag}{tool}: {snippet}")

    joined = " | ".join(bullets)
    max_chars = max(240, max_summary_tokens * 4)
    if len(joined) <= max_chars:
        return joined
    # Preserve prefix facts + newest bullets cleanly.
    head = joined[: max_chars // 3]
    tail = joined[-(max_chars - len(head) - 5) :]
    return f"{head} ... {tail}"


class ConversationSummaryAgent:
    """Summarizes aging conversation turns into conversation_session.rolling_summary + active_state."""

    def __init__(
        self,
        store: ConversationStore,
        caches: AgentCacheSuite,
        llm_factory: Callable[[], Any] = get_gemini_llm,
    ) -> None:
        self._store = store
        self._caches = caches
        self._llm_factory = llm_factory

    async def prepare_context_summary(
        self,
        *,
        session: dict[str, Any] | None,
        scoped_thread_id: str,
    ) -> tuple[str, dict[str, Any], bool]:
        """Return (rolling_summary, active_state, summary_cache_hit), compacting if threshold exceeded.

        Returns empty summary if the conversation is still short enough to fit directly inside
        the sliding window without compaction.
        """
        if not session:
            return "", {}, False

        session_id = session["id"]
        prior_summary = str(session.get("rolling_summary") or "")
        prior_seq = int(session.get("summary_through_seq") or 0)
        active_state = dict(session.get("active_state") or {})

        cached = self._caches.get_summary(scoped_thread_id, prior_seq)
        summary_cache_hit = cached is not None
        if cached is not None:
            prior_summary = cached

        unsummarized = await self._store.get_unsummarized_messages(session_id)
        keep_n = max(2, settings.sliding_window_keep_messages)
        unsummarized_tokens = sum(int(m.get("token_estimate") or estimate_tokens(m.get("content"))) for m in unsummarized)

        needs_compaction = len(unsummarized) > keep_n and (
            len(unsummarized) >= settings.summary_trigger_messages
            or unsummarized_tokens > settings.token_budget_history_tokens
        )
        if not needs_compaction:
            return prior_summary, active_state, summary_cache_hit

        compact_slice = unsummarized[:-keep_n]
        new_through_seq = int(compact_slice[-1]["seq"])
        new_active_state = extract_active_state(active_state, compact_slice)

        set_request_stage("agent.summary.compact")
        summary_text = await self._summarize_slice(prior_summary, compact_slice)
        await self._store.apply_summary(
            session_id=session_id,
            rolling_summary=summary_text,
            through_seq=new_through_seq,
            active_state=new_active_state,
        )
        self._caches.set_summary(scoped_thread_id, new_through_seq, summary_text)
        logger.debug(
            "ConversationSummaryAgent compacted %d messages through seq=%d (%d tokens)",
            len(compact_slice),
            new_through_seq,
            estimate_tokens(summary_text),
        )
        return summary_text, new_active_state, False

    async def _summarize_slice(
        self,
        prior_summary: str,
        compact_slice: list[dict[str, Any]],
    ) -> str:
        # Never spawn extra WebSocket hops when primary model is Gemini Live or summary_use_llm is False.
        if settings.summary_use_llm and not is_live_model(settings.gemini_model) and settings.gemini_api_key:
            try:
                llm = self._llm_factory()
                lines = [
                    f"{m.get('role', 'user')}: {str(m.get('content') or '')[:300]}"
                    for m in compact_slice
                ]
                prompt = (
                    "Merge Existing Summary and New Turns into one concise factual bullet-free summary "
                    f"(under {settings.token_budget_summary_tokens} tokens). Preserve service names, dates, "
                    "addresses, booking codes (WC-*), and pending decisions. Drop greetings/chatter.\n"
                    f"Existing Summary: {prior_summary or 'None'}\n"
                    "New Turns:\n" + "\n".join(lines)
                )
                ai_msg = await llm.ainvoke(
                    [
                        SystemMessage(content="You compress support conversations accurately into minimal tokens."),
                        HumanMessage(content=prompt),
                    ]
                )
                raw_content = getattr(ai_msg, "content", "")
                if isinstance(raw_content, list):
                    text = "\n".join(
                        str(p.get("text", "")) for p in raw_content if isinstance(p, dict) and p.get("text")
                    ).strip()
                else:
                    text = str(raw_content or "").strip()
                if text:
                    return text[: settings.token_budget_summary_tokens * 4]
            except Exception as exc:
                logger.debug("LLM summarizer skipped (%s); using extractive compaction", type(exc).__name__)

        return _extractive_summarize(
            prior_summary,
            compact_slice,
            max_summary_tokens=settings.token_budget_summary_tokens,
        )
