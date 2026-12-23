from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.db.session import Base, SessionLocal, engine, migrate_existing_schema
from app.endpoint.v1.shared import _seed
from app.endpoint.v1.router import api_v1_router

app = FastAPI(title=settings.app_name, version="1.0.0", docs_url="/docs", redoc_url="/redoc")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_origin_regex=settings.cors_origin_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID", "traceparent", "tracestate"],
)

app.include_router(api_v1_router)


@app.on_event("startup")
def startup() -> None:
    Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    migrate_existing_schema()
    with SessionLocal() as db:
        _seed(db)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request, exc: Exception):
    # Preserve FastAPI's normal HTTP errors while keeping unexpected details out of API responses.
    from fastapi.responses import JSONResponse
    if isinstance(exc, HTTPException):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers=exc.headers)
    print(f"[Daily Utility API Error] {type(exc).__name__}: {exc}", flush=True)
    return JSONResponse(status_code=500, content={"detail": "An unexpected server error occurred"})
