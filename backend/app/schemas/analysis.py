"""Validated Pydantic schemas for Phase 6 deterministic cricket analysis engine."""

from typing import Any
from pydantic import BaseModel, ConfigDict, Field

from app.models.domain import EvidenceSufficiency


class AnalysisPeriodSummary(BaseModel):
    """Metadata describing the evaluated match/training window and limitations."""

    start_date: str | None = None
    end_date: str | None = None
    evaluated_format: str | None = None
    format_separated: bool = True
    available_formats: list[str] = Field(default_factory=list)
    recent_window_matches: int = 5
    total_completed_matches: int = 0
    caveats: list[str] = Field(default_factory=list)


class BattingAnalysis(BaseModel):
    """Deterministic batting metrics, consistency, recent vs baseline, and sufficiency."""

    matches_played: int = 0
    innings_played: int = 0
    not_outs: int = 0
    dismissals: int = 0
    total_runs: int = 0
    balls_faced: int = 0
    batting_average: float | None = None
    strike_rate: float | None = None
    highest_score: int = 0
    half_centuries: int = 0
    centuries: int = 0
    ducks: int = 0
    total_fours: int = 0
    total_sixes: int = 0
    total_boundaries: int = 0
    boundary_percentage: float | None = None
    consistency: dict[str, Any] = Field(default_factory=dict)
    recent_window: dict[str, Any] = Field(default_factory=dict)
    baseline_window: dict[str, Any] | None = None
    trends: dict[str, Any] = Field(default_factory=dict)
    evidence_sufficiency: EvidenceSufficiency = EvidenceSufficiency.INSUFFICIENT


class BowlingAnalysis(BaseModel):
    """Deterministic bowling metrics, consistency, recent vs baseline, and sufficiency."""

    innings_bowled: int = 0
    legal_deliveries: int = 0
    overs_bowled: str = "0.0"
    maidens: int = 0
    runs_conceded: int = 0
    total_wickets: int = 0
    economy_rate: float | None = None
    bowling_average: float | None = None
    bowling_strike_rate: float | None = None
    best_bowling: str | None = None
    consistency: dict[str, Any] = Field(default_factory=dict)
    recent_window: dict[str, Any] = Field(default_factory=dict)
    baseline_window: dict[str, Any] | None = None
    trends: dict[str, Any] = Field(default_factory=dict)
    evidence_sufficiency: EvidenceSufficiency = EvidenceSufficiency.INSUFFICIENT


class FieldingAnalysis(BaseModel):
    """Recorded fielding and wicketkeeping contributions."""

    matches_played: int = 0
    catches: int = 0
    run_outs: int = 0
    stumpings: int = 0
    total_dismissals: int = 0
    dismissals_per_match: float | None = None
    trends: dict[str, Any] = Field(default_factory=dict)
    note: str = (
        "Catch success rates are omitted because dropped-catch and chance opportunities are not recorded."
    )


class TrainingAnalysis(BaseModel):
    """Training attendance rates, trends, participation breakdown, and player availability."""

    availability_status: str
    overall_summary: dict[str, Any] = Field(default_factory=dict)
    recent_summary: dict[str, Any] = Field(default_factory=dict)
    baseline_summary: dict[str, Any] = Field(default_factory=dict)
    attendance_delta_pct: float | None = None
    participation_by_type: dict[str, dict[str, int]] = Field(default_factory=dict)
    evidence_sufficiency: EvidenceSufficiency = EvidenceSufficiency.INSUFFICIENT
    note: str = (
        "Training attendance reflects session participation only and does not directly measure training effectiveness."
    )


class FormatBreakdownEntry(BaseModel):
    """Separated batting, bowling, and fielding summary for a single match format."""

    match_format: str
    matches_played: int
    batting: dict[str, Any]
    bowling: dict[str, Any]
    fielding: dict[str, Any]


class DeterministicPlayerAnalysis(BaseModel):
    """Validated deterministic player analysis report for Phase 6 coaching & UI."""

    player_id: str
    team_id: str
    full_name: str
    playing_role: str
    status: str
    is_archived: bool
    analysis_period: AnalysisPeriodSummary
    overall_sufficiency: EvidenceSufficiency
    insufficient_data: bool
    batting: BattingAnalysis
    bowling: BowlingAnalysis
    fielding: FieldingAnalysis
    training: TrainingAnalysis
    format_breakdown: dict[str, FormatBreakdownEntry] = Field(default_factory=dict)


class StructuredFinding(BaseModel):
    """Evidence-backed strength, weakness, or trend observation strictly grounded in metrics."""

    finding_id: str
    polarity: str  # "strength" | "weakness" | "observation"
    category: str
    title: str
    supporting_metrics: dict[str, Any]
    analysis_period: str
    sample_size: int
    evidence_sufficiency: EvidenceSufficiency
    measured_facts: str
    statistical_observation: str
    possible_explanation: str
    suggested_improvement_area: str


class PlayerAssessmentReport(BaseModel):
    """Complete evidence-based player assessment pairing deterministic findings and safe explanation."""

    player_id: str
    team_id: str
    full_name: str
    playing_role: str
    status: str
    evaluated_format: str | None = None
    overall_sufficiency: EvidenceSufficiency
    insufficient_data: bool
    insufficient_data_reason: str | None = None
    strengths: list[StructuredFinding] = Field(default_factory=list)
    weaknesses: list[StructuredFinding] = Field(default_factory=list)
    observations: list[StructuredFinding] = Field(default_factory=list)
    coaching_narrative: str
    narrative_source: str  # "gemini" | "deterministic"
    disclaimers: list[str] = Field(default_factory=list)
    analysis: DeterministicPlayerAnalysis


class TrainingActivityItem(BaseModel):
    """Structured activity inside a personalized cricket training plan."""

    training_objective: str = Field(min_length=3, max_length=240)
    training_type: str
    drill_name: str = Field(min_length=3, max_length=140)
    drill_description: str = Field(min_length=5, max_length=600)
    duration_minutes: int = Field(ge=15, le=180)
    intensity: str  # "low" | "moderate" | "high"
    reason_for_recommendation: str = Field(min_length=5, max_length=400)
    supporting_evidence: str = Field(min_length=3, max_length=400)
    measurable_improvement_target: str = Field(min_length=5, max_length=300)
    recovery_notes: str = Field(min_length=5, max_length=300)


class TrainingRecommendationDraft(BaseModel):
    """Draft training recommendation output grounded in evidence and injury status."""

    player_id: str
    team_id: str
    full_name: str
    playing_role: str
    player_status: str
    title: str
    plan_scope: str
    duration_days: int
    match_format: str | None = None
    analysis_period_start: str | None = None
    analysis_period_end: str | None = None
    objectives: str
    injury_caution: bool = False
    clearance_required: bool = False
    exploratory_only: bool = False
    evidence_sufficiency: EvidenceSufficiency
    existing_upcoming_sessions_count: int = 0
    evidence_snapshot: dict[str, Any] = Field(default_factory=dict)
    baseline_metrics: dict[str, Any] = Field(default_factory=dict)
    activities: list[TrainingActivityItem] = Field(default_factory=list)
    generation_source: str  # "gemini" | "deterministic"
    disclaimers: list[str] = Field(default_factory=list)
    status: str = "draft"


class TeamRecentMatchSummary(BaseModel):
    """Completed match summary included in team performance analysis."""

    match_id: str
    format: str
    opponent_name: str
    venue: str
    start_time: str
    result_type: str | None = None
    team_score: int | None = None
    team_wickets: int | None = None
    opponent_score: int | None = None
    opponent_wickets: int | None = None


class TeamAnalysisReport(BaseModel):
    """Deterministic team performance analysis grounded in completed matches and attendance."""

    team_id: str
    team_name: str
    evaluated_format: str | None = None
    format_separated: bool = True
    available_formats: list[str] = Field(default_factory=list)
    matches_analyzed: int = 0
    recent_window_matches: int = 5
    outcomes: dict[str, Any] = Field(default_factory=dict)
    recent_results: list[TeamRecentMatchSummary] = Field(default_factory=list)
    batting_totals: dict[str, Any] = Field(default_factory=dict)
    bowling_totals: dict[str, Any] = Field(default_factory=dict)
    fielding_totals: dict[str, int] = Field(default_factory=dict)
    player_contributions: dict[str, Any] = Field(default_factory=dict)
    training_attendance_trends: dict[str, Any] = Field(default_factory=dict)
    format_breakdown: dict[str, FormatBreakdownEntry] = Field(default_factory=dict)
    team_strengths: list[str] = Field(default_factory=list)
    improvement_areas: list[str] = Field(default_factory=list)
    coaching_recommendations: list[str] = Field(default_factory=list)
    insufficient_data: bool = False
    caveats: list[str] = Field(default_factory=list)


class TeamInsightsRequest(BaseModel):
    """Request payload for POST /api/v1/ai/teams/{team_id}/insights."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=3, max_length=500)
    match_format: str | None = Field(default=None, max_length=20)
    start_date: str | None = Field(default=None, max_length=64)
    end_date: str | None = Field(default=None, max_length=64)
    recent_matches: int = Field(default=5, ge=2, le=20)


class TeamInsightsResponse(BaseModel):
    """Evidence-grounded AI team coaching insight response."""

    team_id: str
    team_name: str
    question: str
    summary: str
    generation_source: str  # "gemini" | "deterministic"
    analysis: TeamAnalysisReport


class PlayerComparisonRequest(BaseModel):
    """Compare 2 to 5 players of the same team in a consistent match format and period."""

    model_config = ConfigDict(extra="forbid")

    player_ids: list[str] = Field(min_length=2, max_length=5)
    match_format: str | None = Field(default=None, max_length=20)
    start_date: str | None = Field(default=None, max_length=64)
    end_date: str | None = Field(default=None, max_length=64)
    recent_matches: int = Field(default=5, ge=2, le=20)


class ComparedPlayerSummary(BaseModel):
    """Normalized comparison snapshot for one player."""

    player_id: str
    full_name: str
    playing_role: str
    status: str
    matches_played: int
    innings_batted: int
    innings_bowled: int
    evidence_sufficiency: EvidenceSufficiency
    batting: dict[str, Any]
    bowling: dict[str, Any]
    fielding: dict[str, Any]
    recent_batting: dict[str, Any]
    recent_bowling: dict[str, Any]
    attendance_percentage: float | None = None
    eligible_training_sessions: int = 0


class PlayerComparisonReport(BaseModel):
    """Side-by-side comparison report without automated drop/select decisions."""

    team_id: str
    team_name: str
    evaluated_format: str | None = None
    format_separated: bool = True
    start_date: str | None = None
    end_date: str | None = None
    players: list[ComparedPlayerSummary]
    role_mismatch_warning: bool = False
    sample_size_mismatch_warning: bool = False
    caveats: list[str] = Field(default_factory=list)
    coaching_notes: list[str] = Field(default_factory=list)


class PlayerAnalyzeRequest(BaseModel):
    """Request parameters for POST /api/v1/ai/players/{player_id}/analyze."""

    model_config = ConfigDict(extra="forbid")

    match_format: str | None = Field(default=None, max_length=20)
    plan_scope: str = Field(default="weekly", max_length=32)
    duration_days: int | None = Field(default=None, ge=1, le=28)
    coach_objectives: str | None = Field(default=None, max_length=400)
    recent_matches: int = Field(default=5, ge=2, le=20)


class PlayerAnalyzeResponse(BaseModel):
    """Combined Phase 6 assessment and draft training recommendation preview."""

    assessment: PlayerAssessmentReport
    draft_recommendation: TrainingRecommendationDraft
