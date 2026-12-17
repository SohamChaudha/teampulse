"""Request-scoped trusted execution context for TeamPulse ADK tools."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from app.core.config import Settings
from app.core.exceptions import AuthorizationError
from app.models.domain import UserRecord
from app.repositories.base import MatchRepository, TrainingRepository
from app.repositories.factory import RepositoryBundle, build_sqlite_bundle
from app.repositories.sqlite_db import SqliteDatabase
from app.services.analysis_engine import AnalysisEngineService
from app.services.analytics_service import AnalyticsService
from app.services.coaching_service import CoachingService
from app.services.improvement_tracking_service import ImprovementTrackingService
from app.services.match_service import MatchService
from app.services.performance_service import PerformanceService
from app.services.player_comparison_service import PlayerComparisonService
from app.services.player_service import PlayerService
from app.services.scheduling_service import SchedulingService
from app.services.strength_weakness_service import StrengthWeaknessService
from app.services.team_analysis_service import TeamAnalysisService
from app.services.team_service import TeamService
from app.services.training_plan_service import TrainingPlanService
from app.services.training_service import TrainingService


@dataclass(slots=True)
class AgentExecutionContext:
    """Trusted server-derived identity, team scope, and domain services for one ADK run."""

    current_user: UserRecord
    team_id: str
    timezone: str
    team_service: TeamService
    player_service: PlayerService
    match_service: MatchService
    performance_service: PerformanceService
    training_service: TrainingService
    analytics_service: AnalyticsService
    scheduling_service: SchedulingService
    analysis_engine: AnalysisEngineService
    strength_weakness: StrengthWeaknessService
    coaching_service: CoachingService
    team_analysis: TeamAnalysisService
    player_comparison: PlayerComparisonService
    training_plan_service: TrainingPlanService
    improvement_tracking: ImprovementTrackingService
    match_repo: MatchRepository
    training_repo: TrainingRepository
    conversation_id: str | None = None
    proposal_recorder: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    proposed_actions: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_bundle(
        cls,
        bundle: RepositoryBundle,
        *,
        current_user: UserRecord,
        team_id: str,
        timezone: str = "UTC",
        conversation_id: str | None = None,
        settings: Settings | None = None,
    ) -> "AgentExecutionContext":
        """Build an isolated execution context wired to the configured RepositoryBundle."""
        user_repo = bundle.user_repo
        team_repo = bundle.team_repo
        player_repo = bundle.player_repo
        match_repo = bundle.match_repo
        perf_repo = bundle.performance_repo
        training_repo = bundle.training_repo
        plan_repo = bundle.training_plan_repo
        scheduling_service = SchedulingService()
        training_service = TrainingService(
            training_repo=training_repo,
            team_repo=team_repo,
            player_repo=player_repo,
            user_repo=user_repo,
            scheduling_service=scheduling_service,
        )
        training_plan_service = TrainingPlanService(
            plan_repo=plan_repo,
            team_repo=team_repo,
            player_repo=player_repo,
            training_service=training_service,
        )
        analysis_engine = AnalysisEngineService(
            perf_repo=perf_repo,
            player_repo=player_repo,
            team_repo=team_repo,
            training_repo=training_repo,
        )
        strength_weakness = StrengthWeaknessService(
            analysis_engine=analysis_engine,
            perf_repo=perf_repo,
            settings=settings,
        )
        coaching_service = CoachingService(
            strength_weakness=strength_weakness,
            team_repo=team_repo,
            training_repo=training_repo,
            settings=settings,
        )
        team_analysis = TeamAnalysisService(
            team_repo=team_repo,
            match_repo=match_repo,
            perf_repo=perf_repo,
            training_repo=training_repo,
            settings=settings,
        )
        player_comparison = PlayerComparisonService(
            analysis_engine=analysis_engine,
            player_repo=player_repo,
            team_repo=team_repo,
        )
        improvement_tracking = ImprovementTrackingService(
            plan_repo=plan_repo,
            team_repo=team_repo,
            player_repo=player_repo,
            perf_repo=perf_repo,
            training_repo=training_repo,
            analysis_engine=analysis_engine,
        )

        return cls(
            current_user=current_user,
            team_id=team_id,
            timezone=timezone,
            team_service=TeamService(team_repo=team_repo, user_repo=user_repo),
            player_service=PlayerService(
                player_repo=player_repo, team_repo=team_repo, user_repo=user_repo
            ),
            match_service=MatchService(
                match_repo=match_repo,
                team_repo=team_repo,
                player_repo=player_repo,
                scheduling_service=scheduling_service,
            ),
            performance_service=PerformanceService(
                perf_repo=perf_repo,
                match_repo=match_repo,
                player_repo=player_repo,
                team_repo=team_repo,
            ),
            training_service=training_service,
            analytics_service=AnalyticsService(
                perf_repo=perf_repo,
                match_repo=match_repo,
                player_repo=player_repo,
                team_repo=team_repo,
                training_repo=training_repo,
            ),
            scheduling_service=scheduling_service,
            analysis_engine=analysis_engine,
            strength_weakness=strength_weakness,
            coaching_service=coaching_service,
            team_analysis=team_analysis,
            player_comparison=player_comparison,
            training_plan_service=training_plan_service,
            improvement_tracking=improvement_tracking,
            match_repo=match_repo,
            training_repo=training_repo,
            conversation_id=conversation_id,
        )

    @classmethod
    def from_db(
        cls,
        db: SqliteDatabase,
        *,
        current_user: UserRecord,
        team_id: str,
        timezone: str = "UTC",
        conversation_id: str | None = None,
        settings: Settings | None = None,
    ) -> "AgentExecutionContext":
        """Build an isolated execution context wired to SQLite repositories."""
        return cls.from_bundle(
            build_sqlite_bundle(db),
            current_user=current_user,
            team_id=team_id,
            timezone=timezone,
            conversation_id=conversation_id,
            settings=settings,
        )


_CURRENT_AGENT_CTX: ContextVar[AgentExecutionContext | None] = ContextVar(
    "teampulse_agent_execution_context", default=None
)


@contextmanager
def bind_execution_context(ctx: AgentExecutionContext) -> Iterator[AgentExecutionContext]:
    """Bind a request-scoped AgentExecutionContext cleanly for concurrent async safety."""
    token = _CURRENT_AGENT_CTX.set(ctx)
    try:
        yield ctx
    finally:
        _CURRENT_AGENT_CTX.reset(token)


def get_execution_context() -> AgentExecutionContext:
    """Return the active request-scoped AgentExecutionContext or raise AuthorizationError."""
    ctx = _CURRENT_AGENT_CTX.get()
    if ctx is None:
        raise AuthorizationError("AI tool execution context is not bound to an authenticated request.")
    return ctx
