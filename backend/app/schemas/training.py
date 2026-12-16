"""Training session scheduling and attendance schemas."""

from datetime import datetime, timezone
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.domain import AttendanceStatus, SessionStatus, TrainingType


def _utc_iso(dt: datetime) -> str:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Datetime must include timezone information.")
    return dt.astimezone(timezone.utc).isoformat()


class TrainingSessionCreate(BaseModel):
    """Schedule a new training session."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=2, max_length=120)
    training_type: TrainingType
    coach_user_id: str | None = Field(default=None, max_length=64)
    venue: str = Field(min_length=2, max_length=150)
    start_time: datetime
    end_time: datetime
    description: str | None = Field(default=None, max_length=1000)
    participant_player_ids: list[str] | None = None

    @model_validator(mode="after")
    def validate_times(self) -> "TrainingSessionCreate":
        if self.start_time.tzinfo is None or self.end_time.tzinfo is None:
            raise ValueError("start_time and end_time must be timezone-aware.")
        if self.start_time >= self.end_time:
            raise ValueError("start_time must be strictly earlier than end_time.")
        return self

    def utc_start_iso(self) -> str:
        return _utc_iso(self.start_time)

    def utc_end_iso(self) -> str:
        return _utc_iso(self.end_time)


class TrainingSessionUpdate(BaseModel):
    """Update, complete, or cancel a training session."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=2, max_length=120)
    training_type: TrainingType | None = None
    coach_user_id: str | None = Field(default=None, max_length=64)
    venue: str | None = Field(default=None, min_length=2, max_length=150)
    start_time: datetime | None = None
    end_time: datetime | None = None
    status: SessionStatus | None = None
    description: str | None = Field(default=None, max_length=1000)
    participant_player_ids: list[str] | None = None


class TrainingSessionResponse(BaseModel):
    """Serialized training session response."""

    session_id: str
    team_id: str
    title: str
    training_type: TrainingType
    coach_user_id: str | None = None
    venue: str
    start_time: str
    end_time: str
    status: SessionStatus
    description: str | None = None
    scheduled_player_ids: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str


class AttendanceItemInput(BaseModel):
    """Single player attendance entry."""

    model_config = ConfigDict(extra="forbid")

    player_id: str = Field(min_length=1, max_length=64)
    status: AttendanceStatus
    remarks: str | None = Field(default=None, max_length=300)


class AttendanceBulkUpdate(BaseModel):
    """Mark attendance for one or more players in a session."""

    model_config = ConfigDict(extra="forbid")

    records: list[AttendanceItemInput] = Field(min_length=1, max_length=60)


class AttendanceRecordResponse(BaseModel):
    """Serialized session attendance record."""

    session_id: str
    player_id: str
    player_name: str | None = None
    team_id: str
    is_scheduled: bool
    status: AttendanceStatus
    remarks: str | None = None
    marked_by: str | None = None
    updated_at: str


class PlayerAttendanceHistoryItem(BaseModel):
    """Single session entry in a player's attendance history."""

    session_id: str
    title: str
    training_type: TrainingType
    venue: str
    start_time: str
    end_time: str
    session_status: SessionStatus
    is_scheduled: bool
    status: AttendanceStatus
    remarks: str | None = None


class PlayerAttendanceSummaryResponse(BaseModel):
    """Player attendance summary and session history."""

    player_id: str
    player_name: str
    summary: dict[str, Any]
    records: list[PlayerAttendanceHistoryItem]
