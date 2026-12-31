import re
from typing import Any, Literal

from langchain_core.messages import AIMessage

from config.settings import settings
from features.agent.context import AgentUserContext
from features.agent.router import IntentSentimentResult
from features.agent.schemas import AgentResponse, UICard
from features.mcp_bridge import mcp_client


def format_spoken_text(text: str) -> str:
    """Convert display markdown text into concise, TTS-friendly speech."""
    cleaned = re.sub(r"```.*?```", "", text, flags=re.S)
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    cleaned = re.sub(r"[*_`#>]+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) <= 260:
        return cleaned
    sentences = re.split(r"(?<=[.!?])\s+", cleaned)
    short = " ".join(sentences[:2]).strip()
    return short[:260] if short else cleaned[:260]


def extract_ai_text(messages: list[Any]) -> str:
    for msg in reversed(messages):
        if isinstance(msg, AIMessage) and msg.content:
            if isinstance(msg.content, list):
                parts = [
                    str(part.get("text", ""))
                    for part in msg.content
                    if isinstance(part, dict) and part.get("text")
                ]
                if parts:
                    return "\n".join(parts).strip()
            return str(msg.content).strip()
    return "How can I help you today?"


def build_ui_card(tool_payload: Any, pending: dict[str, Any] | None) -> UICard | None:
    if pending:
        return UICard(
            type="confirmation",
            title="Confirm Action",
            subtitle=pending["summary"],
            items=[pending["arguments"]],
            actions=["approve", "reject"],
        )
    if isinstance(tool_payload, dict) and "services" in tool_payload:
        services = tool_payload.get("services") or []
        return UICard(
            type="services",
            title="Matching Services",
            items=services[:5],
            actions=["select_service"],
        )
    if isinstance(tool_payload, dict) and tool_payload.get("code") and tool_payload.get("status"):
        return UICard(
            type="booking",
            title=f"Booking {tool_payload.get('code')}",
            subtitle=f"Status: {tool_payload.get('status')}",
            items=[tool_payload],
        )
    if isinstance(tool_payload, dict) and isinstance(tool_payload.get("booking"), dict) and tool_payload["booking"].get("code"):
        bk = tool_payload["booking"]
        return UICard(
            type="booking",
            title=f"Booking {bk.get('code')}",
            subtitle=f"Status: {bk.get('status', '')}",
            items=[bk],
        )
    if isinstance(tool_payload, dict) and "jobs" in tool_payload:
        jobs = tool_payload.get("jobs") or []
        return UICard(
            type="bookings_list",
            title="Your Jobs & Offers",
            subtitle=f"{len(jobs)} job(s)",
            items=jobs[:5],
        )
    if isinstance(tool_payload, dict) and "summary" in tool_payload and "payouts" in tool_payload:
        summary = tool_payload.get("summary") if isinstance(tool_payload.get("summary"), dict) else {}
        return UICard(
            type="info",
            title="Earnings & Payouts",
            subtitle=f"Net: INR {float(summary.get('net_earnings') or 0):.0f}",
            items=[summary],
        )
    if isinstance(tool_payload, dict) and ("latitude" in tool_payload or "location" in tool_payload) and "booking_id" in tool_payload:
        has_coords = tool_payload.get("latitude") is not None
        return UICard(
            type="info",
            title="Worker Location" if has_coords else "Location Unavailable",
            subtitle="Live tracking active" if has_coords else "Worker has not started live location sharing yet",
            items=[tool_payload],
        )
    if isinstance(tool_payload, dict) and tool_payload.get("invoice_number") and "total_amount" in tool_payload:
        return UICard(
            type="booking",
            title=f"Invoice {tool_payload.get('invoice_number')}",
            subtitle=f"Total: INR {float(tool_payload.get('total_amount') or 0):.0f} · {tool_payload.get('payment_status', '')}",
            items=[tool_payload],
        )
    if isinstance(tool_payload, dict) and "payment_status" in tool_payload and "invoice_status" in tool_payload:
        return UICard(
            type="info",
            title=f"Payment: {tool_payload.get('payment_status')}",
            subtitle=f"Invoice: {tool_payload.get('invoice_status')}",
            items=[tool_payload],
        )
    if isinstance(tool_payload, list):
        if tool_payload and isinstance(tool_payload[0], dict) and "phase" in tool_payload[0] and "url" in tool_payload[0]:
            title = "Work Photos"
            card_type: Literal["services", "booking", "confirmation", "bookings_list", "info"] = "info"
        elif tool_payload and isinstance(tool_payload[0], dict) and "message" in tool_payload[0]:
            title = "Booking Messages"
            card_type = "info"
        elif tool_payload and isinstance(tool_payload[0], dict) and "label" in tool_payload[0] and "address" in tool_payload[0]:
            title = "Saved Addresses"
            card_type = "info"
        else:
            title = "Your Bookings"
            card_type = "bookings_list"
        return UICard(
            type=card_type,
            title=title,
            items=tool_payload[:5],
        )
    return None


async def build_degraded_response(
    *,
    ctx: AgentUserContext,
    public_thread_id: str,
    mode: Literal["text", "voice"],
    intent_info: IntentSentimentResult,
    user_bearer_token: str,
    user_message: str,
) -> AgentResponse:
    """Provide useful MCP-backed data even when the Gemini model is unreachable."""
    prefix = ""
    if intent_info.sentiment == "urgent":
        prefix = f"Hi {ctx.name}, I see this is urgent. "
    elif intent_info.sentiment == "frustrated":
        prefix = f"Hi {ctx.name}, I'm sorry for the trouble. "
    else:
        prefix = f"Hi {ctx.name}, "

    # If MCP is reachable and user wants service search/booking or booking status, fetch real data!
    if ctx.mcp_available and intent_info.intent in {"booking_create", "service_search"}:
        try:
            query = intent_info.detected_category or user_message[:80]
            catalog = await mcp_client.call_tool(
                "plan_booking_context",
                {"query": query, "location": ctx.location_hint},
                user_bearer_token,
            )
            services = (catalog or {}).get("services") or []
            if services:
                top = services[0]
                base_price = float(top.get("base_price") or 0)
                reply = (
                    f"{prefix}the AI model is temporarily unavailable, but I found "
                    f"{top['name']} starting at INR {base_price:.0f}. "
                    "Please select a service card or try again shortly."
                )
                return AgentResponse(
                    thread_id=public_thread_id,
                    status="degraded",
                    mode=mode,
                    reply=reply,
                    spoken_text=format_spoken_text(reply),
                    ui_card=build_ui_card(catalog, None),
                    model=settings.gemini_model,
                    tools_used=["plan_booking_context"],
                    intent=intent_info.intent,
                    sentiment=intent_info.sentiment,
                    fast_path_used=False,
                    agent_role=ctx.role,
                )
        except Exception:
            pass

    if ctx.mcp_available and (intent_info.intent == "booking_status" or (ctx.role == "worker" and intent_info.intent == "job_list")):
        bookings = ctx.recent_bookings
        label = "job(s)" if ctx.role == "worker" else "recent booking(s)"
        card_payload: Any = {"jobs": bookings} if ctx.role == "worker" else bookings
        reply = (
            f"{prefix}the AI model is temporarily unavailable, "
            f"and you currently have {len(bookings)} {label} listed below."
        )
        return AgentResponse(
            thread_id=public_thread_id,
            status="degraded",
            mode=mode,
            reply=reply,
            spoken_text=format_spoken_text(reply),
            ui_card=build_ui_card(card_payload, None),
            model=settings.gemini_model,
            tools_used=["get_my_jobs" if ctx.role == "worker" else "list_my_bookings"],
            intent=intent_info.intent,
            sentiment=intent_info.sentiment,
            fast_path_used=False,
            agent_role=ctx.role,
        )

    reply = (
        f"{prefix}the AI model ({settings.gemini_model}) is temporarily unavailable, "
        "so I could not process that instruction right now. Please check your Gemini API configuration or try again."
    )
    return AgentResponse(
        thread_id=public_thread_id,
        status="degraded",
        mode=mode,
        reply=reply,
        spoken_text=format_spoken_text(reply),
        ui_card=UICard(
            type="info",
            title=f"Welcome, {ctx.name}",
            subtitle=f"Role: {ctx.role} · Recent bookings: {len(ctx.recent_bookings)}",
        ),
        model=settings.gemini_model,
        intent=intent_info.intent,
        sentiment=intent_info.sentiment,
        fast_path_used=False,
        agent_role=ctx.role,
    )
