from fastapi import APIRouter
import httpx

from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import _aware, _booking_data, _check_otp, _event, _get_booking, _issue_invoice, _notify, _notify_agency, _seed, _send_otp_sms, _service_data, _token_response, _user_data

router = APIRouter()


@router.get(f"{settings.api_prefix}/health")
async def health(shallow: bool = False, db: Session = Depends(get_db)):
    try:
        db.execute(select(1))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc

    if shallow:
        return {"status": "ok", "database": "connected", "ai_configured": settings.ai_enabled}

    bow_status: dict = {
        "reachable": False,
        "status_code": None,
        **({} if settings.bow_url else {"error": "BOW_URL is not configured"}),
    }
    if settings.bow_url:
        try:
            async with httpx.AsyncClient(timeout=1.5) as client:
                resp = await client.get(f"{settings.bow_url.rstrip('/')}/health", params={"shallow": "true"})
            bow_status = {
                "reachable": resp.status_code < 500,
                "status_code": resp.status_code,
                "details": resp.json() if resp.content else {},
            }
        except Exception as exc:
            bow_status = {"reachable": False, "status_code": None, "error": type(exc).__name__}

    return {
        "status": "ok",
        "database": "connected",
        "ai_configured": settings.ai_enabled,
        "bow": bow_status,
    }
