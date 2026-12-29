import time

from fastapi import APIRouter
import httpx

from app.db.session import get_db_pool_status
from app.endpoint.v1.shared import *
from app.endpoint.v1.shared import _aware, _booking_data, _check_otp, _event, _get_booking, _issue_invoice, _notify, _notify_agency, _seed, _send_otp_sms, _service_data, _token_response, _user_data
from app.jobs.queue import get_queue_status
from app.services.redis_cache import check_redis_health
from app.services.storage import get_storage_status

router = APIRouter()


@router.get(f"{settings.api_prefix}/health")
async def health(shallow: bool = False, db: Session = Depends(get_db)):
    started = time.perf_counter()
    try:
        db.execute(select(1))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    db_latency_ms = round((time.perf_counter() - started) * 1000.0, 2)

    if shallow:
        return {"status": "ok", "database": "connected"}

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
        "db_latency_ms": db_latency_ms,
        "db_pool": get_db_pool_status(),
        "redis": check_redis_health(),
        "jobs": get_queue_status(),
        "storage": get_storage_status(),
        "bow": bow_status,
    }
