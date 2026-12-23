import asyncio
import json
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status

from config.logging_setup import (
    bind_turn_context,
    get_logger,
    get_request_id,
    reset_turn_context,
    run_stall_watchdog,
    set_request_stage,
)
from config.settings import settings
from features.agent.context import AgentUserContext
from features.agent.dependencies import (
    get_agent_context,
    get_agent_service,
    get_authenticated_token,
)
from features.agent.schemas import (
    AgentChatRequest,
    AgentConfirmRequest,
    AgentResponse,
)
from features.agent.service import AgentService
from features.mcp_bridge import (
    MCPAuthError,
    MCPToolCallError,
    MCPUnavailableError,
    mcp_client,
)

router = APIRouter(prefix="/agent", tags=["agent"])
logger = get_logger("agent.routes")


@router.post("/chat", response_model=AgentResponse)
async def agent_chat(
    payload: AgentChatRequest,
    token: str = Depends(get_authenticated_token),
    agent: AgentService = Depends(get_agent_service),
) -> AgentResponse:
    """Handle a text or voice message through the Gemini/LangGraph agent."""
    try:
        return await agent.handle_message(payload, token)
    except MCPAuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    except MCPToolCallError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except MCPUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc


@router.post("/confirm", response_model=AgentResponse)
async def agent_confirm(
    payload: AgentConfirmRequest,
    token: str = Depends(get_authenticated_token),
    agent: AgentService = Depends(get_agent_service),
) -> AgentResponse:
    """Approve or reject a pending mutating action (create/update/cancel booking)."""
    try:
        return await agent.handle_confirmation(payload, token)
    except MCPAuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    except MCPToolCallError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except MCPUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc


@router.get("/threads/{thread_id}")
async def agent_thread_status(
    thread_id: str,
    ctx: AgentUserContext = Depends(get_agent_context),
    agent: AgentService = Depends(get_agent_service),
) -> dict[str, Any]:
    """Inspect thread state and any pending confirmation for the signed-in user."""
    return await agent.get_thread_state(ctx.user_id, thread_id)


@router.get("/sessions")
async def list_conversation_sessions(
    limit: int = 20,
    ctx: AgentUserContext = Depends(get_agent_context),
    agent: AgentService = Depends(get_agent_service),
) -> dict[str, Any]:
    """List persisted conversation sessions with token and cost summaries."""
    sessions = await agent.list_user_sessions(ctx.user_id, limit=limit)
    return {"sessions": sessions}


@router.get("/sessions/{thread_id}/messages")
async def get_conversation_messages(
    thread_id: str,
    ctx: AgentUserContext = Depends(get_agent_context),
    agent: AgentService = Depends(get_agent_service),
) -> dict[str, Any]:
    """Retrieve persisted conversation messages, rolling summary, and per-turn metadata."""
    data = await agent.get_session_history(ctx.user_id, thread_id)
    if data is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation session not found")
    return data


@router.get("/metrics")
async def get_agent_metrics(
    scope: str = "self",
    ctx: AgentUserContext = Depends(get_agent_context),
    agent: AgentService = Depends(get_agent_service),
) -> dict[str, Any]:
    """Return aggregated token budget, cost, iteration, and task success rate metrics."""
    user_filter = None if (scope == "all" and ctx.role in {"agency", "admin"}) else ctx.user_id
    return await agent.get_usage_metrics(user_id=user_filter)


@router.websocket("/ws")
async def agent_websocket(
    websocket: WebSocket,
    agent: AgentService = Depends(get_agent_service),
) -> None:
    """Real-time WebSocket endpoint for Android voice and text agent interactions."""
    auth_header = websocket.headers.get("authorization")
    resolved_token = (
        auth_header[7:].strip()
        if auth_header and auth_header.lower().startswith("bearer ")
        else ""
    )

    await websocket.accept()
    send_lock = asyncio.Lock()
    active_task: asyncio.Task[None] | None = None
    ws_req_id = get_request_id()

    async def safe_send(payload: dict[str, Any]) -> None:
        async with send_lock:
            await websocket.send_json(payload)

    async def cancel_active_turn() -> None:
        nonlocal active_task
        if active_task is not None and not active_task.done():
            active_task.cancel()
            try:
                await active_task
            except asyncio.CancelledError:
                pass
        active_task = None

    if resolved_token:
        set_request_stage("ws.auth_header")
        try:
            await mcp_client.fetch_user_profile(resolved_token)
            logger.debug("WS /agent/ws authenticated via Authorization header")
        except MCPAuthError as exc:
            logger.warning("WS /agent/ws header auth rejected: %s", exc)
            await safe_send({"type": "error", "code": 401, "detail": str(exc)})
            await websocket.close(code=1008)
            return
        except MCPUnavailableError as exc:
            logger.error("WS /agent/ws header auth backend unavailable: %s", exc)
            await safe_send({"type": "error", "code": 503, "detail": str(exc)})
            await websocket.close(code=1011)
            return

    async def process_turn(raw_payload: dict[str, Any], token: str) -> None:
        turn_tok, turn_state = bind_turn_context(
            None if ws_req_id == "-" else ws_req_id,
            stage="ws.process_turn",
        )
        started = time.perf_counter()
        watchdog = (
            asyncio.create_task(
                run_stall_watchdog(
                    logger,
                    "WS /agent/ws turn",
                    started,
                    turn_state,
                    settings.stall_warn_seconds,
                )
            )
            if settings.stall_warn_seconds > 0
            else None
        )
        try:
            logger.debug("WS /agent/ws processing frame keys=%s", sorted(raw_payload.keys()))
            await safe_send({"type": "status", "message": "Processing your request..."})
            if "action_id" in raw_payload and "decision" in raw_payload:
                req = AgentConfirmRequest.model_validate(raw_payload)
                res = await agent.handle_confirmation(req, token)
            else:
                req = AgentChatRequest.model_validate(raw_payload)
                res = await agent.handle_message(req, token)
            await safe_send({"type": "response", "data": res.model_dump(mode="json")})
            logger.debug(
                "WS /agent/ws response sent status=%s elapsed_ms=%.2f",
                res.status,
                (time.perf_counter() - started) * 1000,
            )
        except asyncio.CancelledError:
            logger.info("WS /agent/ws active turn cancelled (barge_in or disconnect)")
            raise
        except MCPAuthError as exc:
            logger.warning("WS /agent/ws auth failed during turn: %s", exc)
            await safe_send({"type": "error", "code": 401, "detail": str(exc)})
            await websocket.close(code=1008)
        except (MCPToolCallError, ValueError) as exc:
            logger.warning("WS /agent/ws client/tool error: %s", exc)
            await safe_send({"type": "error", "code": 400, "detail": str(exc)})
        except MCPUnavailableError as exc:
            logger.error("WS /agent/ws downstream unavailable: %s", exc)
            await safe_send({"type": "error", "code": 503, "detail": str(exc)})
        except Exception as exc:
            logger.exception("WS /agent/ws unexpected turn error: %s", exc)
            await safe_send({"type": "error", "code": 500, "detail": "An unexpected agent error occurred"})
        finally:
            if watchdog is not None:
                watchdog.cancel()
                try:
                    await watchdog
                except asyncio.CancelledError:
                    pass
            reset_turn_context(turn_tok)

    try:
        while True:
            raw_text = await websocket.receive_text()
            try:
                raw_payload = json.loads(raw_text)
            except ValueError:
                await safe_send({"type": "error", "code": 400, "detail": "Invalid JSON payload"})
                continue
            if not isinstance(raw_payload, dict):
                await safe_send({"type": "error", "code": 400, "detail": "Payload must be a JSON object"})
                continue

            if not resolved_token:
                if raw_payload.get("type") == "auth" and raw_payload.get("token"):
                    candidate = str(raw_payload["token"]).strip()
                    set_request_stage("ws.auth_frame")
                    try:
                        await mcp_client.fetch_user_profile(candidate)
                    except MCPAuthError as exc:
                        logger.warning("WS /agent/ws frame auth rejected: %s", exc)
                        await safe_send({"type": "error", "code": 401, "detail": str(exc)})
                        await websocket.close(code=1008)
                        return
                    except MCPUnavailableError as exc:
                        logger.error("WS /agent/ws frame auth backend unavailable: %s", exc)
                        await safe_send({"type": "error", "code": 503, "detail": str(exc)})
                        await websocket.close(code=1011)
                        return
                    resolved_token = candidate
                    await safe_send({"type": "authenticated"})
                    continue
                await safe_send({"type": "error", "code": 401, "detail": "Authenticate via Authorization header or first-frame auth message"})
                await websocket.close(code=1008)
                return

            frame_type = raw_payload.get("type")
            if frame_type == "ping":
                await safe_send({"type": "pong"})
                continue
            if frame_type == "barge_in":
                await cancel_active_turn()
                await safe_send({"type": "barge_in_ack"})
                continue

            await cancel_active_turn()
            active_task = asyncio.create_task(process_turn(raw_payload, resolved_token))
    except WebSocketDisconnect:
        return
    finally:
        await cancel_active_turn()
