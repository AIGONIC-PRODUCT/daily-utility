from functools import lru_cache
from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


MCP_DIR = Path(__file__).resolve().parents[1]
BOW_ENV_FILE = MCP_DIR.parent / "bow" / ".env"
MCP_ENV_FILE = MCP_DIR / ".env"


class Settings(BaseSettings):
    """MCP server settings loaded from bow/.env (infra defaults) and mcp/.env."""

    # Server / FastMCP HTTP transport
    app_env: str = "development"
    backend_url: str = "http://127.0.0.1:8000"
    mcp_host: str = "0.0.0.0"
    mcp_port: int = 8001
    mcp_path: str = "/mcp"

    # Database (read-only catalog queries; Backend owns schema & migrations)
    database_url: str = ""
    postgres_db: str = ""
    postgres_user: str = "worker_connect"
    postgres_password: str = ""
    postgres_host: str = ""
    postgres_port: int = 5432

    # Auth / JWT validation & service-to-service credentials
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "aigonic-backend"
    mcp_jwt_audience: str = "aigonic-mcp"
    api_jwt_audience: str = "aigonic-api"
    service_auth_secret: str = ""

    # Backend HTTP client timeouts
    backend_connect_timeout_seconds: float = 8.0
    backend_timeout_seconds: float = 20.0

    # Logfire (dedicated MCP service name, never inherited from BOW)
    logfire_token: str = ""
    mcp_logfire_service_name: str = "Aigonic-mcp"
    logfire_service_version: str = "1.0.0"

    # Debug Logging
    debug_log_enabled: bool = True
    log_level: str = "DEBUG"
    mcp_debug_log_file: str = str(MCP_DIR / "logs" / "mcp_debug.log")
    stall_warn_seconds: float = 5.0

    model_config = SettingsConfigDict(
        env_file=(str(BOW_ENV_FILE), str(MCP_ENV_FILE)),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("backend_url", mode="before")
    @classmethod
    def normalize_backend_url(cls, value: str) -> str:
        raw = str(value or "").strip().rstrip("/")
        if not raw:
            return ""
        if "://" not in raw:
            scheme = "http://" if raw.startswith(("127.0.0.1", "localhost")) else "https://"
            raw = f"{scheme}{raw}"
        if raw.lower().endswith("/api"):
            raw = raw[:-4].rstrip("/")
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


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
