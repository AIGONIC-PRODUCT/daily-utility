from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.observability import ObservabilityMiddleware, init_sentry, metrics_response
from app.core.security_middleware import SecurityHeadersMiddleware
from app.core.security_rate_limit import RateLimitMiddleware
from app.db.session import Base, SessionLocal, engine, migrate_existing_schema
from app.endpoint.v1.shared import _seed
from app.endpoint.v1.router import api_v1_router
from app.realtime import booking_sockets

init_sentry()

app = FastAPI(title=settings.app_name, version="1.0.0", docs_url="/docs", redoc_url="/redoc")
app.add_middleware(ObservabilityMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_origin_regex=settings.cors_origin_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID", "traceparent", "tracestate"],
)

app.include_router(api_v1_router)


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics(authorization: str | None = Header(default=None)):
    return metrics_response(authorization)


_DEFAULT_DEV_JWT_SECRET = "change-this-development-secret-before-deployment"
_DEFAULT_DEV_ADMIN_PASSWORD = "ChangeMe123!"
_PLACEHOLDER_SERVICE_AUTH_SECRET = "replace-with-shared-service-secret"


def validate_production_security() -> None:
    """Refuse to start in production with placeholder or weak secrets."""
    if settings.app_env.lower() != "production":
        return
    secret = (settings.jwt_secret or "").strip()
    if not secret or secret == _DEFAULT_DEV_JWT_SECRET or len(secret.encode("utf-8")) < 32:
        raise RuntimeError("Production startup blocked: configure a strong JWT_SECRET (>= 32 bytes).")
    if (settings.admin_password or "").strip() == _DEFAULT_DEV_ADMIN_PASSWORD:
        raise RuntimeError("Production startup blocked: replace the default ADMIN_PASSWORD.")


def validate_service_auth_config() -> None:
    """Refuse to start when SERVICE_AUTH_SECRET is missing (never logs its value)."""
    secret = (settings.service_auth_secret or "").strip()
    if not secret:
        raise RuntimeError(
            "Startup blocked: SERVICE_AUTH_SECRET is missing. "
            "Set SERVICE_AUTH_SECRET in the root .env file and ensure Docker Compose forwards it."
        )
    if settings.app_env.lower() == "production" and (
        secret == _PLACEHOLDER_SERVICE_AUTH_SECRET or len(secret.encode("utf-8")) < 32
    ):
        raise RuntimeError(
            "Production startup blocked: configure a strong SERVICE_AUTH_SECRET (>= 32 bytes)."
        )


@app.on_event("startup")
async def startup() -> None:
    validate_production_security()
    validate_service_auth_config()
    Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    migrate_existing_schema()
    with SessionLocal() as db:
        _seed(db)
    await booking_sockets.start_pubsub()


@app.on_event("shutdown")
async def shutdown() -> None:
    await booking_sockets.stop_pubsub()


@app.exception_handler(Exception)
async def unhandled_exception_handler(request, exc: Exception):
    # Preserve FastAPI's normal HTTP errors while keeping unexpected details out of API responses.
    from fastapi.responses import JSONResponse
    if isinstance(exc, HTTPException):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers=exc.headers)
    # Never log raw exception messages that may contain tokens, SQL params, or PII.
    print(
        f"[Daily Utility API Error] {type(exc).__name__} on {request.method} {request.url.path}",
        flush=True,
    )
    return JSONResponse(status_code=500, content={"detail": "An unexpected server error occurred"})
