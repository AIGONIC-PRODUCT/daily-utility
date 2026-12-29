"""Structured JSON logging, request ID correlation, Prometheus metrics, and optional Sentry."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import json
import logging
import re
import threading
import time
from uuid import uuid4

from fastapi import Request, Response
from fastapi.responses import PlainTextResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings

logger = logging.getLogger("daily_utility.access")

_UUID_RE = re.compile(r"/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_NUM_RE = re.compile(r"/\d+(?=/|$)")
_TRACK_RE = re.compile(r"/track/[A-Za-z0-9_-]+")
_THREAD_RE = re.compile(r"/sessions/[^/]+")

_DURATION_BUCKETS = (50, 100, 250, 500, 1000, 2500, 5000)

_metrics_lock = threading.Lock()
_req_counts: dict[tuple[str, str, int], int] = defaultdict(int)
_err_counts: dict[tuple[str, str], int] = defaultdict(int)
_dur_sum: dict[tuple[str, str], float] = defaultdict(float)
_dur_count: dict[tuple[str, str], int] = defaultdict(int)
_dur_buckets: dict[tuple[str, str, int], int] = defaultdict(int)


def normalize_metric_path(path: str) -> str:
    """Collapse high-cardinality IDs/tokens to prevent Prometheus series explosion."""
    normalized = _TRACK_RE.sub("/track/{token}", path or "/")
    normalized = _THREAD_RE.sub("/sessions/{thread_id}", normalized)
    normalized = _UUID_RE.sub("/{id}", normalized)
    normalized = _NUM_RE.sub("/{id}", normalized)
    return normalized[:120]


def reset_metrics() -> None:
    with _metrics_lock:
        _req_counts.clear()
        _err_counts.clear()
        _dur_sum.clear()
        _dur_count.clear()
        _dur_buckets.clear()


def _record_metric(method: str, path: str, status: int, latency_ms: float) -> None:
    norm_path = normalize_metric_path(path)
    with _metrics_lock:
        _req_counts[(method, norm_path, status)] += 1
        if status >= 500:
            _err_counts[(method, norm_path)] += 1
        _dur_sum[(method, norm_path)] += latency_ms
        _dur_count[(method, norm_path)] += 1
        for bound in _DURATION_BUCKETS:
            if latency_ms <= bound:
                _dur_buckets[(method, norm_path, bound)] += 1


def render_prometheus_metrics() -> str:
    """Render Prometheus text exposition format 0.0.4 (zero external C deps)."""
    lines = [
        "# HELP daily_utility_http_requests_total Total HTTP requests handled.",
        "# TYPE daily_utility_http_requests_total counter",
    ]
    with _metrics_lock:
        for (method, path, status), count in sorted(_req_counts.items()):
            lines.append(f'daily_utility_http_requests_total{{method="{method}",path="{path}",status="{status}"}} {count}')
        lines.append("# HELP daily_utility_http_errors_total Total HTTP 5xx responses.")
        lines.append("# TYPE daily_utility_http_errors_total counter")
        for (method, path), count in sorted(_err_counts.items()):
            lines.append(f'daily_utility_http_errors_total{{method="{method}",path="{path}"}} {count}')
        lines.append("# HELP daily_utility_http_request_duration_ms Request duration histogram in ms.")
        lines.append("# TYPE daily_utility_http_request_duration_ms histogram")
        for (method, path), total in sorted(_dur_sum.items()):
            for bound in _DURATION_BUCKETS:
                bcount = _dur_buckets.get((method, path, bound), 0)
                lines.append(f'daily_utility_http_request_duration_ms_bucket{{method="{method}",path="{path}",le="{bound}"}} {bcount}')
            cnt = _dur_count[(method, path)]
            lines.append(f'daily_utility_http_request_duration_ms_bucket{{method="{method}",path="{path}",le="+Inf"}} {cnt}')
            lines.append(f'daily_utility_http_request_duration_ms_sum{{method="{method}",path="{path}"}} {total:.2f}')
            lines.append(f'daily_utility_http_request_duration_ms_count{{method="{method}",path="{path}"}} {cnt}')
    return "\n".join(lines) + "\n"


def init_sentry() -> bool:
    """Initialize Sentry error tracking when SENTRY_DSN is set and SDK is installed."""
    dsn = (settings.sentry_dsn or "").strip()
    if not dsn:
        return False
    try:
        import sentry_sdk  # type: ignore

        sentry_sdk.init(
            dsn=dsn,
            environment=settings.app_env,
            traces_sample_rate=max(0.0, min(1.0, float(settings.sentry_traces_sample_rate))),
            send_default_pii=False,
        )
        return True
    except Exception:
        return False


class ObservabilityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = (request.headers.get("x-request-id") or "").strip()[:64] or uuid4().hex[:16]
        started = time.perf_counter()
        response: Response = await call_next(request)
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        response.headers.setdefault("X-Request-ID", request_id)

        path = request.url.path
        if settings.metrics_enabled and path != "/metrics":
            _record_metric(request.method.upper(), path, response.status_code, latency_ms)

        if path != "/metrics" and not path.endswith("/health"):
            log_record = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "level": "ERROR" if response.status_code >= 500 else "INFO",
                "service": "daily-utility-api",
                "env": settings.app_env,
                "request_id": request_id,
                "method": request.method.upper(),
                "path": normalize_metric_path(path),
                "status": response.status_code,
                "latency_ms": latency_ms,
            }
            logger.info(json.dumps(log_record))
        return response


def metrics_response(authorization: str | None) -> Response:
    if not settings.metrics_enabled:
        return PlainTextResponse("metrics disabled\n", status_code=404)
    expected = (settings.metrics_token or "").strip()
    if expected:
        provided = (authorization or "").strip()
        if provided != f"Bearer {expected}":
            return PlainTextResponse("unauthorized\n", status_code=401)
    return PlainTextResponse(
        render_prometheus_metrics(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
