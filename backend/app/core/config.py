"""Environment configuration shared by the application and scripts."""

from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, HttpUrl, SecretStr, TypeAdapter, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_JWT_SECRET = "change-this-in-production"
PLACEHOLDER_JWT_SECRETS = {
    DEFAULT_JWT_SECRET,
    "change-me-in-prod",
    "change-me",
    "replace-with-a-long-random-secret",
    "generate-a-long-random-secret",
    "chuoi-random-dai",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
        str_strip_whitespace=True,
        frozen=True,
    )

    app_env: Literal["development", "test", "staging", "production"] = "development"
    hybrid_feed_enabled: bool = False
    ai_service_enabled: bool = False
    ai_service_url: str = Field(default="http://ai-service:8080", repr=False)
    ai_service_token: SecretStr = SecretStr("")
    ai_connect_timeout_ms: int = Field(default=200, ge=1, le=5000)
    ai_timeout_ms: int = Field(default=1000, ge=1, le=30000)
    ai_failure_limit: int = Field(default=3, ge=1, le=20)
    ai_cooldown_seconds: int = Field(default=30, ge=1, le=600)
    ai_draft_enabled: bool = False
    ai_generation_timeout_ms: int = Field(default=20000, ge=1, le=30000)
    ai_draft_daily_limit: int = Field(default=5, ge=1, le=1000)
    ai_moderation_enabled: bool = False
    ai_moderation_daily_limit: int = Field(default=20, ge=1, le=1000)
    ai_global_daily_limit: int = Field(default=50, ge=1, le=100000)
    semantic_tag_suggestions_enabled: bool = False
    semantic_search_enabled: bool = False
    embedding_precompute_enabled: bool = False
    semantic_threshold: float = Field(default=0.46, ge=0, le=1)
    semantic_rrf_k: int = Field(default=60, ge=1, le=1000)
    semantic_recent_limit: int = Field(default=200, ge=1, le=400)
    semantic_lexical_limit: int = Field(default=200, ge=1, le=400)
    semantic_result_limit: int = Field(default=200, ge=1, le=400)
    realtime_enabled: bool = False
    database_url: str = Field(min_length=1, repr=False)
    # Empty turns Redis off.
    redis_url: SecretStr = SecretStr("")
    frontend_url: HttpUrl = "http://localhost:3000"
    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(min_length=1)
    jwt_secret_key: SecretStr = SecretStr(DEFAULT_JWT_SECRET)
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    access_token_expire_minutes: int = Field(default=60, gt=0)
    refresh_token_expire_days: int = Field(default=7, gt=0)
    # Per window: attempts for one account, and requests from one address, which many can share.
    auth_rate_limit_requests: int = Field(default=10, gt=0)
    auth_rate_limit_ip_requests: int = Field(default=100, gt=0)
    auth_rate_limit_window_seconds: int = Field(default=60, gt=0)
    upload_dir: str = Field(default="uploads", min_length=1)
    r2_enabled: bool = True
    r2_account_id: str = Field(default="", repr=False)
    r2_endpoint_url: str = Field(default="", repr=False)
    r2_access_key_id: SecretStr = SecretStr("")
    r2_secret_access_key: SecretStr = SecretStr("")
    r2_uploads_bucket: str = ""
    r2_media_bucket: str = ""
    media_verification_timeout_seconds: int = Field(default=15, gt=0, lt=120)
    media_verification_concurrency: int = Field(default=1, gt=0)
    media_verification_memory_mib: int = Field(default=384, gt=0)
    public_api_url: HttpUrl | None = None
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    google_redirect_uri: HttpUrl = HttpUrl("http://127.0.0.1:8000/api/v1/auth/google/callback")
    app_host: str = Field(default="0.0.0.0", min_length=1)
    app_port: int = Field(default=8000, ge=1, le=65535)
    port: int = Field(default=8000, ge=1, le=65535)
    run_db_setup_on_start: bool = False
    skip_db_upgrade: bool = False
    seed_admin_email: str = "admin@studentforum.dev"
    seed_admin_username: str = "admin"
    seed_admin_password: SecretStr = SecretStr("admin12345")
    seed_admin_full_name: str = "Administrator"
    resend_api_key: SecretStr = SecretStr("")
    mail_from: str = "UITConnect <uitconnect@zaabinh.id.vn>"
    mail_logo_url: str = Field(default="", pattern=r"^(https://\S+)?$")

    @field_validator("app_env", mode="before")
    @classmethod
    def normalize_environment(cls, value: str) -> str:
        normalized = value.strip().lower()
        return {"prod": "production", "dev": "development"}.get(normalized, normalized)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        try:
            make_url(value)
        except Exception as exc:
            raise ValueError("DATABASE_URL must be a SQLAlchemy URL.") from exc
        return value

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | list[str]) -> list[str]:
        origins = value.split(",") if isinstance(value, str) else value
        parsed = [origin.strip() for origin in origins if origin.strip()]
        for origin in parsed:
            url = TypeAdapter(HttpUrl).validate_python(origin)
            if url.path not in {None, "/"} or url.query or url.fragment or url.username or url.password:
                raise ValueError("CORS_ALLOWED_ORIGINS must contain HTTP origins without paths or credentials.")
        return [origin.rstrip("/") for origin in parsed]

    @field_validator("public_api_url", mode="before")
    @classmethod
    def empty_public_api_url(cls, value: str | None) -> str | None:
        return None if value == "" else value

    @field_validator("jwt_secret_key")
    @classmethod
    def reject_empty_jwt_secret(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("JWT_SECRET_KEY must not be empty.")
        return value

    @model_validator(mode="after")
    def validate_production_secret(self) -> Self:
        secret = self.jwt_secret_key.get_secret_value().strip()
        if self.app_env == "production" and (
            secret.lower() in PLACEHOLDER_JWT_SECRETS or len(secret) < 32
        ):
            raise ValueError("Production requires a non-default JWT_SECRET_KEY of at least 32 characters.")
        return self

    @model_validator(mode="after")
    def validate_redis_url(self) -> Self:
        """Allow only Redis addresses that are safe here. Messages never quote the URL."""
        value = self.redis_url.get_secret_value()
        if not value:
            return self
        try:
            url = urlsplit(value)
            host, _ = url.hostname, url.port  # Reading .port raises if it is not a number.
        except ValueError:
            # `from None`: the original message can contain part of the password.
            raise ValueError("REDIS_URL is not a valid URL.") from None
        if url.scheme not in {"redis", "rediss"} or not host:
            raise ValueError("REDIS_URL must look like redis://host:6379/0 or rediss://host:6379/0.")
        if url.query or url.fragment:
            # URL options override code, e.g. the client timeouts or TLS certificate checks.
            raise ValueError("REDIS_URL must not contain options after '?' or '#'.")
        # A name without a dot, such as Render's red-abc123, resolves only on a private network.
        # The ":" check covers IPv6 addresses, which have no dots but can be public.
        if self.app_env in {"staging", "production"} and url.scheme == "redis" and ("." in host or ":" in host):
            raise ValueError("REDIS_URL must use rediss:// for this host in staging and production.")
        return self


# Validate all settings before routers, database setup or startup side effects run.
settings = Settings()
