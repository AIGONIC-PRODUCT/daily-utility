from typing import TYPE_CHECKING

from sqlalchemy import Engine

from config.database import Base, SessionLocal, engine, get_db
from config.logging_setup import configure_logging, get_logger, get_request_id, set_request_stage
from config.observability import configure_logfire
from config.settings import BOW_ENV_FILE, MCP_ENV_FILE, Settings, get_settings, settings

if TYPE_CHECKING:
    from starlette.applications import Starlette


def init_config(
    app: "Starlette | None" = None,
    db_engine: Engine | None = None,
    *,
    instrument_db: bool = True,
) -> Settings:
    """Initialize debug logging, Logfire logging, and database instrumentation for MCP."""
    configure_logging(settings)
    target_engine = db_engine if db_engine is not None else (engine if instrument_db else None)
    configure_logfire(app=app, db_engine=target_engine, s=settings)
    return settings


__all__ = [
    "BOW_ENV_FILE",
    "Base",
    "MCP_ENV_FILE",
    "SessionLocal",
    "Settings",
    "configure_logfire",
    "configure_logging",
    "engine",
    "get_db",
    "get_logger",
    "get_request_id",
    "get_settings",
    "init_config",
    "set_request_stage",
    "settings",
]
