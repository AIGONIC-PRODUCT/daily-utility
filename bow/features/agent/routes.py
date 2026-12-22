from typing import Any

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status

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
    try:
        while True:
            raw_payload = await websocket.receive_json()
            if not resolved_token:
                if raw_payload.get("type") == "auth" and raw_payload.get("token"):
                    resolved_token = str(raw_payload["token"]).strip()
                    await websocket.send_json({"type": "authenticated"})
                    continue
                await websocket.send_json({"type": "error", "code": 401, "detail": "Authenticate via Authorization header or first-frame auth message"})
                await websocket.close(code=1008)
                return

            frame_type = raw_payload.get("type")
            if frame_type == "ping":
                await websocket.send_json({"type": "pong"})
                continue
            if frame_type == "barge_in":
                await websocket.send_json({"type": "barge_in_ack"})
                continue

            await websocket.send_json({"type": "status", "message": "Processing your request..."})
            try:
                if "action_id" in raw_payload and "decision" in raw_payload:
                    req = AgentConfirmRequest.model_validate(raw_payload)
                    res = await agent.handle_confirmation(req, resolved_token)
                else:
                    req = AgentChatRequest.model_validate(raw_payload)
                    res = await agent.handle_message(req, resolved_token)
                await websocket.send_json({"type": "response", "data": res.model_dump(mode="json")})
            except MCPAuthError as exc:
                await websocket.send_json({"type": "error", "code": 401, "detail": str(exc)})
                await websocket.close(code=1008)
                return
            except (MCPToolCallError, ValueError) as exc:
                await websocket.send_json({"type": "error", "code": 400, "detail": str(exc)})
            except MCPUnavailableError as exc:
                await websocket.send_json({"type": "error", "code": 503, "detail": str(exc)})
    except WebSocketDisconnect:
        return
