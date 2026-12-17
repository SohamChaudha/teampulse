"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Typed application configuration backed by environment variables."""

    app_name: str = Field(default="TeamPulse")
    app_env: str = Field(default="development")
    app_debug: bool = Field(default=False)
    api_v1_prefix: str = Field(default="/api/v1")

    backend_cors_origins: str = Field(default="http://localhost:5173")

    # Auth & Cookie settings
    jwt_secret_key: str = Field(default="")
    jwt_algorithm: str = Field(default="HS256")
    access_token_expire_minutes: int = Field(default=15, ge=1, le=120)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=30)
    cookie_secure: bool = Field(default=False)
    cookie_samesite: Literal["lax", "strict", "none"] = Field(default="lax")

    # Database backend selection (keep sqlite default until Phase 7.9 data cutover)
    database_backend: Literal["sqlite", "dynamodb"] = Field(default="sqlite")
    local_db_path: str = Field(default="backend/data/teampulse.db")

    # Rate limiting & brute-force protection
    rate_limit_login_max_attempts: int = Field(default=5, ge=1, le=100)
    rate_limit_login_window_seconds: int = Field(default=300, ge=10, le=3600)
    rate_limit_register_max_attempts: int = Field(default=10, ge=1, le=100)
    rate_limit_register_window_seconds: int = Field(default=300, ge=10, le=3600)

    # AWS & DynamoDB (Phase 7.7+)
    aws_region: str = Field(default="ap-southeast-2")
    aws_profile: str | None = Field(default=None)
    dynamodb_endpoint_url: str | None = Field(default=None)
    dynamodb_table_prefix: str = Field(default="teampulse_")
    dynamodb_connect_timeout_seconds: int = Field(default=5, ge=1, le=30)
    dynamodb_read_timeout_seconds: int = Field(default=10, ge=1, le=60)
    dynamodb_max_retries: int = Field(default=3, ge=0, le=10)
    dynamodb_verify_on_startup: bool = Field(default=True)

    # Google ADK & Gemini settings (Phase 5+)
    google_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-3.8-flash")
    ai_sessions_db_path: str = Field(default="backend/data/teampulse_adk_sessions.db")
    ai_action_ttl_minutes: int = Field(default=15, ge=1, le=120)
    ai_timeout_seconds: int = Field(default=60, ge=5, le=120)
    ai_max_message_chars: int = Field(default=1500, ge=100, le=8000)
    ai_max_llm_calls: int = Field(default=6, ge=1, le=20)
    rate_limit_ai_max_attempts: int = Field(default=20, ge=1, le=200)
    rate_limit_ai_window_seconds: int = Field(default=300, ge=10, le=3600)

    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse comma-separated CORS origins cleanly."""
        return [
            origin.strip()
            for origin in self.backend_cors_origins.split(",")
            if origin.strip()
        ]

    @property
    def normalized_aws_profile(self) -> str | None:
        """Return configured non-empty AWS CLI profile name without implicit 'default' fallback."""
        prof = (self.aws_profile or "").strip()
        return prof or None

    @property
    def resolved_db_path(self) -> Path:
        """Resolve SQLite database path relative to repository root when relative."""
        candidate = Path(self.local_db_path)
        if candidate.is_absolute():
            return candidate
        return REPO_ROOT / candidate

    @property
    def resolved_ai_sessions_db_path(self) -> Path:
        """Resolve ADK session SQLite database path relative to repository root."""
        candidate = Path(self.ai_sessions_db_path)
        if candidate.is_absolute():
            return candidate
        return REPO_ROOT / candidate

    @property
    def has_valid_gemini_credentials(self) -> bool:
        """Return True when a non-placeholder Gemini API key is configured."""
        key = (self.google_api_key or "").strip()
        return bool(key) and "REPLACE_WITH" not in key


def validate_jwt_secret(secret: str) -> str:
    """Ensure JWT signing secret is configured and non-placeholder."""
    if not secret or "REPLACE_WITH" in secret or len(secret) < 32:
        raise RuntimeError(
            "JWT_SECRET_KEY must be configured with a strong random secret of at least 32 characters."
        )
    return secret


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
