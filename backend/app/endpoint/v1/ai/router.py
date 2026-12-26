from uuid import uuid4
from fastapi import APIRouter, Request
from app.ai import _catalog, _service_dict, support_reply
from app.core.dependencies import get_optional_auth_token
from app.endpoint.v1.agent.router import try_proxy_bow_chat
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import _score_matching_workers
from app.schemas import AIPriceEstimateRequest
from app.support_graph import invoke_support_graph

router = APIRouter()


@router.get(f"{settings.api_prefix}/ai/config")
def ai_config():
    return {"configured": settings.ai_enabled, "model": settings.ai_model or None, "base_url": settings.ai_base_url or None}


@router.post(f"{settings.api_prefix}/ai/search")
def ai_search(payload: AISearchRequest, db: Session = Depends(get_db)):
    return search_services(db, payload.query, payload.limit)


@router.post(f"{settings.api_prefix}/ai/price-estimate")
def ai_price_estimate(payload: AIPriceEstimateRequest, db: Session = Depends(get_db)):
    service = db.get(Service, payload.service_id)
    if not service or not service.active:
        raise HTTPException(status_code=404, detail="Service not found")
    base = 0.0 if service.is_free else float(service.base_price) * payload.items_count
    discount = round(base * (service.discount_percent / 100.0), 2) if service.discount_percent else 0.0
    estimated_min = max(0.0, round(base - discount, 2))
    estimated_max = round(estimated_min * 1.25, 2) if estimated_min > 0 else 0.0
    return {
        "service_id": service.id,
        "service_name": service.name,
        "estimated_min": estimated_min,
        "estimated_max": estimated_max,
        "discount_applied": discount,
        "currency": "INR",
        "note": "Upfront base estimate. Any additional material or labour charges require your approval first.",
    }


@router.get(f"{settings.api_prefix}/ai/recommend-workers")
def ai_recommend_workers(
    service_id: int,
    latitude: float | None = None,
    longitude: float | None = None,
    db: Session = Depends(get_db),
):
    service = db.get(Service, service_id)
    if not service or not service.active:
        raise HTTPException(status_code=404, detail="Service not found")
    ranked = _score_matching_workers(db, service, latitude=latitude, longitude=longitude)
    return [
        {
            "id": worker.id,
            "name": worker.name,
            "category": profile.category,
            "experience_years": profile.experience_years,
            "location": profile.location,
            "rating": round(rating or 4.5, 1),
            "distance_km": round(distance_km, 2) if distance_km is not None else None,
            "eta_minutes": max(10, int(round((distance_km / 22.0) * 60))) if distance_km is not None else 25,
            "is_available": profile.is_available,
        }
        for _score, worker, profile, distance_km, rating in ranked[:6]
    ]


def _user_chat_context(db: Session, user: User | None) -> dict | None:
    if not user:
        return None
    stmt = select(Booking).order_by(Booking.created_at.desc()).limit(10)
    if user.role == "customer":
        stmt = stmt.where(Booking.customer_id == user.id)
    elif user.role == "worker":
        stmt = stmt.where(Booking.worker_id == user.id)
    else:
        return {"id": user.id, "name": user.name, "role": user.role, "bookings": []}

    rows = list(db.scalars(stmt).all())
    bookings_ctx = []
    for booking in rows:
        service = db.get(Service, booking.service_id)
        worker = db.get(User, booking.worker_id) if booking.worker_id else None
        invoice = db.scalar(select(Invoice).where(Invoice.booking_id == booking.id))
        bookings_ctx.append({
            "id": booking.id,
            "code": booking.code,
            "status": booking.status,
            "booking_type": booking.booking_type,
            "service_name": service.name if service else "Home service",
            "scheduled_at": booking.scheduled_at.isoformat() if booking.scheduled_at else None,
            "worker_name": worker.name if worker else None,
            "invoice": {
                "invoice_number": invoice.invoice_number,
                "total_amount": float(invoice.total_amount),
                "payment_status": invoice.payment_status,
                "payment_method": invoice.payment_method,
            } if invoice else None,
        })
    return {"id": user.id, "name": user.name, "role": user.role, "bookings": bookings_ctx}


@router.post(f"{settings.api_prefix}/ai/chat")
async def ai_chat(
    payload: AIChatRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
    token: str | None = Depends(get_optional_auth_token),
):
    if user and token:
        trace_headers = {
            k: request.headers.get(k, "")
            for k in ("x-request-id", "traceparent", "tracestate")
            if request.headers.get(k)
        }
        if "x-request-id" not in trace_headers:
            trace_headers["x-request-id"] = uuid4().hex[:12]
        bow_payload: dict = {
            "message": payload.message,
            "mode": payload.mode,
            "language": payload.language,
        }
        if payload.thread_id:
            bow_payload["thread_id"] = payload.thread_id
        if payload.location:
            bow_payload["location"] = payload.location
        bow_res = await try_proxy_bow_chat(bow_payload, user, token, trace_headers)
        if bow_res is not None:
            return {
                **bow_res,
                "ai_used": bow_res.get("status") != "degraded",
                "workflow": "bow_agent",
            }
        print(
            "[Daily Utility API AI Fallback] Authenticated /api/ai/chat fell back to local support handler because BOW is unavailable or unconfigured",
            flush=True,
        )

    context = _user_chat_context(db, user)
    history = [item.model_dump() for item in payload.history]
    if settings.ai_enabled:
        enriched = {
            **(context or {}),
            "service_catalog": [_service_dict(item) for item in _catalog(db)],
        }
        try:
            return invoke_support_graph(payload.message, history, enriched, payload.language)
        except Exception:
            fallback = support_reply(db, payload.message, history, context, payload.language)
            fallback["ai_used"] = False
            fallback["reply"] = f"The AI assistant is temporarily unavailable right now. {fallback.get('reply', '')}".strip()
            return fallback
    return support_reply(db, payload.message, history, context, payload.language)
