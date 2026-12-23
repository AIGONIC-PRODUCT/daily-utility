from typing import TYPE_CHECKING

from sqlalchemy import Engine

from config.database import Base, SessionLocal, engine, get_db
from config.llm import get_gemini_llm
from config.logging_setup import configure_logging, get_logger, get_request_id, set_request_stage
from config.observability import configure_langsmith, configure_logfire
from config.settings import Settings, get_settings, settings

if TYPE_CHECKING:
    from fastapi import FastAPI


def init_config(
    app: "FastAPI | None" = None,
    db_engine: Engine | None = None,
    *,
    instrument_db: bool = True,
) -> Settings:
    """Initialize logging, LangSmith environment variables, and Logfire telemetry."""
    configure_logging(settings)
    configure_langsmith(settings)
    target_engine = db_engine if db_engine is not None else (engine if instrument_db else None)
    configure_logfire(app=app, db_engine=target_engine, s=settings)
    return settings


__all__ = [
    "Base",
    "SessionLocal",
    "Settings",
    "configure_langsmith",
    "configure_logfire",
    "configure_logging",
    "engine",
    "get_db",
    "get_gemini_llm",
    "get_logger",
    "get_request_id",
    "get_settings",
    "init_config",
    "set_request_stage",
    "settings",
]
