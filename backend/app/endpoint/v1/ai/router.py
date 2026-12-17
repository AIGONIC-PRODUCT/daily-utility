from fastapi import APIRouter
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import _aware, _booking_data, _check_otp, _event, _get_booking, _issue_invoice, _notify, _notify_agency, _seed, _send_otp_sms, _service_data, _token_response, _user_data
from app.support_graph import invoke_support_graph

router = APIRouter()

@router.get(f"{settings.api_prefix}/ai/config")
def ai_config():
    return {"configured": settings.ai_enabled, "model": settings.ai_model or None, "base_url": settings.ai_base_url or None}


@router.post(f"{settings.api_prefix}/ai/search")
def ai_search(payload: AISearchRequest, db: Session = Depends(get_db)):
    return search_services(db, payload.query, payload.limit)


@router.post(f"{settings.api_prefix}/ai/chat")
def ai_chat(payload: AIChatRequest, db: Session = Depends(get_db), user: User | None = Depends(get_optional_user)):
    context = {"name": user.name, "role": user.role} if user else None
    history = [item.model_dump() for item in payload.history]
    if settings.ai_enabled:
        return invoke_support_graph(payload.message, history, context, payload.language)
    return support_reply(db, payload.message, history, context, payload.language)
