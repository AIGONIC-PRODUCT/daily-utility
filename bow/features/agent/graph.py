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

logger = get_logger("graph")

MAX_HISTORY_MESSAGES = 20


def trim_message_window(messages: list[AnyMessage], max_messages: int = MAX_HISTORY_MESSAGES) -> list[AnyMessage]:
    """Keep the most recent message window without splitting ToolMessage pairs."""
    if len(messages) <= max_messages:
        return messages
    start = len(messages) - max_messages
    for idx in range(start, len(messages)):
        if isinstance(messages[idx], HumanMessage):
            # Avoid wiping out all prior context when the only HumanMessage in the tail is the brand-new turn.
            if idx == len(messages) - 1 and start > 0:
                lookback_floor = max(0, len(messages) - (max_messages * 2))
                for prev_idx in range(start - 1, lookback_floor - 1, -1):
                    if isinstance(messages[prev_idx], HumanMessage):
                        return messages[prev_idx:]
            return messages[idx:]
    # If the tail window has no HumanMessage, walk back to the nearest HumanMessage boundary.
    for idx in range(start - 1, -1, -1):
        if isinstance(messages[idx], HumanMessage):
            return messages[idx:]
    return [msg for msg in messages[start:] if not isinstance(msg, ToolMessage)]


class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    system_prompt: str
    pending_action: dict[str, Any] | None
    tools_used: list[str]
    last_tool_payload: Any
    fast_path_reply: str | None


def _summarize_pending_action(tool_name: str, args: dict[str, Any]) -> str:
    if tool_name == "create_booking":
        return (
            f"Create booking for service #{args.get('service_id')} at "
            f"{args.get('address')} scheduled for {args.get('scheduled_at')}"
        )
    if tool_name == "update_booking":
        return f"Update booking {args.get('booking_id')}"
    if tool_name == "cancel_booking":
        return f"Cancel booking {args.get('booking_id')}"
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
    windowed_messages = trim_message_window(state["messages"])
    prompt_messages = [SystemMessage(content=state["system_prompt"]), *windowed_messages]
    set_request_stage("llm.ainvoke")
    started = time.perf_counter()
    logger.debug("LLM ainvoke start (messages=%d, tools=%d)", len(prompt_messages), len(tools))
    ai_message = await bound_llm.ainvoke(prompt_messages)
    tool_calls = getattr(ai_message, "tool_calls", None) or []
    logger.debug(
        "LLM ainvoke done (elapsed_ms=%.2f, tool_calls=%s)",
        (time.perf_counter() - started) * 1000,
        [tc.get("name") for tc in tool_calls],
    )
    return {"messages": [ai_message]}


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
    last = state["messages"][-1]
    tool_calls = getattr(last, "tool_calls", None) or []

    async def _run_one(tc: dict[str, Any]) -> tuple[ToolMessage, str, Any]:
        name = str(tc.get("name", ""))
        call_id = str(tc.get("id") or uuid4())
        args = tc.get("args") or {}
        tool = tools_by_name.get(name)
        if tool is None:
            err = json.dumps({"error": f"Unknown tool '{name}'"})
            logger.warning("Unknown tool requested by LLM: %s", name)
            return ToolMessage(content=err, tool_call_id=call_id, name=name), name, None

        set_request_stage(f"graph.tool:{name}")
        t0 = time.perf_counter()
        logger.debug("Executing MCP tool from graph: %s", name)
        raw_out = await tool.ainvoke(args)
        logger.debug("Graph tool %s finished in %.2fms", name, (time.perf_counter() - t0) * 1000)
        try:
            parsed = json.loads(raw_out) if isinstance(raw_out, str) else raw_out
        except ValueError:
            parsed = raw_out
        return (
            ToolMessage(content=raw_out if isinstance(raw_out, str) else json.dumps(raw_out), tool_call_id=call_id, name=name),
            name,
            parsed,
        )

    results = await asyncio.gather(*[_run_one(tc) for tc in tool_calls])
    tool_messages = [r[0] for r in results]
    new_used = [*state.get("tools_used", []), *[r[1] for r in results]]
    last_payload = results[-1][2] if results else state.get("last_tool_payload")
    return {
        "messages": tool_messages,
        "tools_used": new_used,
        "last_tool_payload": last_payload,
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
