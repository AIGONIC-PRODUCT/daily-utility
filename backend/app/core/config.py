from functools import lru_cache
import os
from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


BACKEND_DIR = Path(__file__).resolve().parents[2]
_ON_VERCEL = os.getenv("VERCEL") == "1"
DEFAULT_UPLOAD_DIR = (
    Path("/tmp/worker-connect-uploads")
    if _ON_VERCEL
    else BACKEND_DIR / "uploads"
)


class Settings(BaseSettings):
    app_name: str = "Daily Utility API"
    app_env: str = "production" if _ON_VERCEL else "development"
    api_prefix: str = "/api"
    app_timezone: str = "Asia/Kolkata"
    database_url: str = ""
    docker_database_url: str = ""
    postgres_db: str = ""
    postgres_user: str = "worker_connect"
    postgres_password: str = ""
    postgres_host: str = ""
    postgres_port: int = 5432
    running_in_docker: bool = False
    database_config_source: str = ""
    db_pool_size: int = 2 if _ON_VERCEL else 10
    db_max_overflow: int = 3 if _ON_VERCEL else 20
    db_pool_timeout: int = 30
    db_pool_recycle: int = 300 if _ON_VERCEL else 1800
    db_connect_timeout: int = 10
    db_statement_timeout_ms: int = 15000
    db_slow_query_threshold_ms: int = 500
    jwt_secret: str = "change-this-development-secret-before-deployment"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 60 * 24
    jwt_issuer: str = "aigonic-backend"
    api_jwt_audience: str = "aigonic-api"
    mcp_jwt_audience: str = "aigonic-mcp"
    bow_jwt_audience: str = "aigonic-bow"
    mcp_token_expire_seconds: int = 300
    service_auth_secret: str = ""
    bow_url: str = "http://127.0.0.1:8002"
    bow_vercel_protection_bypass_secret: str = ""
    bow_connect_timeout_seconds: float = 8.0
    bow_request_timeout_seconds: float = 45.0
    redis_url: str = ""
    redis_enabled: bool = True
    conversation_cache_ttl_seconds: int = 900
    cache_categories_ttl_seconds: int = 300
    cache_campaigns_ttl_seconds: int = 300
    cache_services_ttl_seconds: int = 180
    rate_limit_enabled: bool = True
    rate_limit_otp_send_per_min: int = 15
    rate_limit_auth_per_min: int = 20
    rate_limit_chat_per_min: int = 30
    rate_limit_general_per_min: int = 240
    max_request_body_bytes: int = 10 * 1024 * 1024
    otp_dev_mode: bool = True
    test_otp: str = ""
    test_otp_numbers: str = ""
    otp_expire_minutes: int = 5
    otp_resend_cooldown_seconds: int = 45
    otp_max_attempts: int = 5
    admin_email: str = "admin@workerconnect.local"
    admin_mobile: str = "+919999999999"
    admin_password: str = "ChangeMe123!"
    seed_test_accounts: bool = True
    test_customer_name: str = "Priya Sundaram"
    test_customer_email: str = "customer.test@workerconnect.local"
    test_customer_mobile: str = "+919999999991"
    test_customer_password: str = "CustomerTest123!"
    test_worker_name: str = "Ramesh S."
    test_worker_email: str = "worker.test@workerconnect.local"
    test_worker_mobile: str = "+919999999992"
    test_worker_password: str = "WorkerTest123!"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173,http://localhost:5175,http://127.0.0.1:5175,http://localhost:8080,http://127.0.0.1:8080,http://localhost:8081,http://127.0.0.1:8081"
    upload_dir: str = str(DEFAULT_UPLOAD_DIR)
    max_upload_bytes: int = 5 * 1024 * 1024
    s3_endpoint_url: str = ""
    s3_bucket: str = ""
    s3_region: str = "auto"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_presigned_url_expire_seconds: int = 300
    logfire_token: str = ""
    logfire_service_name: str = "Aigonic-backend"
    logfire_service_version: str = "1.0.0"
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from: str = ""
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""
    razorpay_live_payments_enabled: bool = False

    model_config = SettingsConfigDict(
        env_file=None if _ON_VERCEL else str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @field_validator("upload_dir", mode="before")
    @classmethod
    def use_writable_vercel_upload_dir(cls, value: str) -> str:
        if os.getenv("VERCEL") == "1":
            configured_path = Path(str(value))
            if not configured_path.is_absolute() or not configured_path.is_relative_to("/tmp"):
                return "/tmp/worker-connect-uploads"
        return str(value)

    @field_validator("bow_url", mode="before")
    @classmethod
    def normalize_bow_url(cls, value: str) -> str:
        raw = str(value or "").strip().rstrip("/")
        if not raw:
            return ""
        if "://" not in raw:
            scheme = "http://" if raw.startswith(("127.0.0.1", "localhost")) else "https://"
            raw = f"{scheme}{raw}"
        if os.getenv("VERCEL") == "1" and raw.startswith(("http://127.0.0.1", "http://localhost")):
            return ""
        return raw

    @model_validator(mode="after")
    def build_database_url(self) -> "Settings":
        def _normalize(url: str) -> str:
            if url.startswith("postgres://"):
                return "postgresql+psycopg://" + url[len("postgres://") :]
            if url.startswith("postgresql://"):
                return "postgresql+psycopg://" + url[len("postgresql://") :]
            return url

        docker_url = (self.docker_database_url or "").strip()
        raw_url = (self.database_url or "").strip()
        has_pg_parts = bool(self.postgres_password or self.postgres_host or self.postgres_db)

        if self.running_in_docker and docker_url:
            self.database_url = _normalize(docker_url)
            self.database_config_source = "DOCKER_DATABASE_URL"
            return self
        if self.running_in_docker and has_pg_parts:
            self.database_url = URL.create(
                drivername="postgresql+psycopg",
                username=self.postgres_user or "worker_connect",
                password=self.postgres_password or None,
                host=self.postgres_host or "daily_utility_web-db-1",
                port=self.postgres_port or 5432,
                database=self.postgres_db or "wrkconnect",
            ).render_as_string(hide_password=False)
            self.database_config_source = "POSTGRES_*"
            return self
        if raw_url:
            self.database_url = _normalize(raw_url)
            self.database_config_source = "DATABASE_URL"
            return self
        if has_pg_parts:
            self.database_url = URL.create(
                drivername="postgresql+psycopg",
                username=self.postgres_user or "worker_connect",
                password=self.postgres_password or None,
                host=self.postgres_host or "127.0.0.1",
                port=self.postgres_port or 5432,
                database=self.postgres_db or "wrkconnect",
            ).render_as_string(hide_password=False)
            self.database_config_source = "POSTGRES_*"
            return self
        if self.running_in_docker or os.getenv("VERCEL") == "1" or self.app_env.lower() == "production":
            self.database_url = ""
            self.database_config_source = "missing"
            return self
        self.database_url = "sqlite:///./worker_connect_dev.db"
        self.database_config_source = "sqlite_default"
        return self

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def cors_origin_regex(self) -> str | None:
        if self.app_env.lower() in {"development", "test"}:
            return r"^(https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)(:\d+)?|capacitor://localhost|ionic://localhost)$"
        return r"^(https?://localhost(:\d+)?|capacitor://localhost|ionic://localhost)$"

    @property
    def test_logins_enabled(self) -> bool:
        return self.seed_test_accounts and self.app_env.lower() in {"development", "test"}

    @property
    def active_test_otp(self) -> str | None:
        """Return configured TEST_OTP only when APP_ENV is development or test."""
        if self.app_env.strip().lower() not in {"development", "test"}:
            return None
        candidate = (self.test_otp or "").strip()
        if len(candidate) == 6 and candidate.isdigit():
            return candidate
        return None

    @property
    def active_test_otp_numbers(self) -> frozenset[str]:
        """Return normalized E.164 test mobile allowlist only in development/test."""
        if self.active_test_otp is None:
            return frozenset()
        from app.core.phone import normalize_mobile_number

        allowed: set[str] = set()
        for raw_item in (self.test_otp_numbers or "").split(","):
            if not raw_item.strip():
                continue
            try:
                allowed.add(normalize_mobile_number(raw_item))
            except ValueError:
                continue
        return frozenset(allowed)

    def is_test_otp_mobile(self, mobile: str) -> bool:
        """Check exact normalized E.164 match against TEST_OTP_NUMBERS."""
        if self.active_test_otp is None:
            return False
        from app.core.phone import normalize_mobile_number

        try:
            normalized = normalize_mobile_number(mobile)
        except ValueError:
            return False
        return normalized in self.active_test_otp_numbers

    @property
    def razorpay_payments_enabled(self) -> bool:
        return bool(self.razorpay_key_id and self.razorpay_key_secret and self.razorpay_webhook_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
