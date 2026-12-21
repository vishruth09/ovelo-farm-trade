"""Application settings loaded from environment variables (.env supported)."""
from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_NAME: str = "Ovelo – Farm & Trade"
    ENVIRONMENT: str = "development"  # development | test | production
    API_PREFIX: str = "/api/v1"

    # Local or hosted PostgreSQL. Paste a provider's URL as-is (postgres://... is accepted; SSL is required
    # automatically for non-local hosts). See README "Online database".
    DATABASE_URL: str = "postgresql+psycopg://ovelo:ovelo@localhost:5432/ovelo"
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 5
    DB_POOL_RECYCLE_SECONDS: int = 280  # hosted databases close idle connections; recycle before they do
    DB_ECHO: bool = False

    @field_validator("DATABASE_URL")
    @classmethod
    def _normalize_db_url(cls, v: str) -> str:
        from app.db.url import normalize_database_url

        return normalize_database_url(v)

    SECRET_KEY: str = Field(default="change-me-in-env", min_length=8)
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_MINUTES: int = 30
    REFRESH_TOKEN_DAYS: int = 30
    PASSWORD_RESET_MINUTES: int = 30
    VERIFICATION_CODE_MINUTES: int = 15

    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Rate limiting (per client IP, per window) for sensitive endpoints
    RATE_LIMIT_AUTH_PER_MINUTE: int = 20

    # File storage
    STORAGE_BACKEND: str = "local"
    STORAGE_LOCAL_PATH: str = "storage"
    MAX_UPLOAD_MB: int = 15

    # Farm jobs marketplace
    JOB_ALLOW_MULTIPLE_FARMS: bool = False  # True = a worker may be an active member of several farms (part-time)
    JOB_MAX_APPLICATIONS_PER_DAY: int = 20
    JOB_NOTIFY_CHANNELS: str = ""  # e.g. "sms,whatsapp" once a provider is configured; in-app is always on

    # Google sign-in: the OAuth 2.0 *Web* client ID from Google Cloud Console (public value; no secret is needed
    # because we only verify Google-signed ID tokens). Empty = Google sign-in disabled.
    GOOGLE_CLIENT_ID: str = ""

    # AI provider: "none" (deterministic only) or "anthropic"
    AI_PROVIDER: str = "none"
    AI_API_KEY: str = ""
    AI_MODEL: str = "claude-opus-5-5"

    # Payments: provider abstraction ("manual" = offline/COD reference tracking, "sandbox" = local test provider)
    PAYMENT_PROVIDER: str = "manual"
    PAYMENT_WEBHOOK_SECRET: str = ""
    PAYMENT_PROVIDER_KEY: str = ""

    # Notification channels (in-app is always on; others are provider-ready)
    EMAIL_PROVIDER: str = "none"
    SMS_PROVIDER: str = "none"
    PUSH_PROVIDER: str = "none"

    # IoT
    SENSOR_OFFLINE_MINUTES: int = 30

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT == "production"

    # Admin "View as role" and "Log in as user". Unset = on everywhere except production.
    ADMIN_IMPERSONATION_ENABLED: bool | None = None
    IMPERSONATION_MINUTES: int = 30

    @property
    def impersonation_enabled(self) -> bool:
        if self.ADMIN_IMPERSONATION_ENABLED is not None:
            return self.ADMIN_IMPERSONATION_ENABLED
        return not self.is_production


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.is_production and s.SECRET_KEY in ("change-me-in-env",) :
        raise RuntimeError("SECRET_KEY must be set in production")
    return s


settings = get_settings()
