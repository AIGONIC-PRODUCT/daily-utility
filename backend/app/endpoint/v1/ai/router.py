from fastapi import APIRouter, Depends, Request
from app.core.dependencies import optional_oauth2_scheme
from app.endpoint.v1.agent.router import try_proxy_bow_chat
from app.endpoint.v1.shared import *
from app.support_graph import invoke_support_graph

router = APIRouter()


@router.get(f"{settings.api_prefix}/ai/config")
def ai_config():
    return {"configured": settings.ai_enabled, "model": settings.ai_model or None, "base_url": settings.ai_base_url or None}


@router.post(f"{settings.api_prefix}/ai/search")
def ai_search(payload: AISearchRequest, db: Session = Depends(get_db)):
    return search_services(db, payload.query, payload.limit)


@router.post(f"{settings.api_prefix}/ai/chat")
async def ai_chat(
    payload: AIChatRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
    token: str | None = Depends(optional_oauth2_scheme),
):
    if user and token:
        trace_headers = {
            k: request.headers.get(k, "")
            for k in ("traceparent", "tracestate")
            if request.headers.get(k)
        }
        bow_payload: dict = {
            "message": payload.message,
            "mode": payload.mode,
            "language": payload.language,
        }
        if payload.thread_id:
            bow_payload["thread_id"] = payload.thread_id
        bow_res = await try_proxy_bow_chat(bow_payload, user, token, trace_headers)
        if bow_res is not None:
            return {
                **bow_res,
                "ai_used": bow_res.get("status") != "degraded",
                "workflow": "bow_agent",
            }

    context = {"name": user.name, "role": user.role} if user else None
    history = [item.model_dump() for item in payload.history]
    if settings.ai_enabled:
        return invoke_support_graph(payload.message, history, context, payload.language)
    return support_reply(db, payload.message, history, context, payload.language)
