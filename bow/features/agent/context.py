import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from typing import Any, Literal

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

MUTATING_BOOKING_TOOLS = frozenset({
    "create_booking",
    "update_booking",
    "cancel_booking",
    "reschedule_booking",
    "decide_additional_charge",
    "accept_job",
    "reject_job",
})

from features.agent.memory import ContextCache, MemoryStore, UserMemoryData
from features.agent.router import IntentSentimentResult
from features.mcp_bridge.client import (
    MCPAuthError,
    MCPToolCallError,
    MCPUnavailableError,
    mcp_client,
)


@dataclass
class AgentUserContext:
    """Verified user and domain context provided to the Customer/Worker Gemini agent."""

    user_id: str
    name: str
    role: str
    mobile: str | None = None
    organization_id: str | None = None
    is_verified: bool = False
    location_hint: str | None = None
    saved_addresses: list[dict[str, Any]] = field(default_factory=list)
    recent_bookings: list[dict[str, Any]] = field(default_factory=list)
    worker_meta: dict[str, Any] = field(default_factory=dict)
    user_memory: UserMemoryData = field(default_factory=UserMemoryData)
    mcp_available: bool = True


class _PlanBookingInput(BaseModel):
    query: str = Field(description="Service request keywords, e.g. 'plumber' or 'AC repair'")
    location: str | None = Field(default=None, description="Optional city or neighborhood filter")
    limit: int = Field(default=5, ge=1, le=10)


class _SearchCatalogInput(BaseModel):
    query: str = Field(description="Keywords for service or worker category, or 'all' to list all active services")
    category: str | None = Field(default=None, description="Optional category filter")
    location: str | None = Field(default=None, description="Optional location filter")
    limit: int = Field(default=10, ge=1, le=20)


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


class _GetMyJobsInput(BaseModel):
    status_filter: str | None = Field(
        default=None,
        description="Optional status filter: pending, assigned, accepted, on_the_way, arrived, in_progress, completed, closed",
    )


class _UpdateJobStatusInput(BaseModel):
    booking_id: str = Field(description="Booking UUID or code")
    status: Literal["on_the_way", "arrived", "in_progress", "completed", "closed"] = Field(
        description="Target status following accepted->on_the_way->arrived->in_progress->completed->closed"
    )
    otp: str | None = Field(
        default=None,
        description="4-digit customer Arrival OTP (required to move to in_progress) or Completion OTP (for completed)",
    )
    note: str = Field(default="", description="Optional progress note")


class _ReviewWorkerInput(BaseModel):
    booking_id: str = Field(description="Completed booking UUID or code")
    rating: int = Field(ge=1, le=5, description="Rating from 1 to 5")
    comment: str = Field(default="", description="Optional review feedback")


class _SendBookingMessageInput(BaseModel):
    booking_id: str = Field(description="Booking UUID or code")
    message: str = Field(min_length=1, max_length=1500, description="Message text to send")


class _RescheduleBookingInput(BaseModel):
    booking_id: str = Field(description="Booking UUID or code")
    scheduled_at: str = Field(description="New future ISO-8601 datetime")
    reason: str = Field(default="Customer requested reschedule", description="Reason for rescheduling")


class _SetWorkerAvailabilityInput(BaseModel):
    is_available: bool = Field(description="True to go online and receive offers; False to go offline")


class _ChargeItemSchema(BaseModel):
    name: str = Field(description="Material or item description")
    quantity: float = Field(gt=0, description="Item quantity")
    unit_price: float = Field(ge=0, description="Unit price in INR")


class _RequestAdditionalChargeInput(BaseModel):
    booking_id: str = Field(description="In-progress booking UUID or code")
    description: str = Field(min_length=3, description="Explanation of extra materials/work")
    items: list[_ChargeItemSchema] = Field(default_factory=list, description="Itemized materials list")
    labour_amount: float = Field(default=0.0, ge=0, description="Additional labour cost in INR")


class _DecideAdditionalChargeInput(BaseModel):
    charge_id: str = Field(description="Charge request UUID from booking details")
    decision: Literal["approved", "rejected"] = Field(description="'approved' or 'rejected'")
    note: str = Field(default="", description="Optional customer note")


class _AddWorkPhotoInput(BaseModel):
    booking_id: str = Field(description="Assigned booking UUID or code")
    phase: Literal["before", "after"] = Field(description="'before' or 'after'")
    image_base64: str = Field(description="Base64-encoded JPG, PNG, or WebP photo data")
    caption: str = Field(default="", description="Optional caption")
    materials_used: str = Field(default="", description="Optional materials summary")
    filename: str = Field(default="work-photo.jpg", description="Image filename")
    mime_type: str = Field(default="image/jpeg", description="MIME type (image/jpeg, image/png, image/webp)")


class _CompleteJobInput(BaseModel):
    booking_id: str = Field(description="In-progress booking UUID or code")
    otp: str = Field(description="4-digit customer Completion OTP")


class _EarningsSummaryInput(BaseModel):
    period: Literal["today", "week", "month"] = Field(default="today", description="Earnings period")


async def build_agent_context(
    user_bearer_token: str,
    *,
    profile: dict[str, Any] | None = None,
    location_hint: str | None = None,
    include_mcp_context: bool = True,
    context_cache: ContextCache | None = None,
    memory_store: MemoryStore | None = None,
) -> AgentUserContext:
    """Gather verified profile, long-term memory, and cached/parallel role-specific MCP context."""
    resolved_profile = profile or await mcp_client.fetch_user_profile(user_bearer_token)
    user_id = str(resolved_profile["id"])
    role = str(resolved_profile.get("role") or "customer")

    bookings: list[dict[str, Any]] = []
    addresses: list[dict[str, Any]] = []
    worker_meta: dict[str, Any] = {}
    user_memory = UserMemoryData()
    mcp_available = True

    cached = context_cache.get(user_id) if (include_mcp_context and context_cache is not None) else None
    mem_coro = memory_store.get(user_id) if memory_store is not None else None

    if include_mcp_context and cached is None:
        primary_tool = "get_my_jobs" if role == "worker" else "list_my_bookings"
        tasks: list[Any] = [mcp_client.call_tool(primary_tool, {}, user_bearer_token)]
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
        elif role == "worker" and isinstance(results[0], dict):
            dash = results[0]
            bookings = (dash.get("jobs") or [])[:5]
            worker_meta = {
                "verification_status": dash.get("verification_status"),
                "is_available": bool(dash.get("is_available")),
                "counts": dash.get("counts") or {},
                "earnings_completed": dash.get("earnings_completed", 0),
            }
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

        if context_cache is not None and mcp_available and role != "worker":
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
        mobile=resolved_profile.get("mobile"),
        organization_id=resolved_profile.get("organization_id"),
        is_verified=bool(resolved_profile.get("is_verified")),
        location_hint=location_hint,
        saved_addresses=addresses,
        recent_bookings=bookings,
        worker_meta=worker_meta,
        user_memory=user_memory,
        mcp_available=mcp_available,
    )


_COMMON_TOOL_SPECS: dict[str, tuple[str, type[BaseModel]]] = {
    "plan_booking_context": (
        "Best first tool when the customer wants to book a service: fetches matching services, approved professionals, and saved addresses in one call.",
        _PlanBookingInput,
    ),
    "find_services_and_professionals": (
        "Search active services and verified professionals by keywords, category, or location.",
        _SearchCatalogInput,
    ),
    "get_user_addresses": (
        "List saved addresses for the signed-in customer.",
        _EmptyInput,
    ),
    "list_my_bookings": (
        "List bookings belonging to the signed-in customer.",
        _ListBookingsInput,
    ),
    "get_booking_details": (
        "Get detailed status, charges, and events for a specific booking ID or code.",
        _BookingIdInput,
    ),
    "create_booking": (
        "Create a new service booking. Call this tool immediately once service_id, scheduled_at, and address are known; the system's confirmation gate automatically asks the user to confirm.",
        _CreateBookingInput,
    ),
    "update_booking": (
        "Update scheduled_at, address, or instructions on a pending or assigned booking. Call this tool immediately once booking_id and the fields to change are known; the system's confirmation gate automatically asks the user to confirm.",
        _UpdateBookingInput,
    ),
    "cancel_booking": (
        "Cancel an eligible booking. Call this tool immediately once booking_id is known; the system's confirmation gate automatically asks the user to confirm.",
        _CancelBookingInput,
    ),
    "get_my_jobs": (
        "Show pending job offers, assigned/active jobs, online status, and earnings summary for the worker.",
        _GetMyJobsInput,
    ),
    "accept_job": (
        "Accept a pending offer or assigned booking for the worker. Call immediately when booking_id is known; the confirmation gate handles approval.",
        _BookingIdInput,
    ),
    "reject_job": (
        "Decline a pending offer or newly assigned booking for the worker. Call immediately when booking_id is known; the confirmation gate handles approval.",
        _BookingIdInput,
    ),
    "update_job_status": (
        "Update an assigned job status (`on_the_way`, `arrived`, `in_progress`, `completed`, `closed`) enforcing transition and 4-digit OTP rules.",
        _UpdateJobStatusInput,
    ),
    "get_payment_status": (
        "Check payment status, cash/online state, platform fee, and whether the final invoice is generated.",
        _BookingIdInput,
    ),
    "get_invoice": (
        "Retrieve the final paid invoice breakdown for a booking once payment is confirmed.",
        _BookingIdInput,
    ),
    "review_worker": (
        "Submit a 1-5 star rating and optional comment on a completed booking.",
        _ReviewWorkerInput,
    ),
    "get_booking_messages": (
        "Read chat messages between customer and assigned worker for a booking.",
        _BookingIdInput,
    ),
    "send_booking_message": (
        "Send a chat message on an active accepted booking.",
        _SendBookingMessageInput,
    ),
    "get_booking_status": (
        "Show concise booking status, assigned worker, schedule, OTP verification flags, and next step.",
        _BookingIdInput,
    ),
    "reschedule_booking": (
        "Reschedule an eligible pending or assigned booking to a new future ISO-8601 date/time with a reason. Call immediately once parameters are known; the confirmation gate handles approval.",
        _RescheduleBookingInput,
    ),
    "set_worker_availability": (
        "Switch worker online (True) or offline (False) to receive job offers.",
        _SetWorkerAvailabilityInput,
    ),
    "get_worker_location": (
        "Get the assigned worker's live tracking coordinates and arrival status for an active booking.",
        _BookingIdInput,
    ),
    "request_additional_charge": (
        "Send an itemized extra materials/labour charge request for customer approval on an in-progress booking.",
        _RequestAdditionalChargeInput,
    ),
    "decide_additional_charge": (
        "Approve or reject a worker's extra-charge request as the customer. Call immediately when charge_id and decision are known; the confirmation gate handles approval.",
        _DecideAdditionalChargeInput,
    ),
    "add_work_photo": (
        "Upload a before or after work photo with optional caption and materials summary.",
        _AddWorkPhotoInput,
    ),
    "get_work_photos": (
        "List uploaded before and after work photos for a booking.",
        _BookingIdInput,
    ),
    "complete_job": (
        "Complete an in-progress job using the customer's 4-digit Completion OTP.",
        _CompleteJobInput,
    ),
    "get_earnings_summary": (
        "Show worker verified earnings summary and payout status for today, week, or month.",
        _EarningsSummaryInput,
    ),
}

_CUSTOMER_TOOL_NAMES: tuple[str, ...] = (
    "plan_booking_context",
    "find_services_and_professionals",
    "get_user_addresses",
    "list_my_bookings",
    "get_booking_details",
    "get_booking_status",
    "create_booking",
    "update_booking",
    "reschedule_booking",
    "cancel_booking",
    "get_worker_location",
    "decide_additional_charge",
    "get_work_photos",
    "get_payment_status",
    "get_invoice",
    "review_worker",
    "get_booking_messages",
    "send_booking_message",
)

_WORKER_TOOL_NAMES: tuple[str, ...] = (
    "get_my_jobs",
    "set_worker_availability",
    "accept_job",
    "reject_job",
    "update_job_status",
    "complete_job",
    "request_additional_charge",
    "add_work_photo",
    "get_work_photos",
    "get_booking_details",
    "get_booking_status",
    "get_earnings_summary",
    "get_payment_status",
    "get_booking_messages",
    "send_booking_message",
)

_AGENCY_TOOL_NAMES: tuple[str, ...] = (
    "find_services_and_professionals",
    "list_my_bookings",
    "get_booking_details",
    "get_booking_status",
    "get_worker_location",
    "get_work_photos",
    "cancel_booking",
    "get_payment_status",
    "get_invoice",
    "get_booking_messages",
    "send_booking_message",
)


def build_mcp_tools(user_bearer_token: str, role: str = "customer") -> list[StructuredTool]:
    """Create role-scoped LangChain tools (`CustomerAgent` vs `WorkerAgent`) backed by MCP."""
    if role == "worker":
        selected_names = _WORKER_TOOL_NAMES
    elif role in {"agency", "admin"}:
        selected_names = _AGENCY_TOOL_NAMES
    else:
        selected_names = _CUSTOMER_TOOL_NAMES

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

    return [
        _make_tool(name, *_COMMON_TOOL_SPECS[name])
        for name in selected_names
    ]


_CUSTOMER_STATIC_RULES = (
    "You are BOW Customer Agent for Daily utility (home services & bookings).\n"
    "Rules:\n"
    "- Never fabricate prices, workers, locations, invoices, or bookings; rely strictly on tools/context.\n"
    "- If any tool returns an error, report the failure honestly and never claim empty results or zero bookings.\n"
    "- Reuse context/summary facts before calling read tools again; avoid duplicate tool calls.\n"
    "- Call `plan_booking_context` first when booking if service_id or address is unknown; ask one short question for missing service, ISO-8601 time, or address.\n"
    "- Use `get_booking_status`, `get_worker_location`, `decide_additional_charge`, `get_work_photos`, `get_payment_status`, `get_invoice`, `review_worker`, and message tools across the booking lifecycle.\n"
    "- IMPORTANT: Never ask for confirmation in plain text before calling a mutating tool (`create_booking`, `update_booking`, `reschedule_booking`, `cancel_booking`, `decide_additional_charge`). As soon as the required parameters are known, CALL the tool immediately—the system's confirmation gate automatically pauses and asks the user to confirm.\n"
    "- Never request passwords, OTPs, or card details."
)

_WORKER_STATIC_RULES = (
    "You are BOW Worker Agent for Daily utility (provider jobs & lifecycle).\n"
    "Rules:\n"
    "- Never fabricate jobs, OTP verification, earnings, or customer details; rely strictly on tools/context.\n"
    "- Reuse context/summary facts before calling `get_my_jobs` or `get_booking_details` again.\n"
    "- Toggle online/offline with `set_worker_availability`. Never ask for confirmation in plain text before calling `accept_job` or `reject_job`; call the tool immediately so the confirmation gate stages it.\n"
    "- Advance statuses via `update_job_status` (`on_the_way -> arrived -> in_progress` with Arrival OTP) and finish via `complete_job` with the 4-digit Completion OTP.\n"
    "- Use `request_additional_charge`, `add_work_photo`/`get_work_photos`, booking messages, and `get_earnings_summary` during/after jobs."
)


def get_static_system_prefix(mode: Literal["text", "voice"], role: str = "customer") -> str:
    """Return the volatile-free cacheable static prompt prefix for Customer vs Worker agent."""
    mode_rule = (
        "Mode: VOICE (1-2 brief natural sentences, no markdown/URLs/emojis)."
        if mode == "voice"
        else "Mode: TEXT (concise, direct answers)."
    )
    base = _WORKER_STATIC_RULES if role == "worker" else _CUSTOMER_STATIC_RULES
    return f"{base}\n{mode_rule}"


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
    """Build a token-budgeted prompt with a role-scoped cacheable prefix and selective dynamic context."""
    intent = intent_info.intent if intent_info else "general"
    sentiment = intent_info.sentiment if intent_info else "neutral"
    static_prefix = get_static_system_prefix(mode, role=ctx.role)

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

    trusted_context: dict[str, Any] = {
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "now_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "user": {
            "name": ctx.name,
            "role": ctx.role,
            **({"mobile": ctx.mobile} if ctx.mobile else {}),
        },
    }
    if ctx.location_hint:
        trusted_context["user"]["location"] = ctx.location_hint
    if ctx.worker_meta:
        trusted_context["worker"] = ctx.worker_meta
    if intent_info and intent_info.detected_category:
        trusted_context["category"] = intent_info.detected_category
    if active_state:
        compact_state = {k: v for k, v in active_state.items() if v not in (None, "", [])}
        if compact_state:
            trusted_context["state"] = compact_state
    if ctx.role == "customer" and intent in {"booking_create", "service_search", "general"} and ctx.saved_addresses:
        trusted_context["addresses"] = [
            {k: a[k] for k in ("label", "address") if a.get(k)}
            for a in ctx.saved_addresses[:3]
        ]
    if intent in {
        "booking_status",
        "booking_cancel",
        "job_list",
        "job_action",
        "job_status",
        "payment_invoice",
        "review",
        "booking_message",
        "general",
    } and ctx.recent_bookings:
        key_label = "jobs" if ctx.role == "worker" else "bookings"
        trusted_context[key_label] = [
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
