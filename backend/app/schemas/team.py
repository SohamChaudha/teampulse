"""Team management request and response schemas."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class TeamCreate(BaseModel):
    """Create a cricket team."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=100)
    club_or_academy: str | None = Field(default=None, max_length=120)
    sport_type: Literal["cricket"] = "cricket"
    age_group_or_division: str | None = Field(default=None, max_length=80)
    season: str | None = Field(default=None, max_length=40)
    manager_user_id: str | None = Field(default=None, max_length=64)
    coach_user_ids: list[str] = Field(default_factory=list)


class TeamUpdate(BaseModel):
    """Update cricket team metadata and coaching assignments."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=100)
    club_or_academy: str | None = Field(default=None, max_length=120)
    sport_type: Literal["cricket"] | None = None
    age_group_or_division: str | None = Field(default=None, max_length=80)
    season: str | None = Field(default=None, max_length=40)
    manager_user_id: str | None = Field(default=None, max_length=64)
    coach_user_ids: list[str] = Field(default_factory=list)
    coach_user_ids: list[str] | None = None


class TeamResponse(BaseModel):
    """Serialized cricket team representation."""

    team_id: str
    name: str
    club_or_academy: str | None = None
    sport_type: str
    age_group_or_division: str | None = None
    manager_user_id: str
    coach_user_ids: list[str] = Field(default_factory=list)
    season: str | None = None
    created_at: str
    updated_at: str
