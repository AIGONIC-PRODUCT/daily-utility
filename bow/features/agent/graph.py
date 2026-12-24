import asyncio
import json
import time
from typing import Annotated, Any, TypedDict
from uuid import uuid4

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from config.logging_setup import get_logger, set_request_stage
from features.agent.context import MUTATING_BOOKING_TOOLS
from features.agent.optimizer import (
    AgentCacheSuite,
    apply_token_budget,
    estimate_tokens,
    prune_tool_payload_for_llm,
)

logger = get_logger("graph")

MAX_HISTORY_MESSAGES = 20
_READONLY_CACHEABLE_TOOLS = frozenset({
    "plan_booking_context",
    "find_services_and_professionals",
    "get_user_addresses",
    "list_my_bookings",
    "get_booking_details",
    "get_booking_status",
    "get_my_jobs",
    "get_worker_location",
    "get_work_photos",
    "get_earnings_summary",
    "get_payment_status",
    "get_invoice",
    "get_booking_messages",
})


def trim_message_window(messages: list[AnyMessage], max_messages: int = MAX_HISTORY_MESSAGES) -> list[AnyMessage]:
    """Keep the most recent budgeted message window without splitting ToolMessage pairs."""
    return apply_token_budget(messages, system_prompt="", max_messages=max_messages).messages


class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    system_prompt: str
    pending_action: dict[str, Any] | None
    tools_used: list[str]
    last_tool_payload: Any
    fast_path_reply: str | None
    tool_cache_hits: int
    budget_stats: dict[str, Any] | None
    iterations: int


def _summarize_pending_action(tool_name: str, args: dict[str, Any]) -> str:
    if tool_name == "create_booking":
        return (
            f"Create booking for service #{args.get('service_id')} at "
            f"{args.get('address')} scheduled for {args.get('scheduled_at')}"
        )
    if tool_name == "update_booking":
        changes = ", ".join(
            f"{k}={args[k]}"
            for k in ("scheduled_at", "address", "instructions")
            if args.get(k) is not None
        )
        return f"Update booking {args.get('booking_id')}" + (f" ({changes})" if changes else "")
    if tool_name == "cancel_booking":
        reason = str(args.get("reason") or "").strip()
        return f"Cancel booking {args.get('booking_id')}" + (f" (reason: {reason})" if reason else "")
    if tool_name == "reschedule_booking":
        return f"Reschedule booking {args.get('booking_id')} to {args.get('scheduled_at')}"
    if tool_name == "decide_additional_charge":
        return f"Mark additional charge {args.get('charge_id')} as {args.get('decision')}"
    if tool_name == "accept_job":
        return f"Accept job {args.get('booking_id')}"
    if tool_name == "reject_job":
        return f"Decline job {args.get('booking_id')}"
    return f"Execute {tool_name}"


def route_entry(state: AgentState) -> str:
    if state.get("fast_path_reply"):
        return "fast_path"
    return "agent"


async def fast_path_node(state: AgentState) -> dict[str, Any]:
    reply = state.get("fast_path_reply") or "How can I help you today?"
    return {
        "messages": [AIMessage(content=reply)],
        "fast_path_reply": None,
    }


async def agent_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    cfg = config.get("configurable", {})
    llm = cfg["llm"]
    tools = cfg.get("tools", [])
    bound_llm = llm.bind_tools(tools) if tools else llm
    budgeted = apply_token_budget(state["messages"], system_prompt=state["system_prompt"])
    prompt_messages = [SystemMessage(content=state["system_prompt"]), *budgeted.messages]
    est_prompt_tokens = estimate_tokens(state["system_prompt"]) + budgeted.estimated_history_tokens
    set_request_stage("llm.ainvoke")
    started = time.perf_counter()
    logger.debug(
        "LLM ainvoke start (messages=%d, tools=%d, est_prompt_tokens=%d, dropped=%d, pruned=%d)",
        len(prompt_messages),
        len(tools),
        est_prompt_tokens,
        budgeted.dropped_count,
        budgeted.pruned_messages_count,
    )
    ai_message = await bound_llm.ainvoke(prompt_messages)
    tool_calls = getattr(ai_message, "tool_calls", None) or []
    logger.debug(
        "LLM ainvoke done (elapsed_ms=%.2f, tool_calls=%s)",
        (time.perf_counter() - started) * 1000,
        [tc.get("name") for tc in tool_calls],
    )
    return {
        "messages": [ai_message],
        "iterations": int(state.get("iterations") or 0) + 1,
        "budget_stats": {
            "estimated_prompt_tokens": est_prompt_tokens,
            "window_messages": len(budgeted.messages),
            "dropped_messages": budgeted.dropped_count,
            "pruned_tool_messages": budgeted.pruned_messages_count,
        },
    }


def route_after_agent(state: AgentState) -> str:
    last = state["messages"][-1]
    tool_calls = getattr(last, "tool_calls", None) or []
    if not tool_calls:
        return END
    if any(tc.get("name") in MUTATING_BOOKING_TOOLS for tc in tool_calls):
        return "confirmation_gate"
    return "execute_tools"


async def execute_tools_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    cfg = config.get("configurable", {})
    tools_by_name = {t.name: t for t in cfg.get("tools", [])}
    cache_suite: AgentCacheSuite | None = cfg.get("cache_suite")
    user_id = str(cfg.get("user_id") or "")
    org_id = cfg.get("organization_id")
    last = state["messages"][-1]
    tool_calls = getattr(last, "tool_calls", None) or []
    in_turn_dedup: dict[str, Any] = {}

    async def _run_one(tc: dict[str, Any]) -> tuple[ToolMessage, str, Any, int]:
        name = str(tc.get("name", ""))
        call_id = str(tc.get("id") or uuid4())
        args = tc.get("args") or {}
        tool = tools_by_name.get(name)
        if tool is None:
            err = json.dumps({"error": f"Unknown tool '{name}'"})
            logger.warning("Unknown tool requested by LLM: %s", name)
            return ToolMessage(content=err, tool_call_id=call_id, name=name), name, None, 0

        dedup_key = f"{name}:{json.dumps(args, sort_keys=True, default=str)}"
        cache_hit = 0
        raw_out: Any = None
        parsed: Any = None

        if name in _READONLY_CACHEABLE_TOOLS:
            if dedup_key in in_turn_dedup:
                parsed = in_turn_dedup[dedup_key]
                cache_hit = 1
            elif cache_suite is not None and user_id:
                hit, cached_val = cache_suite.get_tool_result(user_id, org_id, name, args)
                if hit:
                    parsed = cached_val
                    cache_hit = 1

        if cache_hit == 0:
            set_request_stage(f"graph.tool:{name}")
            t0 = time.perf_counter()
            logger.debug("Executing MCP tool from graph: %s", name)
            raw_out = await tool.ainvoke(args)
            logger.debug("Graph tool %s finished in %.2fms", name, (time.perf_counter() - t0) * 1000)
            try:
                parsed = json.loads(raw_out) if isinstance(raw_out, str) else raw_out
            except ValueError:
                parsed = raw_out
            if name in _READONLY_CACHEABLE_TOOLS and not (isinstance(parsed, dict) and parsed.get("error")):
                in_turn_dedup[dedup_key] = parsed
                if cache_suite is not None and user_id:
                    cache_suite.set_tool_result(user_id, org_id, name, args, parsed)
            elif name not in _READONLY_CACHEABLE_TOOLS and not (isinstance(parsed, dict) and parsed.get("error")):
                if cache_suite is not None and user_id:
                    cache_suite.invalidate_user_tools(user_id)

        compact_json, chars_saved = prune_tool_payload_for_llm(name, parsed)
        if chars_saved > 0:
            logger.debug("Pruned %d chars from tool %s output for LLM context", chars_saved, name)
        return (
            ToolMessage(content=compact_json, tool_call_id=call_id, name=name),
            name,
            parsed,
            cache_hit,
        )

    results = await asyncio.gather(*[_run_one(tc) for tc in tool_calls])
    tool_messages = [r[0] for r in results]
    new_used = [*state.get("tools_used", []), *[r[1] for r in results]]
    last_payload = results[-1][2] if results else state.get("last_tool_payload")
    cache_hits = int(state.get("tool_cache_hits") or 0) + sum(r[3] for r in results)
    return {
        "messages": tool_messages,
        "tools_used": new_used,
        "last_tool_payload": last_payload,
        "tool_cache_hits": cache_hits,
    }


async def confirmation_gate_node(state: AgentState) -> dict[str, Any]:
    last = state["messages"][-1]
    tool_calls = getattr(last, "tool_calls", None) or []
    mutating_call = next(
        (tc for tc in tool_calls if tc.get("name") in MUTATING_BOOKING_TOOLS),
        tool_calls[0],
    )
    tool_name = str(mutating_call.get("name", ""))
    args = dict(mutating_call.get("args") or {})
    action_id = f"act-{uuid4().hex[:12]}"
    summary = _summarize_pending_action(tool_name, args)

    mutating_call_id = mutating_call.get("id")
    gate_messages = []
    for tc in tool_calls:
        tc_id = str(tc.get("id") or uuid4())
        tc_name = str(tc.get("name") or tool_name)
        if tc.get("id") == mutating_call_id and tc_name == tool_name:
            payload = {"status": "awaiting_user_confirmation", "action_id": action_id, "summary": summary}
        else:
            payload = {"status": "deferred_pending_confirmation", "action_id": action_id}
        gate_messages.append(
            ToolMessage(
                content=json.dumps(payload),
                tool_call_id=tc_id,
                name=tc_name,
            )
        )
    prompt_text = f"Please confirm before I proceed: {summary}."
    gate_messages.append(AIMessage(content=prompt_text))

    return {
        "messages": gate_messages,
        "pending_action": {
            "action_id": action_id,
            "tool_name": tool_name,
            "summary": summary,
            "arguments": args,
        },
    }


def build_agent_graph(checkpointer: BaseCheckpointSaver | None = None):
    """Compile the stateful LangGraph workflow with PostgreSQL or InMemory checkpointing."""
    graph = StateGraph(AgentState)
    graph.add_node("fast_path", fast_path_node)
    graph.add_node("agent", agent_node)
    graph.add_node("execute_tools", execute_tools_node)
    graph.add_node("confirmation_gate", confirmation_gate_node)

    graph.add_conditional_edges(
        START,
        route_entry,
        {
            "fast_path": "fast_path",
            "agent": "agent",
        },
    )
    graph.add_edge("fast_path", END)
    graph.add_conditional_edges(
        "agent",
        route_after_agent,
        {
            "execute_tools": "execute_tools",
            "confirmation_gate": "confirmation_gate",
            END: END,
        },
    )
    graph.add_edge("execute_tools", "agent")
    graph.add_edge("confirmation_gate", END)

    return graph.compile(checkpointer=checkpointer or InMemorySaver())
