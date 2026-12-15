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

    # Local SQLite storage (Phase 3 until Phase 7 DynamoDB)
    local_db_path: str = Field(default="backend/data/teampulse.db")

    # Rate limiting & brute-force protection
    rate_limit_login_max_attempts: int = Field(default=5, ge=1, le=100)
    rate_limit_login_window_seconds: int = Field(default=300, ge=10, le=3600)
    rate_limit_register_max_attempts: int = Field(default=10, ge=1, le=100)
    rate_limit_register_window_seconds: int = Field(default=300, ge=10, le=3600)

    # AWS & DynamoDB placeholders (Phase 7)
    aws_region: str = Field(default="ap-south-1")
    dynamodb_endpoint_url: str | None = Field(default=None)
    dynamodb_table_prefix: str = Field(default="teampulse_")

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
    def resolved_db_path(self) -> Path:
        """Resolve SQLite database path relative to repository root when relative."""
        candidate = Path(self.local_db_path)
        if candidate.is_absolute():
            return candidate
        return REPO_ROOT / candidate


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
