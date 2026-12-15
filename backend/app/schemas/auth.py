"""Authentication and user schemas with strict mass-assignment protection."""

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.domain import UserRole


class RegisterRequest(BaseModel):
    """Public registration payload; role cannot be supplied by the client."""

    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    """Login credentials payload."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserPublic(BaseModel):
    """Public user metadata (never includes password hashes)."""

    user_id: str
    email: str
    full_name: str
    role: UserRole
    team_ids: list[str]
    player_id: str | None = None
    is_active: bool


class AuthResponse(BaseModel):
    """Response returned on successful login or session refresh."""

    user: UserPublic


class StatusMessage(BaseModel):
    """Generic status confirmation payload."""

    status: str
    detail: str | None = None
