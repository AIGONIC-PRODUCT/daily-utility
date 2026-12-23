import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from typing import Any, Literal

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from features.agent.memory import ContextCache, MemoryStore, UserMemoryData
from features.agent.router import IntentSentimentResult
from features.mcp_bridge import (
    MCPAuthError,
    MCPToolCallError,
    MCPUnavailableError,
    mcp_client,
)

MUTATING_BOOKING_TOOLS = frozenset({"create_booking", "update_booking", "cancel_booking"})


@dataclass
class AgentUserContext:
    """Verified user and domain context provided to the Gemini agent."""

    user_id: str
    name: str
    role: str
    organization_id: str | None = None
    is_verified: bool = False
    location_hint: str | None = None
    saved_addresses: list[dict[str, Any]] = field(default_factory=list)
    recent_bookings: list[dict[str, Any]] = field(default_factory=list)
    user_memory: UserMemoryData = field(default_factory=UserMemoryData)
    mcp_available: bool = True


class _PlanBookingInput(BaseModel):
    query: str = Field(description="Service request keywords, e.g. 'plumber' or 'AC repair'")
    location: str | None = Field(default=None, description="Optional city or neighborhood filter")
    limit: int = Field(default=5, ge=1, le=10)


class _SearchCatalogInput(BaseModel):
    query: str = Field(description="Keywords for service or worker category")
    category: str | None = Field(default=None, description="Optional category filter")
    location: str | None = Field(default=None, description="Optional location filter")
    limit: int = Field(default=5, ge=1, le=10)


class _EmptyInput(BaseModel):
    pass


class _ListBookingsInput(BaseModel):
    status_filter: str | None = Field(
        default=None,
        description="Optional status filter such as pending, assigned, accepted, in_progress, completed, cancelled",
    )


class _BookingIdInput(BaseModel):
    booking_id: str = Field(description="Booking UUID or human code such as WC-261214-ABC123")


class _CreateBookingInput(BaseModel):
    service_id: int = Field(description="Numeric service ID from catalog search")
    scheduled_at: str = Field(description="ISO-8601 UTC/offset datetime for the service appointment")
    address: str = Field(min_length=4, description="Full service address")
    instructions: str = Field(default="", description="Optional problem details or instructions")


class _UpdateBookingInput(BaseModel):
    booking_id: str = Field(description="Booking UUID or code")
    scheduled_at: str | None = Field(default=None, description="Updated ISO-8601 datetime")
    address: str | None = Field(default=None, description="Updated service address")
    instructions: str | None = Field(default=None, description="Updated instructions")


class _CancelBookingInput(BaseModel):
    booking_id: str = Field(description="Booking UUID or code")
    reason: str = Field(default="", description="Reason for cancellation")


async def build_agent_context(
    user_bearer_token: str,
    *,
    profile: dict[str, Any] | None = None,
    location_hint: str | None = None,
    include_mcp_context: bool = True,
    context_cache: ContextCache | None = None,
    memory_store: MemoryStore | None = None,
) -> AgentUserContext:
    """Gather verified profile, long-term memory, and cached/parallel MCP context."""
    resolved_profile = profile or await mcp_client.fetch_user_profile(user_bearer_token)
    user_id = str(resolved_profile["id"])
    role = str(resolved_profile.get("role") or "customer")

    bookings: list[dict[str, Any]] = []
    addresses: list[dict[str, Any]] = []
    user_memory = UserMemoryData()
    mcp_available = True

    cached = context_cache.get(user_id) if (include_mcp_context and context_cache is not None) else None
    mem_coro = memory_store.get(user_id) if memory_store is not None else None

    if include_mcp_context and cached is None:
        tasks: list[Any] = [mcp_client.call_tool("list_my_bookings", {}, user_bearer_token)]
        if role == "customer":
            tasks.append(mcp_client.call_tool("get_user_addresses", {}, user_bearer_token))
        if mem_coro is not None:
            tasks.append(mem_coro)

        results = await asyncio.gather(*tasks, return_exceptions=True)

        if isinstance(results[0], Exception):
            if isinstance(results[0], MCPAuthError):
                raise results[0]
            if isinstance(results[0], MCPUnavailableError):
                mcp_available = False
        elif isinstance(results[0], list):
            bookings = results[0][:5]

        idx = 1
        if role == "customer":
            if isinstance(results[idx], Exception):
                if isinstance(results[idx], MCPAuthError):
                    raise results[idx]
                if isinstance(results[idx], MCPUnavailableError):
                    mcp_available = False
            elif isinstance(results[idx], list):
                addresses = results[idx][:5]
            idx += 1

        if mem_coro is not None and isinstance(results[idx], UserMemoryData):
            user_memory = results[idx]

        if context_cache is not None and mcp_available:
            context_cache.set(user_id, bookings, addresses)
    else:
        if cached is not None:
            bookings, addresses = cached
        if mem_coro is not None:
            user_memory = await mem_coro

    return AgentUserContext(
        user_id=user_id,
        name=str(resolved_profile.get("name") or "User"),
        role=role,
        organization_id=resolved_profile.get("organization_id"),
        is_verified=bool(resolved_profile.get("is_verified")),
        location_hint=location_hint,
        saved_addresses=addresses,
        recent_bookings=bookings,
        user_memory=user_memory,
        mcp_available=mcp_available,
    )


_MCP_TOOL_SPECS: tuple[tuple[str, str, type[BaseModel]], ...] = (
    (
        "plan_booking_context",
        "Best first tool when the user wants to book a service (e.g. 'order a plumber'): fetches matching services, approved professionals, and saved addresses in one call.",
        _PlanBookingInput,
    ),
    (
        "find_services_and_professionals",
        "Search active services and verified professionals by keywords, category, or location.",
        _SearchCatalogInput,
    ),
    (
        "get_user_addresses",
        "List saved addresses for the signed-in customer.",
        _EmptyInput,
    ),
    (
        "list_my_bookings",
        "List bookings belonging to the signed-in user.",
        _ListBookingsInput,
    ),
    (
        "get_booking_details",
        "Get detailed status, charges, and events for a specific booking ID or code.",
        _BookingIdInput,
    ),
    (
        "create_booking",
        "Create a new service booking. Requires user confirmation before execution.",
        _CreateBookingInput,
    ),
    (
        "update_booking",
        "Reschedule or update address/instructions on a pending or assigned booking. Requires user confirmation.",
        _UpdateBookingInput,
    ),
    (
        "cancel_booking",
        "Cancel an eligible booking. Requires user confirmation.",
        _CancelBookingInput,
    ),
)


def build_mcp_tools(user_bearer_token: str) -> list[StructuredTool]:
    """Create LangChain tools backed by the authenticated BowMCPClient."""

    def _make_tool(name: str, description: str, args_schema: type[BaseModel]) -> StructuredTool:
        async def _call(**kwargs: Any) -> str:
            clean_args = {k: v for k, v in kwargs.items() if v is not None}
            try:
                data = await mcp_client.call_tool(name, clean_args, user_bearer_token)
                return json.dumps(data, ensure_ascii=False, default=str)
            except (MCPToolCallError, MCPUnavailableError) as exc:
                return json.dumps({"error": str(exc)}, ensure_ascii=False)

        return StructuredTool.from_function(
            coroutine=_call,
            name=name,
            description=description,
            args_schema=args_schema,
        )

    return [_make_tool(name, desc, schema) for name, desc, schema in _MCP_TOOL_SPECS]


_STATIC_RULES_BASE = (
    "You are BOW, assistant for Daily utility (home services & bookings).\n"
    "Rules:\n"
    "- Never fabricate prices, services, workers, or bookings; rely strictly on tools/context.\n"
    "- Reuse context/summary facts before calling read tools again; avoid duplicate tool calls.\n"
    "- Call `plan_booking_context` first when booking a service; ask one short question for missing service, ISO-8601 time, or address.\n"
    "- Mutating tools (`create_booking`, `update_booking`, `cancel_booking`) require confirmation—call only when parameters are complete.\n"
    "- Never request passwords, OTPs, or card details."
)


def get_static_system_prefix(mode: Literal["text", "voice"]) -> str:
    """Return the volatile-free cacheable static prompt prefix."""
    mode_rule = (
        "Mode: VOICE (1-2 brief natural sentences, no markdown/URLs/emojis)."
        if mode == "voice"
        else "Mode: TEXT (concise, direct answers)."
    )
    return f"{_STATIC_RULES_BASE}\n{mode_rule}"


def build_system_prompt(
    ctx: AgentUserContext,
    mode: Literal["text", "voice"],
    intent_info: IntentSentimentResult | None = None,
    language: Literal["en", "ta", "hi"] = "en",
    *,
    rolling_summary: str = "",
    active_state: dict[str, Any] | None = None,
    retrieved_knowledge: list[str] | None = None,
) -> str:
    """Build a token-budgeted prompt with a stable cacheable prefix and selective dynamic context."""
    intent = intent_info.intent if intent_info else "general"
    sentiment = intent_info.sentiment if intent_info else "neutral"
    static_prefix = get_static_system_prefix(mode)

    # Dynamic additions stay strictly below the static prefix so prompt caching remains intact.
    dynamic_lines: list[str] = []
    if language != "en":
        lang_name = {"ta": "Tamil (தமிழ்)", "hi": "Hindi (हिन्दी)"}.get(language, "English")
        dynamic_lines.append(f"Language: {lang_name}.")
    if sentiment == "urgent":
        dynamic_lines.append("URGENCY DETECTED: prioritize fastest slot, skip small talk.")
    elif sentiment == "frustrated":
        dynamic_lines.append("FRUSTRATED USER DETECTED: acknowledge inconvenience briefly, resolve immediately.")
    if retrieved_knowledge:
        dynamic_lines.append("Relevant Policy:\n- " + "\n- ".join(retrieved_knowledge))
    if rolling_summary.strip():
        dynamic_lines.append(f"Summary: {rolling_summary.strip()}")

    # Inject only task-relevant fields to keep input tokens low.
    trusted_context: dict[str, Any] = {
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "user": {"name": ctx.name, "role": ctx.role},
    }
    if ctx.location_hint:
        trusted_context["user"]["location"] = ctx.location_hint
    if intent_info and intent_info.detected_category:
        trusted_context["category"] = intent_info.detected_category
    if active_state:
        compact_state = {k: v for k, v in active_state.items() if v not in (None, "", [])}
        if compact_state:
            trusted_context["state"] = compact_state
    if intent in {"booking_create", "service_search", "general"} and ctx.saved_addresses:
        trusted_context["addresses"] = [
            {k: a[k] for k in ("label", "address") if a.get(k)}
            for a in ctx.saved_addresses[:3]
        ]
    if intent in {"booking_status", "booking_cancel", "general"} and ctx.recent_bookings:
        trusted_context["bookings"] = [
            {k: b[k] for k in ("id", "code", "service", "status", "date") if b.get(k) is not None}
            for b in ctx.recent_bookings[:3]
        ]
    mem_compact = {
        k: v
        for k, v in {
            "category": ctx.user_memory.preferred_category,
            "address": ctx.user_memory.preferred_address,
            "last_code": ctx.user_memory.last_booking_code,
        }.items()
        if v
    }
    if mem_compact:
        trusted_context["memory"] = mem_compact
    if not ctx.mcp_available:
        trusted_context["mcp_available"] = False

    dynamic_lines.append(f"Context: {json.dumps(trusted_context, ensure_ascii=False, separators=(',', ':'), default=str)}")
    return static_prefix + "\n" + "\n".join(dynamic_lines)
