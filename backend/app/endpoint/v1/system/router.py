import time

from fastapi import APIRouter
import httpx

from app.db.session import get_db_pool_status
from app.endpoint.v1.shared import *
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
        "configured": bool(settings.bow_url),
        "reachable": False,
        "status_code": None,
        **({} if settings.bow_url else {"error": "BOW_URL is not configured"}),
    }
    if settings.bow_url:
        try:
            headers = {}
            if settings.bow_vercel_protection_bypass_secret:
                headers["x-vercel-protection-bypass"] = settings.bow_vercel_protection_bypass_secret
            async with httpx.AsyncClient(timeout=3.5) as client:
                resp = await client.get(
                    f"{settings.bow_url.rstrip('/')}/health",
                    params={"shallow": "true"},
                    headers=headers,
                )
            if not resp.is_success:
                error = f"HTTP {resp.status_code}"
                if 300 <= resp.status_code < 400:
                    error += " redirect; check deployment access protection and BOW_URL"
                bow_status = {"configured": True, "reachable": False, "status_code": resp.status_code, "error": error}
            elif "application/json" not in resp.headers.get("content-type", "").lower():
                bow_status = {
                    "configured": True,
                    "reachable": False,
                    "status_code": resp.status_code,
                    "error": "BOW health endpoint returned non-JSON content",
                }
            else:
                bow_status = {
                    "configured": True,
                    "reachable": True,
                    "status_code": resp.status_code,
                    "details": resp.json(),
                }
        except Exception as exc:
            bow_status = {"configured": True, "reachable": False, "status_code": None, "error": type(exc).__name__}

    overall_ok = (not settings.bow_url) or bow_status["reachable"]
    return {
        "status": "ok" if overall_ok else "degraded",
        "database": "connected",
        "db_latency_ms": db_latency_ms,
        "db_pool": get_db_pool_status(),
        "redis": check_redis_health(),
        "jobs": get_queue_status(),
        "storage": get_storage_status(),
        "bow": bow_status,
    }
