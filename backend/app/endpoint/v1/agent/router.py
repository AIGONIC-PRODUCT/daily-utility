import asyncio
import json
from typing import Any
from urllib.parse import urlparse, urlunparse
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect, status
import httpx
import websockets
from websockets.exceptions import ConnectionClosed

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import AUTH_COOKIE_NAME, get_auth_token, get_current_user
from app.core.security import create_backend_to_bow_service_token, create_mcp_token, decode_access_token
from app.db.session import SessionLocal, get_db
from app.models import User
from app.schemas import AgentChatGatewayRequest, AgentConfirmGatewayRequest, ConversationMessageCreate
from app.services import conversation_cache, conversation_memory

router = APIRouter()


def _trace_headers_from_request(request: Request | WebSocket | None) -> dict[str, str]:
    if request is None:
        return {}
    headers: dict[str, str] = {}
    for key in ("x-request-id", "traceparent", "tracestate"):
        val = request.headers.get(key)
        if val:
            headers[key] = val
    if "x-request-id" not in headers:
        headers["x-request-id"] = uuid4().hex[:12]
    return headers


def _build_bow_headers(user: User, user_token: str, trace_headers: dict[str, str] | None = None) -> dict[str, str]:
    headers: dict[str, str] = {
        "Authorization": f"Bearer {user_token}",
        "X-Service-Token": create_backend_to_bow_service_token(),
        "X-MCP-Token": create_mcp_token(
            user.id,
            user.role,
            organization_id=user.organization_id,
            name=user.name,
            is_verified=user.is_verified,
        ),
    }
    if trace_headers:
        for k, v in trace_headers.items():
            if v:
                headers[k] = v
    return headers


async def _proxy_bow_http(
    method: str,
    path: str,
    user: User,
    user_token: str,
    *,
    json_body: dict[str, Any] | None = None,
    trace_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    if not settings.bow_url:
        print(f"[Daily Utility API BOW Proxy] 503 {method} {path}: BOW_URL is not configured", flush=True)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="BOW agent service is not configured (set BOW_URL)",
        )

    headers = _build_bow_headers(user, user_token, trace_headers)
    if settings.bow_vercel_protection_bypass_secret:
        headers["x-vercel-protection-bypass"] = settings.bow_vercel_protection_bypass_secret
    url = f"{settings.bow_url.rstrip('/')}{path}"
    target_host = urlparse(url).netloc or url
    timeout = httpx.Timeout(timeout=settings.bow_request_timeout_seconds, connect=settings.bow_connect_timeout_seconds)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.request(method, url, headers=headers, json=json_body)
    except httpx.HTTPError as exc:
        print(
            f"[Daily Utility API BOW Proxy] 503 {method} {path} target={target_host} error={type(exc).__name__}",
            flush=True,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"BOW agent service is unavailable ({type(exc).__name__})",
        ) from exc

    if not resp.is_success:
        try:
            detail = resp.json().get("detail")
        except ValueError:
            detail = resp.text or "BOW agent request failed"
        if 300 <= resp.status_code < 400:
            detail = "BOW returned a redirect; check BOW_URL and its Vercel protection bypass secret"
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)
        if resp.status_code >= 500:
            print(
                f"[Daily Utility API BOW Proxy] upstream={resp.status_code} {method} {path} target={target_host} detail={detail}",
                flush=True,
            )
        raise HTTPException(status_code=resp.status_code, detail=detail)

    return resp.json()


@router.post(f"{settings.api_prefix}/agent/chat")
async def agent_chat_gateway(
    payload: AgentChatGatewayRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    token: str = Depends(get_auth_token),
):
    session = conversation_memory.get_or_create_session(
        db,
        user,
        payload.thread_id,
        booking_id=payload.booking_id,
        mode=payload.mode,
        language=payload.language,
    )
    context_window = conversation_memory.build_context_window(db, session)

    body = payload.model_dump(exclude_none=True)
    body["thread_id"] = session.thread_id
    body["conversation_id"] = session.id
    body["context_window"] = context_window

    result = await _proxy_bow_http(
        "POST",
        "/agent/chat",
        user,
        token,
        json_body=body,
        trace_headers=_trace_headers_from_request(request),
    )

    reply_text = (result.get("reply") or result.get("response") or result.get("message") or "").strip()
    if result.get("turn_persisted"):
        conversation_cache.invalidate_conversation_cache(user.id, session.thread_id)
    else:
        conversation_memory.append_message(db, session, "user", payload.message)
        if reply_text:
            conversation_memory.append_message(db, session, "assistant", reply_text)

    result.setdefault("thread_id", session.thread_id)
    result["conversation_id"] = session.id
    result["booking_id"] = session.booking_id
    result["conversation_status"] = session.status
    return result


@router.post(f"{settings.api_prefix}/agent/confirm")
async def agent_confirm_gateway(
    payload: AgentConfirmGatewayRequest,
    request: Request,
    user: User = Depends(get_current_user),
    token: str = Depends(get_auth_token),
):
    result = await _proxy_bow_http(
        "POST",
        "/agent/confirm",
        user,
        token,
        json_body=payload.model_dump(exclude_none=True),
        trace_headers=_trace_headers_from_request(request),
    )
    conversation_cache.invalidate_conversation_cache(user.id, payload.thread_id)
    return result


@router.get(f"{settings.api_prefix}/agent/threads/{{thread_id}}")
async def agent_thread_gateway(
    thread_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    token: str = Depends(get_auth_token),
):
    return await _proxy_bow_http(
        "GET",
        f"/agent/threads/{thread_id}",
        user,
        token,
        trace_headers=_trace_headers_from_request(request),
    )


@router.get(f"{settings.api_prefix}/agent/sessions")
def agent_sessions_gateway(
    limit: int = 50,
    status_filter: str = "all",
    booking_id: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return conversation_memory.list_user_sessions(
        db,
        user,
        status_filter=status_filter,
        booking_id=booking_id,
        limit=limit,
    )


@router.get(f"{settings.api_prefix}/agent/sessions/{{thread_id}}/messages")
def agent_session_messages_gateway(
    thread_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return conversation_memory.get_session_messages(db, user, thread_id)


@router.post(f"{settings.api_prefix}/agent/sessions/{{thread_id}}/messages", status_code=201)
def append_agent_session_message(
    thread_id: str,
    payload: ConversationMessageCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    session = conversation_memory.get_or_create_session(
        db,
        user,
        thread_id,
        booking_id=payload.booking_id,
    )
    msg = conversation_memory.append_message(db, session, payload.role, payload.content)
    return {
        "id": msg.id,
        "conversation_id": session.id,
        "thread_id": session.thread_id,
        "booking_id": session.booking_id,
        "status": session.status,
        "seq": msg.seq,
        "role": msg.role,
        "sender_type": "customer" if msg.role == "user" else "chatbot",
        "content": msg.content,
        "created_at": msg.created_at.isoformat() if msg.created_at else None,
    }


@router.get(f"{settings.api_prefix}/agent/metrics")
async def agent_metrics_gateway(
    request: Request,
    scope: str = "self",
    user: User = Depends(get_current_user),
    token: str = Depends(get_auth_token),
):
    safe_scope = "all" if scope == "all" else "self"
    return await _proxy_bow_http(
        "GET",
        f"/agent/metrics?scope={safe_scope}",
        user,
        token,
        trace_headers=_trace_headers_from_request(request),
    )


def _bow_ws_url() -> str:
    parsed = urlparse(settings.bow_url.rstrip("/"))
    scheme = "wss" if parsed.scheme == "https" else "ws"
    base_path = parsed.path.rstrip("/")
    return urlunparse((scheme, parsed.netloc, f"{base_path}/agent/ws", "", "", ""))


def _load_active_user(token: str, db: Session) -> User:
    payload = decode_access_token(token)
    user = db.get(User, payload["sub"])
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account is unavailable")
    db.expunge(user)
    return user


@router.websocket(f"{settings.api_prefix}/ws/agent")
async def agent_websocket_gateway(websocket: WebSocket):
    """Authenticated WebSocket gateway relaying voice/text frames to BOW /agent/ws."""
    await websocket.accept()

    auth_header = websocket.headers.get("authorization")
    resolved_token = (
        auth_header[7:].strip()
        if auth_header and auth_header.lower().startswith("bearer ")
        else ""
    )
    if not resolved_token:
        cookie_token = (websocket.cookies.get(AUTH_COOKIE_NAME) or "").strip()
        if cookie_token and cookie_token.lower() not in {"null", "undefined"}:
            resolved_token = cookie_token
    need_auth_ack = False

    try:
        if not resolved_token:
            raw_text = await websocket.receive_text()
            try:
                first_frame = json.loads(raw_text)
            except ValueError:
                await websocket.send_json({"type": "error", "code": 400, "detail": "Invalid JSON auth frame"})
                await websocket.close(code=1008)
                return
            if not isinstance(first_frame, dict) or first_frame.get("type") != "auth" or not first_frame.get("token"):
                await websocket.send_json({
                    "type": "error",
                    "code": 401,
                    "detail": "Authenticate via Authorization header or first-frame auth message",
                })
                await websocket.close(code=1008)
                return
            resolved_token = str(first_frame["token"]).strip()
            need_auth_ack = True

        try:
            with SessionLocal() as db:
                user = _load_active_user(resolved_token, db)
        except HTTPException as exc:
            await websocket.send_json({"type": "error", "code": exc.status_code, "detail": exc.detail})
            await websocket.close(code=1008)
            return

        if not settings.bow_url or not settings.service_auth_secret:
            await websocket.send_json({"type": "error", "code": 503, "detail": "BOW agent service is not configured"})
            await websocket.close(code=1011)
            return

        bow_headers = _build_bow_headers(user, resolved_token, _trace_headers_from_request(websocket))
        if settings.bow_vercel_protection_bypass_secret:
            bow_headers["x-vercel-protection-bypass"] = settings.bow_vercel_protection_bypass_secret

        try:
            async with websockets.connect(
                _bow_ws_url(),
                additional_headers=bow_headers,
                open_timeout=settings.bow_connect_timeout_seconds,
            ) as upstream:
                if need_auth_ack:
                    await websocket.send_json({"type": "authenticated"})

                async def client_to_bow() -> None:
                    while True:
                        msg = await websocket.receive_text()
                        await upstream.send(msg)

                async def bow_to_client() -> None:
                    async for msg in upstream:
                        if isinstance(msg, bytes):
                            await websocket.send_bytes(msg)
                        else:
                            await websocket.send_text(msg)

                tasks = {
                    asyncio.create_task(client_to_bow()),
                    asyncio.create_task(bow_to_client()),
                }
                done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
                for task in done:
                    exc = task.exception()
                    if exc and not isinstance(exc, (WebSocketDisconnect, ConnectionClosed)):
                        raise exc
        except WebSocketDisconnect:
            return
        except ConnectionClosed:
            try:
                await websocket.close(code=1000)
            except Exception:
                pass
        except Exception as exc:
            try:
                await websocket.send_json({
                    "type": "error",
                    "code": 503,
                    "detail": f"BOW agent service is unavailable ({type(exc).__name__})",
                })
                await websocket.close(code=1011)
            except Exception:
                pass
    except WebSocketDisconnect:
        return
