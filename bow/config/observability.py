import os
from typing import TYPE_CHECKING

import logfire
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from sqlalchemy import Engine

from config.settings import Settings, settings

if TYPE_CHECKING:
    from fastapi import FastAPI

_LOGFIRE_CONFIGURED = False


def configure_langsmith(s: Settings = settings) -> dict[str, str]:
    """Sync LangSmith and Gemini settings into process environment variables."""
    tracing_flag = "true" if s.langchain_tracing_v2 else "false"
    updates: dict[str, str] = {
        "LANGCHAIN_TRACING_V2": tracing_flag,
        "LANGSMITH_TRACING": tracing_flag,
    }

    if s.langchain_api_key:
        updates["LANGCHAIN_API_KEY"] = s.langchain_api_key
        updates["LANGSMITH_API_KEY"] = s.langchain_api_key
    if s.langchain_project:
        updates["LANGCHAIN_PROJECT"] = s.langchain_project
        updates["LANGSMITH_PROJECT"] = s.langchain_project
    if s.langchain_endpoint:
        updates["LANGCHAIN_ENDPOINT"] = s.langchain_endpoint
        updates["LANGSMITH_ENDPOINT"] = s.langchain_endpoint
    if s.gemini_api_key:
        updates["GEMINI_API_KEY"] = s.gemini_api_key
        updates["GOOGLE_API_KEY"] = s.gemini_api_key

    os.environ.update(updates)
    return updates


def configure_logfire(
    app: "FastAPI | None" = None,
    db_engine: Engine | None = None,
    s: Settings = settings,
    *,
    instrument_http: bool = True,
) -> None:
    """Configure Logfire and optional framework/database instrumentation."""
    global _LOGFIRE_CONFIGURED

    if not _LOGFIRE_CONFIGURED:
        logfire.configure(
            send_to_logfire="if-token-present",
            token=s.logfire_token or None,
            service_name=s.logfire_service_name or "Aigonic-daily-utility",
            service_version=s.logfire_service_version or None,
            environment=s.app_env or None,
        )
        if instrument_http:
            logfire.instrument_httpx(capture_headers=False)
        _LOGFIRE_CONFIGURED = True

    if app is not None:
        FastAPIInstrumentor.instrument_app(app)
    if db_engine is not None:
        logfire.instrument_sqlalchemy(engine=db_engine)
