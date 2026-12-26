from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
import hashlib
import json
import re
import time
from typing import Any, Generic, Sequence, TypeVar

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage

from config.settings import settings

T = TypeVar("T")


def estimate_tokens(text: str | None) -> int:
    """Fast deterministic token estimator (~4 chars/token) safe for offline budgeting."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def estimate_message_tokens(msg: AnyMessage) -> int:
    """Estimate token count for a LangChain message including tool calls."""
    content = getattr(msg, "content", "")
    if isinstance(content, list):
        raw = json.dumps(content, ensure_ascii=False, default=str)
    else:
        raw = str(content or "")
    tool_calls = getattr(msg, "tool_calls", None) or []
    extra = json.dumps(tool_calls, ensure_ascii=False, default=str) if tool_calls else ""
    return estimate_tokens(raw) + estimate_tokens(extra) + 4


class _BoundedTTLCache(Generic[T]):
    """In-memory bounded LRU+TTL cache used across prompt/semantic/tool/retrieval/summary layers."""

    def __init__(self, *, ttl_seconds: float, max_entries: int = 1000) -> None:
        self._ttl = max(1.0, float(ttl_seconds))
        self._max_entries = max(10, int(max_entries))
        self._entries: OrderedDict[str, tuple[float, T]] = OrderedDict()

    def get(self, key: str) -> T | None:
        item = self._entries.get(key)
        if not item:
            return None
        expires_at, value = item
        if time.monotonic() > expires_at:
            self._entries.pop(key, None)
            return None
        self._entries.move_to_end(key)
        return value

    def set(self, key: str, value: T) -> None:
        self._entries[key] = (time.monotonic() + self._ttl, value)
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    def delete_prefix(self, prefix: str) -> int:
        to_remove = [k for k in self._entries if k.startswith(prefix)]
        for k in to_remove:
            self._entries.pop(k, None)
        return len(to_remove)

    def clear(self) -> None:
        self._entries.clear()


_KNOWLEDGE_CHUNKS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    (
        "booking_workflow",
        ("book", "booking", "schedule", "appointment", "plumber", "electrician", "ac", "clean", "elder"),
        "Booking flow: gather service, ISO-8601 date/time, and address, then call create_booking immediately; the confirmation gate prompts the user automatically.",
    ),
    (
        "cancellation_reschedule",
        ("cancel", "reschedule", "change", "update", "delay", "late"),
        "Changes/Cancellation: for pending/assigned/accepted bookings, call update_booking, reschedule_booking, or cancel_booking immediately once parameters are known; the confirmation gate handles user approval.",
    ),
    (
        "pricing_payments",
        ("price", "cost", "fee", "pay", "payment", "invoice", "cash", "refund"),
        "Pricing & payment: always quote live catalog or invoice totals; use get_payment_status/get_invoice.",
    ),
    (
        "worker_otp_flow",
        ("job_status", "on_the_way", "arrived", "in_progress", "completed", "otp"),
        "Worker lifecycle: accepted->on_the_way->arrived->in_progress (Arrival OTP required)->completed (Completion OTP supported).",
    ),
    (
        "messaging_review",
        ("message", "chat", "review", "rate", "rating"),
        "Messages require an accepted active booking; reviews require a completed booking and 1-5 rating.",
    ),
    (
        "safety_privacy",
        ("password", "card", "cvv", "pin"),
        "Security: never request passwords, PINs, or payment card details in chat.",
    ),
)


class AgentCacheSuite:
    """Coordinated multi-layer cache for prompt prefixes, semantic replies, tools, RAG knowledge, and summaries."""

    def __init__(self) -> None:
        self.prompt_hashes: OrderedDict[str, str] = OrderedDict()
        self.semantic = _BoundedTTLCache[dict[str, Any]](ttl_seconds=settings.cache_semantic_ttl_seconds, max_entries=500)
        self.tool = _BoundedTTLCache[Any](ttl_seconds=settings.cache_tool_ttl_seconds, max_entries=1000)
        self.retrieval = _BoundedTTLCache[list[str]](ttl_seconds=settings.cache_retrieval_ttl_seconds, max_entries=500)
        self.summary = _BoundedTTLCache[tuple[int, str]](ttl_seconds=settings.cache_summary_ttl_seconds, max_entries=1000)

    def record_prompt_prefix(self, mode: str, static_prefix: str) -> tuple[str, bool]:
        digest = hashlib.sha256(f"{mode}:{static_prefix}".encode("utf-8")).hexdigest()[:16]
        seen = digest in self.prompt_hashes
        self.prompt_hashes[digest] = mode
        self.prompt_hashes.move_to_end(digest)
        while len(self.prompt_hashes) > 64:
            self.prompt_hashes.popitem(last=False)
        return digest, seen

    @staticmethod
    def _normalize_query(text: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[?!.,]+", "", text.strip().lower()))

    @staticmethod
    def _is_semantic_cacheable(*, role: str, intent: str, norm: str) -> bool:
        if role != "customer" or intent != "service_search" or len(norm) < 8:
            return False
        blocked_terms = (
            "my ", "my_", "book", "create", "update", "change", "modify",
            "reschedule", "cancel", "confirm", "approve", "reject", "address",
            "order", "hire", "schedule", "status", "track", "invoice",
            "payment", "worker", "wc-",
        )
        return not any(term in norm for term in blocked_terms)

    def get_semantic_reply(
        self,
        *,
        role: str,
        language: str,
        intent: str,
        message: str,
        user_id: str | None = None,
        location: str | None = None,
    ) -> dict[str, Any] | None:
        if not user_id:
            return None
        norm = self._normalize_query(message)
        if not self._is_semantic_cacheable(role=role, intent=intent, norm=norm):
            return None
        normalized_location = self._normalize_query(location or "")
        key = hashlib.sha256(
            f"{user_id}:{normalized_location}:{role}:{language}:{intent}:{norm}".encode("utf-8")
        ).hexdigest()[:24]
        return self.semantic.get(key)

    def set_semantic_reply(
        self,
        *,
        role: str,
        language: str,
        intent: str,
        message: str,
        payload: dict[str, Any],
        user_id: str | None = None,
        location: str | None = None,
    ) -> None:
        if not user_id:
            return None
        norm = self._normalize_query(message)
        if not self._is_semantic_cacheable(role=role, intent=intent, norm=norm):
            return None
        normalized_location = self._normalize_query(location or "")
        key = hashlib.sha256(
            f"{user_id}:{normalized_location}:{role}:{language}:{intent}:{norm}".encode("utf-8")
        ).hexdigest()[:24]
        self.semantic.set(key, payload)

    @staticmethod
    def tool_cache_key(user_id: str, org_id: str | None, tool_name: str, args: dict[str, Any]) -> str:
        stable_args = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
        digest = hashlib.sha256(stable_args.encode("utf-8")).hexdigest()[:16]
        return f"tool:{user_id}:{org_id or '-'}:{tool_name}:{digest}"

    def get_tool_result(self, user_id: str, org_id: str | None, tool_name: str, args: dict[str, Any]) -> tuple[bool, Any]:
        key = self.tool_cache_key(user_id, org_id, tool_name, args)
        val = self.tool.get(key)
        return (True, val) if val is not None else (False, None)

    def set_tool_result(self, user_id: str, org_id: str | None, tool_name: str, args: dict[str, Any], value: Any) -> None:
        key = self.tool_cache_key(user_id, org_id, tool_name, args)
        self.tool.set(key, value)

    def invalidate_user_tools(self, user_id: str) -> None:
        self.tool.delete_prefix(f"tool:{user_id}:")

    def retrieve_knowledge(self, query: str, intent: str, detected_category: str | None) -> tuple[list[str], bool]:
        """Selective RAG-style retrieval returning only relevant policy/workflow snippets."""
        tokens = f"{query} {intent} {detected_category or ''}".lower()
        key = hashlib.sha256(f"{intent}:{detected_category or ''}:{self._normalize_query(query)}".encode("utf-8")).hexdigest()[:20]
        cached = self.retrieval.get(key)
        if cached is not None:
            return cached, True

        hits: list[str] = []
        for _, keywords, snippet in _KNOWLEDGE_CHUNKS:
            if any(kw in tokens for kw in keywords):
                hits.append(snippet)
        # Keep retrieval compact (at most 2 relevant rules)
        selected = hits[:2]
        self.retrieval.set(key, selected)
        return selected, False

    def get_summary(self, scoped_thread_id: str, through_seq: int) -> str | None:
        cached = self.summary.get(scoped_thread_id)
        if cached and cached[0] == through_seq:
            return cached[1]
        return None

    def set_summary(self, scoped_thread_id: str, through_seq: int, summary_text: str) -> None:
        self.summary.set(scoped_thread_id, (through_seq, summary_text))


_COMPACT_SERVICE_KEYS = ("id", "name", "category", "base_price", "duration", "rating")
_COMPACT_PROF_KEYS = ("id", "name", "category", "experience_years", "is_available", "location")
_COMPACT_BOOKING_KEYS = (
    "id", "code", "service", "service_id", "status", "date", "address", "amount",
    "worker", "customer_name", "payment_status", "booking_otp_verified", "completion_otp_verified",
)
_COMPACT_ADDRESS_KEYS = ("id", "label", "address")
_COMPACT_MESSAGE_KEYS = ("id", "sender_name", "sender_role", "message", "is_self", "created_at")


def _pick(item: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {k: item[k] for k in keys if k in item and item[k] not in (None, "", [])}


def prune_tool_payload_for_llm(
    tool_name: str,
    data: Any,
    *,
    max_chars: int | None = None,
) -> tuple[str, int]:
    """Strip bloated fields from MCP responses before sending ToolMessage to the LLM.

    Returns (compact_json_string, chars_saved).
    """
    raw_len = len(json.dumps(data, ensure_ascii=False, default=str))
    limit = max_chars or settings.token_budget_tool_result_max_chars
    compact: Any = data

    if isinstance(data, dict) and data.get("error"):
        compact = {"error": str(data["error"])}
    elif tool_name in {"plan_booking_context", "find_services_and_professionals"} and isinstance(data, dict):
        services = [_pick(s, _COMPACT_SERVICE_KEYS) for s in (data.get("services") or [])[:10] if isinstance(s, dict)]
        pros = [_pick(p, _COMPACT_PROF_KEYS) for p in (data.get("professionals") or [])[:5] if isinstance(p, dict)]
        compact = {"services": services, "professionals": pros}
        if "saved_addresses" in data:
            addrs = [_pick(a, _COMPACT_ADDRESS_KEYS) for a in (data.get("saved_addresses") or [])[:4] if isinstance(a, dict)]
            compact["saved_addresses"] = addrs
    elif tool_name == "get_my_jobs" and isinstance(data, dict):
        compact = {
            "is_available": bool(data.get("is_available")),
            "verification_status": data.get("verification_status"),
            "counts": data.get("counts") or {},
            "earnings_completed": data.get("earnings_completed", 0),
            "jobs": [_pick(j, _COMPACT_BOOKING_KEYS) for j in (data.get("jobs") or [])[:6] if isinstance(j, dict)],
        }
    elif tool_name == "list_my_bookings" and isinstance(data, list):
        compact = [_pick(b, _COMPACT_BOOKING_KEYS) for b in data[:6] if isinstance(b, dict)]
    elif tool_name == "get_booking_details" and isinstance(data, dict):
        compact = _pick(data, _COMPACT_BOOKING_KEYS)
        if isinstance(data.get("charges"), list) and data["charges"]:
            compact["charges_count"] = len(data["charges"])
        if isinstance(data.get("events"), list) and data["events"]:
            compact["latest_event"] = data["events"][-1].get("status") if isinstance(data["events"][-1], dict) else None
    elif tool_name == "get_user_addresses" and isinstance(data, list):
        compact = [_pick(a, _COMPACT_ADDRESS_KEYS) for a in data[:5] if isinstance(a, dict)]
    elif tool_name == "get_booking_messages" and isinstance(data, list):
        compact = [_pick(m, _COMPACT_MESSAGE_KEYS) for m in data[-8:] if isinstance(m, dict)]
    elif tool_name == "get_work_photos" and isinstance(data, list):
        compact = [_pick(p, ("id", "phase", "caption", "materials_used", "url")) for p in data[:6] if isinstance(p, dict)]
    elif tool_name == "get_worker_location" and isinstance(data, dict):
        compact = _pick(data, ("booking_id", "latitude", "longitude", "accuracy_m", "updated_at", "status", "worker", "location"))
    elif tool_name == "get_earnings_summary" and isinstance(data, dict):
        summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
        payouts = data.get("payouts") if isinstance(data.get("payouts"), list) else []
        compact = {
            "summary": summary,
            "payouts": [_pick(p, ("id", "net_amount", "status", "period_label", "created_at")) for p in payouts[:4] if isinstance(p, dict)],
        }
    elif tool_name == "reschedule_booking" and isinstance(data, dict):
        b = data.get("booking") if isinstance(data.get("booking"), dict) else data
        compact = {"booking": _pick(b, _COMPACT_BOOKING_KEYS), "reschedule_fee_amount": data.get("reschedule_fee_amount", 0)}
    elif tool_name in {"request_additional_charge", "decide_additional_charge"} and isinstance(data, dict):
        compact = _pick(data, ("id", "booking_id", "description", "labour_amount", "requested_amount", "status", "decided_at"))
    elif tool_name in {"set_worker_availability", "add_work_photo"} and isinstance(data, dict):
        compact = _pick(data, ("id", "phase", "caption", "url", "is_available", "verification_status"))
    elif tool_name == "get_payment_status" and isinstance(data, dict):
        compact = _pick(
            data,
            ("status", "payment_status", "payment_method", "platform_fee_amount", "platform_fee_confirmed", "invoice_status", "invoice_number", "currency"),
        )
    elif tool_name == "get_invoice" and isinstance(data, dict):
        compact = _pick(
            data,
            ("invoice_number", "booking_code", "service", "base_amount", "platform_fee_amount", "total_amount", "payment_status", "payment_method", "paid_at"),
        )
    elif tool_name in {"create_booking", "update_booking", "cancel_booking", "accept_job", "reject_job", "update_job_status", "complete_job", "get_booking_status"} and isinstance(data, dict):
        compact = _pick(data, (*_COMPACT_BOOKING_KEYS, "scheduled_at", "next_step", "invoice_status", "message"))

    encoded = json.dumps(compact, ensure_ascii=False, separators=(",", ":"), default=str)
    if len(encoded) > limit:
        if isinstance(compact, list):
            trimmed = compact[:]
            while len(encoded) > limit and len(trimmed) > 1:
                trimmed.pop()
                encoded = json.dumps(trimmed, ensure_ascii=False, separators=(",", ":"), default=str)
        elif isinstance(compact, dict):
            encoded = encoded[: limit - 3] + "..."
    return encoded, max(0, raw_len - len(encoded))


def prune_stale_tool_messages(
    messages: list[AnyMessage],
    *,
    keep_recent_messages: int = 4,
) -> list[AnyMessage]:
    """Replace bloated ToolMessage bodies in older turns with a short summary marker."""
    if len(messages) <= keep_recent_messages:
        return messages
    cutoff = len(messages) - keep_recent_messages
    pruned: list[AnyMessage] = []
    for idx, msg in enumerate(messages):
        if idx < cutoff and isinstance(msg, ToolMessage):
            content_str = str(msg.content or "")
            if len(content_str) > 140:
                stub = f"[Archived tool output: {getattr(msg, 'name', 'tool')}]"
                pruned.append(ToolMessage(content=stub, tool_call_id=msg.tool_call_id, name=msg.name))
                continue
        pruned.append(msg)
    return pruned


@dataclass
class BudgetedWindowResult:
    messages: list[AnyMessage]
    estimated_history_tokens: int
    dropped_count: int
    pruned_messages_count: int


def apply_token_budget(
    messages: Sequence[AnyMessage],
    *,
    system_prompt: str,
    max_input_tokens: int | None = None,
    max_history_tokens: int | None = None,
    max_messages: int | None = None,
) -> BudgetedWindowResult:
    """Apply sliding-window + token-budget pruning without orphan ToolMessages."""
    total_cap = max_input_tokens or settings.token_budget_max_input
    sys_tokens = estimate_tokens(system_prompt)
    available_for_history = max(300, total_cap - sys_tokens)
    history_cap = min(max_history_tokens or settings.token_budget_history_tokens, available_for_history)
    msg_cap = max_messages or settings.sliding_window_keep_messages

    raw_list = list(messages)
    if len(raw_list) > msg_cap:
        start = len(raw_list) - msg_cap
        # Walk back or forward to keep clean HumanMessage boundary without splitting ToolMessage sequences.
        aligned = start
        for idx in range(start, len(raw_list)):
            if isinstance(raw_list[idx], HumanMessage):
                if idx == len(raw_list) - 1 and start > 0:
                    floor = max(0, len(raw_list) - (msg_cap * 2))
                    for prev_idx in range(start - 1, floor - 1, -1):
                        if isinstance(raw_list[prev_idx], HumanMessage):
                            aligned = prev_idx
                            break
                    else:
                        aligned = idx
                else:
                    aligned = idx
                break
        else:
            for idx in range(start - 1, -1, -1):
                if isinstance(raw_list[idx], HumanMessage):
                    aligned = idx
                    break
        candidate = raw_list[aligned:]
        dropped = aligned
    else:
        candidate = raw_list
        dropped = 0

    pruned_msgs = prune_stale_tool_messages(candidate, keep_recent_messages=4)
    pruned_count = sum(1 for a, b in zip(candidate, pruned_msgs) if a is not b)

    # Drop leading turns if estimated tokens still exceed history_cap, always keeping at least the newest turn.
    tokens = sum(estimate_message_tokens(m) for m in pruned_msgs)
    while len(pruned_msgs) > 2 and tokens > history_cap:
        # Remove up to next HumanMessage boundary to keep tool pairs intact.
        cut = 1
        while cut < len(pruned_msgs) - 1 and not isinstance(pruned_msgs[cut], HumanMessage):
            cut += 1
        if cut >= len(pruned_msgs):
            break
        removed = pruned_msgs[:cut]
        pruned_msgs = pruned_msgs[cut:]
        dropped += len(removed)
        tokens = sum(estimate_message_tokens(m) for m in pruned_msgs)

    return BudgetedWindowResult(
        messages=pruned_msgs,
        estimated_history_tokens=tokens,
        dropped_count=dropped,
        pruned_messages_count=pruned_count,
    )


@dataclass
class TurnUsageSummary:
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0
    total_tokens: int = 0
    agent_iterations: int = 0
    estimated_cost_usd: float = 0.0
    from_provider: bool = False


def compute_cost_usd(input_tokens: int, output_tokens: int, cached_input_tokens: int = 0) -> float:
    uncached_in = max(0, input_tokens - cached_input_tokens)
    cost = (
        (uncached_in / 1_000_000.0) * settings.llm_input_cost_per_1m_usd
        + (cached_input_tokens / 1_000_000.0) * settings.llm_cached_input_cost_per_1m_usd
        + (output_tokens / 1_000_000.0) * settings.llm_output_cost_per_1m_usd
    )
    return round(cost, 6)


def extract_turn_usage(
    messages: Sequence[AnyMessage],
    *,
    fallback_input_tokens: int = 0,
    fallback_output_text: str = "",
    iterations: int = 1,
) -> TurnUsageSummary:
    """Aggregate real provider usage_metadata across all AIMessages produced in a turn."""
    in_tok = 0
    out_tok = 0
    cached_tok = 0
    total_tok = 0
    saw_provider = False

    ai_count = 0
    for msg in messages:
        if not isinstance(msg, AIMessage):
            continue
        ai_count += 1
        um = getattr(msg, "usage_metadata", None) or (getattr(msg, "response_metadata", None) or {}).get("usage_metadata")
        if isinstance(um, dict) and (um.get("input_tokens") or um.get("prompt_token_count") or um.get("output_tokens") or um.get("response_token_count")):
            saw_provider = True
            p_in = int(um.get("input_tokens") or um.get("prompt_token_count") or 0)
            p_out = int(um.get("output_tokens") or um.get("response_token_count") or 0)
            details = um.get("input_token_details") if isinstance(um.get("input_token_details"), dict) else {}
            p_cached = int(details.get("cache_read") or um.get("cached_content_token_count") or 0)
            p_tot = int(um.get("total_tokens") or um.get("total_token_count") or (p_in + p_out))
            in_tok += p_in
            out_tok += p_out
            cached_tok += p_cached
            total_tok += p_tot

    if not saw_provider:
        in_tok = max(0, fallback_input_tokens)
        out_tok = estimate_tokens(fallback_output_text) if fallback_output_text else 0
        total_tok = in_tok + out_tok

    resolved_iters = max(iterations, ai_count, 1)
    return TurnUsageSummary(
        input_tokens=in_tok,
        output_tokens=out_tok,
        cached_input_tokens=cached_tok,
        total_tokens=total_tok or (in_tok + out_tok),
        agent_iterations=resolved_iters,
        estimated_cost_usd=compute_cost_usd(in_tok, out_tok, cached_tok),
        from_provider=saw_provider,
    )
