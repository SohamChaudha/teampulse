"""Pydantic schemas for persistent training plans, revisions, approvals, and scheduling."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.domain import TrainingPlanScope, TrainingPlanStatus, TrainingType
from app.schemas.analysis import TrainingActivityItem
from app.schemas.training import TrainingSessionResponse


class TrainingPlanCreate(BaseModel):
    """Create or save a draft cricket training plan."""

    model_config = ConfigDict(extra="forbid")

    target_type: Literal["player", "group"] = "player"
    player_id: str | None = Field(default=None, max_length=64)
    target_player_ids: list[str] = Field(default_factory=list, max_length=30)
    title: str = Field(min_length=3, max_length=140)
    plan_scope: TrainingPlanScope = TrainingPlanScope.WEEKLY
    duration_days: int = Field(default=7, ge=1, le=28)
    match_format: str | None = Field(default=None, max_length=20)
    analysis_period_start: str | None = Field(default=None, max_length=64)
    analysis_period_end: str | None = Field(default=None, max_length=64)
    objectives: str = Field(min_length=3, max_length=600)
    evidence_snapshot: dict[str, Any] = Field(default_factory=dict)
    activities: list[TrainingActivityItem] = Field(min_length=1, max_length=10)
    baseline_metrics: dict[str, Any] = Field(default_factory=dict)
    source: Literal["ai_generated", "manual"] = "manual"

    @model_validator(mode="after")
    def validate_targets_and_duration(self) -> "TrainingPlanCreate":
        if self.target_type == "player":
            if not self.player_id or not self.player_id.strip():
                raise ValueError("player_id is required when target_type is 'player'.")
        elif not self.target_player_ids:
            raise ValueError("target_player_ids must contain at least one player for a group plan.")

        if self.plan_scope == TrainingPlanScope.SINGLE_SESSION and self.duration_days != 1:
            raise ValueError("single_session plans must have duration_days=1.")
        if self.plan_scope == TrainingPlanScope.WEEKLY and self.duration_days != 7:
            raise ValueError("weekly plans must have duration_days=7.")
        return self


class TrainingPlanUpdate(BaseModel):
    """Adjust draft or approved training plan objectives, duration, targets, or activities."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=3, max_length=140)
    duration_days: int | None = Field(default=None, ge=1, le=28)
    objectives: str | None = Field(default=None, min_length=3, max_length=600)
    target_player_ids: list[str] | None = Field(default=None, max_length=30)
    activities: list[TrainingActivityItem] | None = Field(default=None, min_length=1, max_length=10)


class TrainingPlanScheduleRequest(BaseModel):
    """Schedule an approved/active training plan activity into a real training session."""

    model_config = ConfigDict(extra="forbid")

    activity_index: int = Field(default=0, ge=0)
    title: str | None = Field(default=None, min_length=2, max_length=120)
    training_type: TrainingType | None = None
    coach_user_id: str | None = Field(default=None, max_length=64)
    venue: str = Field(min_length=2, max_length=150)
    start_time: datetime
    end_time: datetime | None = None
    description: str | None = Field(default=None, max_length=1000)
    participant_player_ids: list[str] | None = None

    @model_validator(mode="after")
    def validate_datetimes(self) -> "TrainingPlanScheduleRequest":
        if self.start_time.tzinfo is None or self.start_time.utcoffset() is None:
            raise ValueError("start_time must be timezone-aware.")
        if self.end_time is not None:
            if self.end_time.tzinfo is None or self.end_time.utcoffset() is None:
                raise ValueError("end_time must be timezone-aware.")
            if self.start_time >= self.end_time:
                raise ValueError("start_time must be strictly earlier than end_time.")
        return self


class TrainingPlanLinkedSessionInfo(BaseModel):
    """Summary of a training session scheduled from a training plan."""

    session_id: str
    activity_index: int
    session_title: str
    training_type: str
    venue: str
    start_time: str
    end_time: str
    session_status: str
    created_at: str


class TrainingPlanResponse(BaseModel):
    """Serialized training plan with approval metadata and scheduled session links."""

    plan_id: str
    team_id: str
    target_type: str
    player_id: str | None = None
    target_player_ids: list[str] = Field(default_factory=list)
    title: str
    plan_scope: TrainingPlanScope
    duration_days: int
    match_format: str | None = None
    analysis_period_start: str | None = None
    analysis_period_end: str | None = None
    objectives: str
    evidence_snapshot: dict[str, Any] = Field(default_factory=dict)
    activities: list[TrainingActivityItem] = Field(default_factory=list)
    baseline_metrics: dict[str, Any] = Field(default_factory=dict)
    status: TrainingPlanStatus
    source: str
    version: int
    created_by: str
    approved_by: str | None = None
    approved_at: str | None = None
    created_at: str
    updated_at: str
    linked_session_ids: list[str] = Field(default_factory=list)
    linked_sessions: list[TrainingPlanLinkedSessionInfo] = Field(default_factory=list)


class TrainingPlanScheduleResponse(BaseModel):
    """Combined response returning the updated plan and newly scheduled training session."""

    plan: TrainingPlanResponse
    session: TrainingSessionResponse


class MetricDeltaItem(BaseModel):
    """Descriptive baseline vs post-plan metric comparison without spurious causation."""

    metric_name: str
    baseline_value: float | None = None
    post_plan_value: float | None = None
    delta: float | None = None
    direction: str  # "improved" | "declined" | "unchanged" | "insufficient_data"
    note: str


class PlanExecutionSummary(BaseModel):
    """Training session completion and attendance summary linked to a training plan."""

    linked_sessions_total: int = 0
    linked_sessions_completed: int = 0
    linked_sessions_scheduled: int = 0
    linked_sessions_cancelled: int = 0
    attendance_eligible_sessions: int = 0
    present_count: int = 0
    absent_count: int = 0
    excused_count: int = 0
    not_recorded_count: int = 0
    attendance_percentage: float | None = None


class PlayerPlanProgressSummary(BaseModel):
    """Baseline vs post-plan cricket metrics and attendance for one targeted player."""

    player_id: str
    full_name: str
    playing_role: str
    evaluated_format: str | None = None
    baseline_matches: int = 0
    post_plan_matches: int = 0
    post_plan_innings_batted: int = 0
    post_plan_innings_bowled: int = 0
    post_plan_sufficiency: str
    insufficient_post_plan_data: bool = True
    baseline_snapshot: dict[str, Any] = Field(default_factory=dict)
    post_plan_snapshot: dict[str, Any] = Field(default_factory=dict)
    metric_deltas: list[MetricDeltaItem] = Field(default_factory=list)
    training_execution: PlanExecutionSummary


class TrainingPlanProgressReport(BaseModel):
    """Comprehensive progress report comparing baseline evidence against post-plan outcomes."""

    plan_id: str
    team_id: str
    title: str
    plan_status: TrainingPlanStatus
    target_type: str
    evaluated_format: str | None = None
    plan_anchor_time: str
    evaluation_end_time: str | None = None
    overall_insufficient_data: bool = True
    player_progress: list[PlayerPlanProgressSummary] = Field(default_factory=list)
    observations: list[str] = Field(default_factory=list)
    disclaimers: list[str] = Field(default_factory=list)


class PlayerImprovementSummary(BaseModel):
    """Player-centric progress summary across linked training plans and recent windows."""

    player_id: str
    team_id: str
    full_name: str
    playing_role: str
    evaluated_format: str | None = None
    active_or_completed_plans_count: int = 0
    latest_plan_progress: TrainingPlanProgressReport | None = None
    recent_vs_baseline_deltas: list[MetricDeltaItem] = Field(default_factory=list)
    recent_matches_analyzed: int = 0
    insufficient_data: bool = True
    observations: list[str] = Field(default_factory=list)
    disclaimers: list[str] = Field(default_factory=list)
