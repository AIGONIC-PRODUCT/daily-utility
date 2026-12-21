import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status

from config.logging_setup import get_logger, set_request_stage
from features.agent.context import AgentUserContext

logger = get_logger("agent.routes")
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
        set_request_stage("ws.process_turn")
        logger.debug("WS /agent/ws processing frame keys=%s", sorted(raw_payload.keys()))
        await safe_send({"type": "status", "message": "Processing your request..."})
        try:
            if "action_id" in raw_payload and "decision" in raw_payload:
                req = AgentConfirmRequest.model_validate(raw_payload)
                res = await agent.handle_confirmation(req, token)
            else:
                req = AgentChatRequest.model_validate(raw_payload)
                res = await agent.handle_message(req, token)
            await safe_send({"type": "response", "data": res.model_dump(mode="json")})
            logger.debug("WS /agent/ws response sent status=%s", res.status)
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
                    try:
                        await mcp_client.fetch_user_profile(candidate)
                    except MCPAuthError as exc:
                        await safe_send({"type": "error", "code": 401, "detail": str(exc)})
                        await websocket.close(code=1008)
                        return
                    except MCPUnavailableError as exc:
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
