"""Cricket match performance and statistics endpoints."""

from fastapi import APIRouter, Depends, Query

from app.dependencies.auth import get_current_user, require_csrf, require_roles
from app.dependencies.repositories import (
    get_match_repository,
    get_performance_repository,
    get_player_repository,
    get_team_repository,
    get_training_repository,
)
from app.models.domain import MatchFormat, UserRecord, UserRole
from app.repositories.base import (
    MatchRepository,
    PerformanceRepository,
    PlayerRepository,
    TeamRepository,
    TrainingRepository,
)
from app.schemas.analysis import PlayerComparisonReport, PlayerComparisonRequest
from app.schemas.analytics import (
    PlayerAnalyticsResponse,
    TeamAnalyticsResponse,
    TeamLeaderboardResponse,
)
from app.schemas.performance import PerformanceResponse, PerformanceUpsertRequest
from app.services.analysis_engine import AnalysisEngineService
from app.services.analytics_service import AnalyticsService
from app.services.performance_service import PerformanceService
from app.services.player_comparison_service import PlayerComparisonService

router = APIRouter(tags=["Statistics"])


def get_performance_service(
    perf_repo: PerformanceRepository = Depends(get_performance_repository),
    match_repo: MatchRepository = Depends(get_match_repository),
    player_repo: PlayerRepository = Depends(get_player_repository),
    team_repo: TeamRepository = Depends(get_team_repository),
) -> PerformanceService:
    """Provide PerformanceService instance."""
    return PerformanceService(
        perf_repo=perf_repo,
        match_repo=match_repo,
        player_repo=player_repo,
        team_repo=team_repo,
    )


def get_analytics_service(
    perf_repo: PerformanceRepository = Depends(get_performance_repository),
    match_repo: MatchRepository = Depends(get_match_repository),
    player_repo: PlayerRepository = Depends(get_player_repository),
    team_repo: TeamRepository = Depends(get_team_repository),
    training_repo: TrainingRepository = Depends(get_training_repository),
) -> AnalyticsService:
    """Provide AnalyticsService instance."""
    return AnalyticsService(
        perf_repo=perf_repo,
        match_repo=match_repo,
        player_repo=player_repo,
        team_repo=team_repo,
        training_repo=training_repo,
    )


def get_player_comparison_service(
    perf_repo: PerformanceRepository = Depends(get_performance_repository),
    player_repo: PlayerRepository = Depends(get_player_repository),
    team_repo: TeamRepository = Depends(get_team_repository),
    training_repo: TrainingRepository = Depends(get_training_repository),
) -> PlayerComparisonService:
    """Provide PlayerComparisonService instance."""
    engine = AnalysisEngineService(
        perf_repo=perf_repo,
        player_repo=player_repo,
        team_repo=team_repo,
        training_repo=training_repo,
    )
    return PlayerComparisonService(
        analysis_engine=engine,
        player_repo=player_repo,
        team_repo=team_repo,
    )


@router.get("/matches/{match_id}/stats", response_model=list[PerformanceResponse])
def get_match_scorecard(
    match_id: str,
    current_user: UserRecord = Depends(get_current_user),
    service: PerformanceService = Depends(get_performance_service),
) -> list[PerformanceResponse]:
    """Retrieve batting, bowling, and fielding scorecard for a match."""
    return service.get_match_scorecard(match_id, current_user=current_user)


@router.put(
    "/matches/{match_id}/stats/{player_id}",
    response_model=PerformanceResponse,
    dependencies=[Depends(require_csrf)],
)
def upsert_match_player_stats(
    match_id: str,
    player_id: str,
    payload: PerformanceUpsertRequest,
    current_user: UserRecord = Depends(
        require_roles(UserRole.ADMIN, UserRole.MANAGER, UserRole.COACH)
    ),
    service: PerformanceService = Depends(get_performance_service),
) -> PerformanceResponse:
    """Record or update a player's single-innings match statistics."""
    return service.upsert_match_performance(
        match_id, player_id, payload, current_user=current_user
    )


@router.get("/players/{player_id}/stats", response_model=PlayerAnalyticsResponse)
def get_player_stats(
    player_id: str,
    match_format: MatchFormat | None = Query(default=None, alias="format"),
    start_date: str | None = Query(default=None, max_length=64),
    end_date: str | None = Query(default=None, max_length=64),
    recent_innings: int = Query(default=5, ge=1, le=25),
    current_user: UserRecord = Depends(get_current_user),
    service: AnalyticsService = Depends(get_analytics_service),
) -> PlayerAnalyticsResponse:
    """Get deterministic player career, format-specific, recent-form, and attendance analytics."""
    return service.get_player_analytics(
        player_id,
        current_user=current_user,
        match_format=str(match_format) if match_format else None,
        start_date=start_date,
        end_date=end_date,
        recent_innings=recent_innings,
    )


@router.get("/teams/{team_id}/stats/leaderboard", response_model=TeamLeaderboardResponse)
def get_team_leaderboard(
    team_id: str,
    match_format: MatchFormat | None = Query(default=None, alias="format"),
    start_date: str | None = Query(default=None, max_length=64),
    end_date: str | None = Query(default=None, max_length=64),
    current_user: UserRecord = Depends(get_current_user),
    service: AnalyticsService = Depends(get_analytics_service),
) -> TeamLeaderboardResponse:
    """Get team batting and bowling leaderboards."""
    return service.get_team_leaderboard(
        team_id,
        current_user=current_user,
        match_format=str(match_format) if match_format else None,
        start_date=start_date,
        end_date=end_date,
    )


@router.get("/teams/{team_id}/analytics", response_model=TeamAnalyticsResponse)
def get_team_analytics(
    team_id: str,
    match_format: MatchFormat | None = Query(default=None, alias="format"),
    start_date: str | None = Query(default=None, max_length=64),
    end_date: str | None = Query(default=None, max_length=64),
    current_user: UserRecord = Depends(get_current_user),
    service: AnalyticsService = Depends(get_analytics_service),
) -> TeamAnalyticsResponse:
    """Get full team-wide cricket analytics summary."""
    return service.get_team_analytics(
        team_id,
        current_user=current_user,
        match_format=str(match_format) if match_format else None,
        start_date=start_date,
        end_date=end_date,
    )


@router.post(
    "/teams/{team_id}/analytics/compare",
    response_model=PlayerComparisonReport,
    dependencies=[
        Depends(require_roles(UserRole.ADMIN, UserRole.MANAGER, UserRole.COACH)),
        Depends(require_csrf),
    ],
)
def compare_team_players(
    team_id: str,
    payload: PlayerComparisonRequest,
    current_user: UserRecord = Depends(get_current_user),
    service: PlayerComparisonService = Depends(get_player_comparison_service),
) -> PlayerComparisonReport:
    """Compare 2 to 5 players within the same team across consistent format and period rules."""
    return service.compare_players(
        team_id,
        player_ids=payload.player_ids,
        current_user=current_user,
        match_format=payload.match_format,
        start_date=payload.start_date,
        end_date=payload.end_date,
        recent_matches=payload.recent_matches,
    )
