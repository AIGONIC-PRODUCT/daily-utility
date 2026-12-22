from fastapi import APIRouter
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import _aware, _booking_data, _check_otp, _event, _get_booking, _issue_invoice, _notify, _notify_agency, _seed, _send_otp_sms, _service_data, _token_response, _user_data

router = APIRouter()

@router.get(f"{settings.api_prefix}/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(select(1))
        return {"status": "ok", "database": "connected", "ai_configured": settings.ai_enabled}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
