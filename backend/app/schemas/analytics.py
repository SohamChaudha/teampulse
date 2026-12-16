"""Player and team deterministic cricket analytics schemas."""

from typing import Any
from pydantic import BaseModel, Field


class RecentPerformanceItem(BaseModel):
    """Single completed-match performance summary for a player."""

    match_id: str
    format: str
    start_time: str
    opponent_name: str
    result_type: str | None = None
    batting_status: str
    runs_scored: int
    balls_faced: int
    fours: int
    sixes: int
    dismissal_status: str | None = None
    bowling_status: str
    overs_bowled: str
    legal_deliveries: int
    runs_conceded: int
    wickets_taken: int
    catches: int
    run_outs: int
    stumpings: int


class PlayerAnalyticsResponse(BaseModel):
    """Comprehensive player analytics aggregated from completed matches and training."""

    player_id: str
    team_id: str
    full_name: str
    playing_role: str
    status: str
    is_archived: bool
    matches_played: int
    batting: dict[str, Any]
    bowling: dict[str, Any]
    fielding: dict[str, Any]
    format_breakdown: dict[str, dict[str, Any]]
    recent_form: dict[str, Any]
    recent_performances: list[RecentPerformanceItem] = Field(default_factory=list)
    attendance: dict[str, Any]


class LeaderboardEntryBatting(BaseModel):
    """Team batting leaderboard row."""

    player_id: str
    full_name: str
    playing_role: str
    matches: int
    innings_played: int
    runs: int
    balls_faced: int
    not_outs: int
    average: float | None = None
    strike_rate: float | None = None
    highest_score: int


class LeaderboardEntryBowling(BaseModel):
    """Team bowling leaderboard row."""

    player_id: str
    full_name: str
    playing_role: str
    matches: int
    innings_bowled: int
    overs_bowled: str
    legal_deliveries: int
    runs_conceded: int
    wickets: int
    economy: float | None = None
    bowling_average: float | None = None
    best_bowling: str | None = None


class TeamLeaderboardResponse(BaseModel):
    """Team batting and bowling leaderboards."""

    team_id: str
    batting: list[LeaderboardEntryBatting] = Field(default_factory=list)
    bowling: list[LeaderboardEntryBowling] = Field(default_factory=list)


class TeamAnalyticsResponse(BaseModel):
    """Deterministic team-wide cricket analytics summary."""

    team_id: str
    team_name: str
    total_players: int
    active_players: int
    injured_players: int
    inactive_players: int
    matches_played: int
    matches_won: int
    matches_lost: int
    matches_tied: int
    matches_drawn: int
    matches_no_result: int
    decided_matches: int
    win_percentage: float | None = None
    upcoming_matches: int
    upcoming_training_sessions: int
    training_attendance_summary: dict[str, Any]
    top_run_scorers: list[LeaderboardEntryBatting] = Field(default_factory=list)
    leading_wicket_takers: list[LeaderboardEntryBowling] = Field(default_factory=list)
