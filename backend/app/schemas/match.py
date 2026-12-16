"""Match scheduling, lifecycle, and response schemas."""

from datetime import datetime, timezone
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.domain import MatchFormat, MatchStatus, ResultType


def _ensure_utc_iso(dt: datetime) -> str:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Datetime must include an explicit timezone offset or UTC 'Z'.")
    return dt.astimezone(timezone.utc).isoformat()


class MatchCreate(BaseModel):
    """Schedule a new cricket match."""

    model_config = ConfigDict(extra="forbid")

    opponent_name: str = Field(min_length=2, max_length=120)
    opponent_team_id: str | None = Field(default=None, max_length=64)
    format: MatchFormat
    custom_overs: int | None = Field(default=None, ge=1, le=100)
    venue: str = Field(min_length=2, max_length=150)
    start_time: datetime
    end_time: datetime
    notes: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_schedule_fields(self) -> "MatchCreate":
        if self.start_time.tzinfo is None or self.end_time.tzinfo is None:
            raise ValueError("start_time and end_time must be timezone-aware.")
        if self.start_time >= self.end_time:
            raise ValueError("start_time must be strictly earlier than end_time.")
        if self.format == MatchFormat.CUSTOM and self.custom_overs is None:
            raise ValueError("custom_overs is required when format is Custom.")
        if self.format != MatchFormat.CUSTOM and self.custom_overs is not None:
            raise ValueError("custom_overs is only allowed when format is Custom.")
        return self

    def utc_start_iso(self) -> str:
        return _ensure_utc_iso(self.start_time)

    def utc_end_iso(self) -> str:
        return _ensure_utc_iso(self.end_time)


class MatchUpdate(BaseModel):
    """Update match schedule details, lifecycle status, or match result."""

    model_config = ConfigDict(extra="forbid")

    opponent_name: str | None = Field(default=None, min_length=2, max_length=120)
    opponent_team_id: str | None = Field(default=None, max_length=64)
    format: MatchFormat | None = None
    custom_overs: int | None = Field(default=None, ge=1, le=100)
    venue: str | None = Field(default=None, min_length=2, max_length=150)
    start_time: datetime | None = None
    end_time: datetime | None = None
    status: MatchStatus | None = None
    result_type: ResultType | None = None
    team_score: int | None = Field(default=None, ge=0)
    team_wickets: int | None = Field(default=None, ge=0, le=10)
    team_balls: int | None = Field(default=None, ge=0)
    opponent_score: int | None = Field(default=None, ge=0)
    opponent_wickets: int | None = Field(default=None, ge=0, le=10)
    opponent_balls: int | None = Field(default=None, ge=0)
    winning_margin: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)


class SquadMemberInput(BaseModel):
    """Player selection entry for a match squad."""

    model_config = ConfigDict(extra="forbid")

    player_id: str = Field(min_length=1, max_length=64)
    is_playing_xi: bool = True
    selection_role: str | None = Field(default=None, max_length=60)


class MatchSquadUpdate(BaseModel):
    """Replace the match squad selection."""

    model_config = ConfigDict(extra="forbid")

    members: list[SquadMemberInput] = Field(min_length=1, max_length=15)


class SquadMemberResponse(BaseModel):
    """Serialized squad member with basic player metadata."""

    match_id: str
    player_id: str
    full_name: str | None = None
    playing_role: str | None = None
    is_playing_xi: bool
    selection_role: str | None = None
    created_at: str


class MatchResponse(BaseModel):
    """Serialized cricket match representation."""

    match_id: str
    team_id: str
    opponent_name: str
    opponent_team_id: str | None = None
    sport_type: str
    format: MatchFormat
    custom_overs: int | None = None
    venue: str
    start_time: str
    end_time: str
    status: MatchStatus
    result_type: ResultType | None = None
    team_score: int | None = None
    team_wickets: int | None = None
    team_balls: int | None = None
    opponent_score: int | None = None
    opponent_wickets: int | None = None
    opponent_balls: int | None = None
    winning_margin: str | None = None
    notes: str | None = None
    created_at: str
    updated_at: str
