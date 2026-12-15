"""Cricket player request and response schemas."""

from datetime import date
from typing import Any
from pydantic import BaseModel, ConfigDict, Field

from app.models.domain import PlayerStatus, PlayingRole


class PlayerCreate(BaseModel):
    """Create a new cricket player inside a team."""

    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=2, max_length=100)
    jersey_number: int | None = Field(default=None, ge=0, le=999)
    date_of_birth: date | None = None
    playing_role: PlayingRole
    batting_style: str | None = Field(default=None, max_length=60)
    bowling_style: str | None = Field(default=None, max_length=60)
    status: PlayerStatus = PlayerStatus.ACTIVE
    linked_user_id: str | None = Field(default=None, max_length=64)


class PlayerUpdate(BaseModel):
    """Update player profile or availability status."""

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=2, max_length=100)
    jersey_number: int | None = Field(default=None, ge=0, le=999)
    date_of_birth: date | None = None
    playing_role: PlayingRole | None = None
    batting_style: str | None = Field(default=None, max_length=60)
    bowling_style: str | None = Field(default=None, max_length=60)
    status: PlayerStatus | None = None
    linked_user_id: str | None = Field(default=None, max_length=64)


class PlayerResponse(BaseModel):
    """Serialized cricket player profile."""

    player_id: str
    team_id: str
    linked_user_id: str | None = None
    sport_type: str
    full_name: str
    jersey_number: int | None = None
    date_of_birth: str | None = None
    playing_role: PlayingRole
    batting_style: str | None = None
    bowling_style: str | None = None
    status: PlayerStatus
    career_summary: dict[str, Any]
    created_at: str
    updated_at: str


class PlayerListResponse(BaseModel):
    """Paginated squad roster response."""

    items: list[PlayerResponse]
    total: int
    limit: int
    offset: int
