from functools import lru_cache
import os
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_UPLOAD_DIR = (
    Path("/tmp/worker-connect-uploads")
    if os.getenv("VERCEL") == "1"
    else BACKEND_DIR / "uploads"
)


class Settings(BaseSettings):
    app_name: str = "Daily Utility API"
    app_env: str = "development"
    api_prefix: str = "/api"
    app_timezone: str = "Asia/Kolkata"
    database_url: str = "sqlite:///./worker_connect_dev.db"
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
    bow_connect_timeout_seconds: float = 8.0
    bow_request_timeout_seconds: float = 45.0
    otp_dev_mode: bool = True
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
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173,http://localhost:5175,http://127.0.0.1:5175,http://localhost:8080,http://127.0.0.1:8080"
    upload_dir: str = str(DEFAULT_UPLOAD_DIR)
    max_upload_bytes: int = 5 * 1024 * 1024
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from: str = ""
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""
    razorpay_live_payments_enabled: bool = False
    ai_base_url: str = ""
    ai_api_key: str = ""
    ai_model: str = ""
    ai_timeout_seconds: int = 45
    ai_temperature: float = 0.2

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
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

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        raw = str(value).strip()
        if raw.startswith("postgres://"):
            return "postgresql+psycopg://" + raw[len("postgres://") :]
        if raw.startswith("postgresql://"):
            return "postgresql+psycopg://" + raw[len("postgresql://") :]
        return raw

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def cors_origin_regex(self) -> str | None:
        if self.app_env.lower() in {"development", "test"}:
            return r"^(https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)(:\d+)?|capacitor://localhost|ionic://localhost)$"
        return r"^(https?://localhost(:\d+)?|capacitor://localhost|ionic://localhost)$"

    @property
    def ai_enabled(self) -> bool:
        return bool(self.ai_base_url and self.ai_model)

    @property
    def test_logins_enabled(self) -> bool:
        return self.seed_test_accounts and self.app_env.lower() in {"development", "test"}

    @property
    def razorpay_payments_enabled(self) -> bool:
        return bool(self.razorpay_key_id and self.razorpay_key_secret and self.razorpay_webhook_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
