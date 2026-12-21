from typing import TYPE_CHECKING

import logfire
from sqlalchemy import Engine

from config.settings import Settings, settings

if TYPE_CHECKING:
    from starlette.applications import Starlette

_LOGFIRE_CONFIGURED = False


def configure_logfire(
    app: "Starlette | None" = None,
    db_engine: Engine | None = None,
    s: Settings = settings,
    *,
    instrument_http: bool = True,
) -> None:
    """Configure Logfire for Aigonic-mcp and instrument Starlette/HTTPX/SQLAlchemy."""
    global _LOGFIRE_CONFIGURED

    if not _LOGFIRE_CONFIGURED:
        logfire.configure(
            send_to_logfire="if-token-present",
            token=s.logfire_token or None,
            service_name=s.mcp_logfire_service_name or "Aigonic-mcp",
            service_version=s.logfire_service_version or None,
            environment=s.app_env or None,
        )
        if instrument_http:
            logfire.instrument_httpx(capture_headers=False)
        _LOGFIRE_CONFIGURED = True

    if app is not None:
        logfire.instrument_starlette(app, capture_headers=False)
    if db_engine is not None:
        logfire.instrument_sqlalchemy(engine=db_engine)
