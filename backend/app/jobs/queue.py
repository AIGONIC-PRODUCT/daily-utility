"""Safe ARQ enqueue helpers, dead-letter recording, and queue health metrics."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Any

from app.core.config import settings
from app.services import redis_cache

DEAD_LETTER_KEY = "du:jobs:dead_letter"
DEAD_LETTER_MAX_ITEMS = 500
ARQ_QUEUE_KEY = "arq:queue"


def _parse_redis_settings():
    from arq.connections import RedisSettings

    url = (settings.redis_url or "").strip()
    if not url:
        return None
    return RedisSettings.from_dsn(url)


async def enqueue_job(
    func_name: str,
    *args: Any,
    job_id: str | None = None,
    defer_by: timedelta | None = None,
    **kwargs: Any,
) -> str | None:
    """Enqueue an idempotent background job onto Redis/ARQ.

    Returns the job ID on success, or None if Redis/ARQ is disabled/unreachable.
    Never raises on cache/queue unavailability so callers stay resilient.
    """
    if not settings.redis_enabled or not (settings.redis_url or "").strip():
        return None
    try:
        from arq import create_pool

        rs = _parse_redis_settings()
        if rs is None:
            return None
        pool = await create_pool(rs)
        try:
            job = await pool.enqueue_job(
                func_name,
                *args,
                _job_id=job_id,
                _defer_by=defer_by,
                **kwargs,
            )
            return job.job_id if job is not None else job_id
        finally:
            await pool.aclose()
    except Exception:
        return None


def record_dead_letter(job_name: str, job_id: str | None, error_type: str) -> None:
    """Append PII-free failure metadata to a capped Redis dead-letter list."""
    client = redis_cache.get_redis_client()
    if client is None:
        return
    entry = json.dumps(
        {
            "job_name": job_name,
            "job_id": job_id or "",
            "error_type": error_type,
            "failed_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    try:
        pipe = client.pipeline()
        pipe.lpush(DEAD_LETTER_KEY, entry)
        pipe.ltrim(DEAD_LETTER_KEY, 0, DEAD_LETTER_MAX_ITEMS - 1)
        pipe.execute()
    except Exception:
        return


def get_queue_status() -> dict[str, Any]:
    """Return safe, credential-free ARQ queue and dead-letter counters."""
    enabled = bool(settings.redis_enabled and (settings.redis_url or "").strip())
    if not enabled:
        return {"enabled": False, "queued_jobs": 0, "dead_letter_count": 0}
    client = redis_cache.get_redis_client()
    if client is None:
        return {"enabled": True, "queued_jobs": 0, "dead_letter_count": 0}
    try:
        queued = int(client.zcard(ARQ_QUEUE_KEY) or 0)
        dlq = int(client.llen(DEAD_LETTER_KEY) or 0)
        return {"enabled": True, "queued_jobs": queued, "dead_letter_count": dlq}
    except Exception:
        return {"enabled": True, "queued_jobs": 0, "dead_letter_count": 0}
