from functools import lru_cache
import os
from pathlib import Path

from pydantic import ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


BOW_DIR = Path(__file__).resolve().parents[1]
_ON_VERCEL = os.getenv("VERCEL") == "1"


class Settings(BaseSettings):
    """Application settings loaded from bow/.env."""

    # LLM / Gemini
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    llm_timeout_seconds: float = 22.0
    llm_max_output_tokens: int = 380
    llm_voice_max_output_tokens: int = 160

    # Token Budgeting, Summarization & Caching
    token_budget_max_input: int = 3500
    token_budget_system_tokens: int = 650
    token_budget_summary_tokens: int = 320
    token_budget_history_tokens: int = 1600
    token_budget_context_tokens: int = 650
    token_budget_tool_result_max_chars: int = 1200
    summary_trigger_messages: int = 8
    sliding_window_keep_messages: int = 6
    summary_use_llm: bool = True
    cache_tool_ttl_seconds: float = 45.0
    cache_retrieval_ttl_seconds: float = 120.0
    cache_semantic_ttl_seconds: float = 180.0
    cache_summary_ttl_seconds: float = 300.0
    llm_input_cost_per_1m_usd: float = 0.15
    llm_cached_input_cost_per_1m_usd: float = 0.0375
    llm_output_cost_per_1m_usd: float = 0.60

    # LangSmith / LangChain Tracing
    langchain_tracing_v2: bool = False
    langchain_api_key: str = ""
    langchain_project: str = "bow"
    langchain_endpoint: str = "https://api.smith.langchain.com"

    # FastAPI / Server
    app_env: str = "production" if _ON_VERCEL else "development"
    host: str = "0.0.0.0"
    port: int = 8002
    backend_url: str = "" if _ON_VERCEL else "http://127.0.0.1:8000"
    backend_vercel_protection_bypass_secret: str = ""

    # MCP Client Configuration
    mcp_server_url: str = "" if _ON_VERCEL else "http://127.0.0.1:8001/mcp"
    mcp_vercel_protection_bypass_secret: str = ""
    mcp_connect_timeout_seconds: float = 8.0
    mcp_request_timeout_seconds: float = 20.0
    mcp_max_retries: int = 2

    # Auth / JWT & Service-to-Service
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "aigonic-backend"
    jwt_audience: str = "aigonic-api"
    mcp_jwt_audience: str = "aigonic-mcp"
    bow_jwt_audience: str = "aigonic-bow"
    service_auth_secret: str = ""

    # Database
    database_url: str = ""
    postgres_db: str = ""
    postgres_user: str = "worker_connect"
    postgres_password: str = ""
    postgres_host: str = ""
    postgres_port: int = 5432

    # Logfire (BOW service name)
    logfire_token: str = ""
    logfire_service_name: str = "Aigonic-daily-utility"
    logfire_service_version: str = "1.0.0"

    # Debug Logging
    debug_log_enabled: bool = not _ON_VERCEL
    log_level: str = "INFO" if _ON_VERCEL else "DEBUG"
    debug_log_file: str = "" if _ON_VERCEL else str(BOW_DIR / "logs" / "bow_debug.log")
    stall_warn_seconds: float = 5.0

    model_config = SettingsConfigDict(
        env_file=None if _ON_VERCEL else str(BOW_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("debug_log_file", mode="before")
    @classmethod
    def use_writable_vercel_log_file(cls, value: str) -> str:
        raw = str(value or "").strip()
        if not raw:
            return ""
        if os.getenv("VERCEL") == "1":
            p = Path(raw)
            if not p.is_absolute() or not p.is_relative_to("/tmp"):
                return ""
        return raw

    @field_validator("backend_url", "mcp_server_url", mode="before")
    @classmethod
    def normalize_service_urls(cls, value: str, info: ValidationInfo) -> str:
        raw = str(value or "").strip().rstrip("/")
        if not raw:
            return ""
        if "://" not in raw:
            scheme = "http://" if raw.startswith(("127.0.0.1", "localhost")) else "https://"
            raw = f"{scheme}{raw}"
        if os.getenv("VERCEL") == "1" and raw.startswith(("http://127.0.0.1", "http://localhost")):
            return ""
        if info.field_name == "backend_url" and raw.lower().endswith("/api"):
            raw = raw[:-4].rstrip("/")
        if info.field_name == "mcp_server_url":
            from urllib.parse import urlparse

            parsed = urlparse(raw)
            if not parsed.path or parsed.path == "/":
                raw = f"{raw}/mcp"
        return raw

    @model_validator(mode="after")
    def build_database_url_from_parts(self) -> "Settings":
        if (self.database_url or "").strip():
            return self
        if self.postgres_password or self.postgres_host or self.postgres_db:
            self.database_url = URL.create(
                drivername="postgresql+psycopg",
                username=self.postgres_user or "worker_connect",
                password=self.postgres_password or None,
                host=self.postgres_host or "daily_utility_web-db-1",
                port=self.postgres_port or 5432,
                database=self.postgres_db or "wrkconnect",
            ).render_as_string(hide_password=False)
        return self

    @property
    def sqlalchemy_database_url(self) -> str:
        """Normalize PostgreSQL URLs to use the installed psycopg v3 driver."""
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        return url

    @property
    def psycopg_database_url(self) -> str:
        """Return raw PostgreSQL URI compatible with psycopg / AsyncPostgresSaver."""
        url = self.database_url.strip()
        if url.startswith("postgresql+psycopg://"):
            return "postgresql://" + url[len("postgresql+psycopg://") :]
        if url.startswith("postgres://"):
            return "postgresql://" + url[len("postgres://") :]
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
