from fastapi import APIRouter, File, Form, UploadFile
from app.ai import detect_service_from_image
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


@router.post(f"{settings.api_prefix}/ai/detect-service")
async def ai_detect_service(
    file: UploadFile = File(...),
    hint: str = Form(default=""),
    db: Session = Depends(get_db),
):
    suffix = Path(file.filename or "").suffix.lower()
    expected = ALLOWED_PHOTO_TYPES.get(suffix)
    if not expected or file.content_type != expected[0]:
        raise HTTPException(status_code=415, detail="Upload a JPG, PNG, or WebP photo of the issue")
    content = await file.read(settings.max_upload_bytes + 1)
    if not content or len(content) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="Photos must be 5 MB or smaller")
    if not content.startswith(expected[1]):
        raise HTTPException(status_code=415, detail="Uploaded photo content does not match its file type")
    return detect_service_from_image(db, content, file.filename or "issue.jpg", expected[0], hint[:300])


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


@router.post(f"{settings.api_prefix}/ai/chat")
def ai_chat(payload: AIChatRequest, db: Session = Depends(get_db), user: User | None = Depends(get_optional_user)):
    context = {"name": user.name, "role": user.role} if user else None
    history = [item.model_dump() for item in payload.history]
    if settings.ai_enabled:
        return invoke_support_graph(payload.message, history, context, payload.language)
    return support_reply(db, payload.message, history, context, payload.language)
