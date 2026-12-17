"""Internal domain entities and enumerations for TeamPulse."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class UserRole(StrEnum):
    """Supported application roles."""

    ADMIN = "admin"
    MANAGER = "manager"
    COACH = "coach"
    PLAYER = "player"


class PlayingRole(StrEnum):
    """Cricket playing roles."""

    BATSMAN = "batsman"
    BOWLER = "bowler"
    ALL_ROUNDER = "all_rounder"
    WICKET_KEEPER = "wicket_keeper"


class PlayerStatus(StrEnum):
    """Player squad availability status."""

    ACTIVE = "active"
    INJURED = "injured"
    INACTIVE = "inactive"


class MatchFormat(StrEnum):
    """Supported cricket match formats."""

    T10 = "T10"
    T20 = "T20"
    ODI = "ODI"
    TEST = "Test"
    CUSTOM = "Custom"


class MatchStatus(StrEnum):
    """Cricket match lifecycle states."""

    SCHEDULED = "scheduled"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    POSTPONED = "postponed"


class ResultType(StrEnum):
    """Match outcome classifications."""

    WIN = "win"
    LOSS = "loss"
    DRAW = "draw"
    TIE = "tie"
    NO_RESULT = "no_result"


class BattingStatus(StrEnum):
    """Player batting participation states."""

    NOT_BATTED = "not_batted"
    BATTED = "batted"
    DNB = "dnb"
    ABSENT_HURT = "absent_hurt"


class DismissalStatus(StrEnum):
    """Cricket dismissal types."""

    NOT_OUT = "not_out"
    BOWLED = "bowled"
    CAUGHT = "caught"
    LBW = "lbw"
    RUN_OUT = "run_out"
    STUMPED = "stumped"
    HIT_WICKET = "hit_wicket"
    RETIRED_HURT = "retired_hurt"
    RETIRED_OUT = "retired_out"
    OTHER = "other"


class BowlingStatus(StrEnum):
    """Player bowling participation states."""

    DID_NOT_BOWL = "did_not_bowl"
    BOWLED = "bowled"


class TrainingType(StrEnum):
    """Supported cricket training session types."""

    BATTING = "batting"
    BOWLING = "bowling"
    FIELDING = "fielding"
    FITNESS = "fitness"
    WICKETKEEPING = "wicketkeeping"
    GENERAL_PRACTICE = "general_practice"


class SessionStatus(StrEnum):
    """Training session lifecycle states."""

    SCHEDULED = "scheduled"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class AttendanceStatus(StrEnum):
    """Training attendance states."""

    PRESENT = "present"
    ABSENT = "absent"
    EXCUSED = "excused"
    NOT_RECORDED = "not_recorded"


def default_career_summary() -> dict[str, int | float]:
    """Return initialized cricket career statistics summary."""
    return {
        "matches": 0,
        "runs": 0,
        "balls_faced": 0,
        "fours": 0,
        "sixes": 0,
        "not_outs": 0,
        "overs_bowled": 0.0,
        "wickets": 0,
        "runs_conceded": 0,
        "catches": 0,
    }


@dataclass
class UserRecord:
    """Domain representation of an application user."""

    user_id: str
    email: str
    full_name: str
    password_hash: str
    role: UserRole
    team_ids: list[str] = field(default_factory=list)
    player_id: str | None = None
    is_active: bool = True
    token_version: int = 1
    created_at: str = ""
    updated_at: str = ""


@dataclass
class RefreshSessionRecord:
    """Domain representation of a tracked refresh token."""

    jti: str
    user_id: str
    expires_at: int
    revoked: bool = False
    token_version: int = 1
    created_at: str = ""


@dataclass
class TeamRecord:
    """Domain representation of a cricket team."""

    team_id: str
    name: str
    club_or_academy: str | None
    sport_type: str
    age_group_or_division: str | None
    manager_user_id: str
    coach_user_ids: list[str] = field(default_factory=list)
    season: str | None = None
    created_at: str = ""
    updated_at: str = ""


@dataclass
class PlayerRecord:
    """Domain representation of a cricket player profile."""

    player_id: str
    team_id: str
    full_name: str
    playing_role: PlayingRole
    status: PlayerStatus = PlayerStatus.ACTIVE
    linked_user_id: str | None = None
    sport_type: str = "cricket"
    jersey_number: int | None = None
    date_of_birth: str | None = None
    batting_style: str | None = None
    bowling_style: str | None = None
    career_summary: dict[str, Any] = field(default_factory=default_career_summary)
    is_archived: bool = False
    archived_at: str | None = None
    created_at: str = ""
    updated_at: str = ""


@dataclass
class MatchRecord:
    """Domain representation of a cricket match."""

    match_id: str
    team_id: str
    opponent_name: str
    format: MatchFormat
    venue: str
    start_time: str
    end_time: str
    opponent_team_id: str | None = None
    sport_type: str = "cricket"
    custom_overs: int | None = None
    status: MatchStatus = MatchStatus.SCHEDULED
    result_type: ResultType | None = None
    team_score: int | None = None
    team_wickets: int | None = None
    team_balls: int | None = None
    opponent_score: int | None = None
    opponent_wickets: int | None = None
    opponent_balls: int | None = None
    winning_margin: str | None = None
    notes: str | None = None
    created_at: str = ""
    updated_at: str = ""


@dataclass
class MatchSquadRecord:
    """Domain representation of a player selected for a match squad."""

    match_id: str
    player_id: str
    is_playing_xi: bool = True
    selection_role: str | None = None
    created_at: str = ""


@dataclass
class MatchPerformanceRecord:
    """Combined batting, bowling, and fielding performance for one player innings."""

    performance_id: str
    match_id: str
    player_id: str
    team_id: str
    innings_number: int = 1
    batting_status: BattingStatus = BattingStatus.NOT_BATTED
    runs_scored: int = 0
    balls_faced: int = 0
    fours: int = 0
    sixes: int = 0
    dismissal_status: DismissalStatus | None = None
    bowling_status: BowlingStatus = BowlingStatus.DID_NOT_BOWL
    legal_deliveries: int = 0
    runs_conceded: int = 0
    wickets_taken: int = 0
    maidens: int = 0
    catches: int = 0
    run_outs: int = 0
    stumpings: int = 0
    created_at: str = ""
    updated_at: str = ""


@dataclass
class TrainingSessionRecord:
    """Domain representation of a cricket training session."""

    session_id: str
    team_id: str
    title: str
    training_type: TrainingType
    venue: str
    start_time: str
    end_time: str
    coach_user_id: str | None = None
    status: SessionStatus = SessionStatus.SCHEDULED
    description: str | None = None
    created_at: str = ""
    updated_at: str = ""


@dataclass
class TrainingAttendanceRecord:
    """Scheduled participation and post-session attendance for a training session."""

    session_id: str
    player_id: str
    team_id: str
    is_scheduled: bool = True
    status: AttendanceStatus = AttendanceStatus.NOT_RECORDED
    remarks: str | None = None
    marked_by: str | None = None
    updated_at: str = ""


class PendingActionStatus(StrEnum):
    """Lifecycle states for confirmation-gated AI actions."""

    PENDING = "pending"
    EXECUTING = "executing"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    EXPIRED = "expired"
    FAILED = "failed"


@dataclass
class AiConversationRecord:
    """User- and team-scoped AI conversation metadata."""

    conversation_id: str
    user_id: str
    team_id: str
    title: str
    timezone: str = "UTC"
    created_at: str = ""
    updated_at: str = ""
    expires_at: str = ""
    is_deleted: bool = False


@dataclass
class AiMessageRecord:
    """Persisted AI chat message and optional structured tool payload."""

    message_id: str
    conversation_id: str
    role: str
    content: str
    structured_data: dict[str, Any] | None = None
    action_id: str | None = None
    created_at: str = ""


@dataclass
class AiPendingActionRecord:
    """Confirmation-gated pending mutation proposed by the AI assistant."""

    action_id: str
    conversation_id: str
    user_id: str
    team_id: str
    action_type: str
    summary: str
    payload: dict[str, Any]
    status: PendingActionStatus = PendingActionStatus.PENDING
    idempotency_key: str = ""
    created_at: str = ""
    expires_at: str = ""
    resolved_at: str | None = None
    result: dict[str, Any] | None = None
    error_message: str | None = None


class EvidenceSufficiency(StrEnum):
    """Confidence tier determined strictly by sample size."""

    INSUFFICIENT = "insufficient"
    LOW_CONFIDENCE = "low_confidence"
    SUFFICIENT = "sufficient"


class TrainingPlanStatus(StrEnum):
    """Lifecycle states for saved and approved training plans."""

    DRAFT = "draft"
    APPROVED = "approved"
    ACTIVE = "active"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class TrainingPlanScope(StrEnum):
    """Supported duration scopes for training plans."""

    SINGLE_SESSION = "single_session"
    WEEKLY = "weekly"
    CUSTOM = "custom"


@dataclass
class TrainingPlanRecord:
    """Persisted training plan with baseline evidence snapshot and approval metadata."""

    plan_id: str
    team_id: str
    target_type: str
    title: str
    plan_scope: TrainingPlanScope
    duration_days: int
    objectives: str
    created_by: str
    player_id: str | None = None
    target_player_ids: list[str] = field(default_factory=list)
    match_format: str | None = None
    analysis_period_start: str | None = None
    analysis_period_end: str | None = None
    evidence_snapshot: dict[str, Any] = field(default_factory=dict)
    activities: list[dict[str, Any]] = field(default_factory=list)
    baseline_metrics: dict[str, Any] = field(default_factory=dict)
    status: TrainingPlanStatus = TrainingPlanStatus.DRAFT
    source: str = "ai_generated"
    version: int = 1
    approved_by: str | None = None
    approved_at: str | None = None
    created_at: str = ""
    updated_at: str = ""
    linked_session_ids: list[str] = field(default_factory=list)
