"""Request-scoped trusted execution context for TeamPulse ADK tools."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from app.core.exceptions import AuthorizationError
from app.models.domain import UserRecord
from app.repositories.match_repository import SqliteMatchRepository
from app.repositories.performance_repository import SqlitePerformanceRepository
from app.repositories.player_repository import SqlitePlayerRepository
from app.repositories.sqlite_db import SqliteDatabase
from app.repositories.team_repository import SqliteTeamRepository
from app.repositories.training_repository import SqliteTrainingRepository
from app.repositories.user_repository import SqliteUserRepository
from app.services.analytics_service import AnalyticsService
from app.services.match_service import MatchService
from app.services.performance_service import PerformanceService
from app.services.player_service import PlayerService
from app.services.scheduling_service import SchedulingService
from app.services.team_service import TeamService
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
    match_repo: SqliteMatchRepository
    training_repo: SqliteTrainingRepository
    conversation_id: str | None = None
    proposal_recorder: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    proposed_actions: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_db(
        cls,
        db: SqliteDatabase,
        *,
        current_user: UserRecord,
        team_id: str,
        timezone: str = "UTC",
        conversation_id: str | None = None,
    ) -> "AgentExecutionContext":
        """Build an isolated execution context wired to existing SQLite repositories."""
        user_repo = SqliteUserRepository(db)
        team_repo = SqliteTeamRepository(db)
        player_repo = SqlitePlayerRepository(db)
        match_repo = SqliteMatchRepository(db)
        perf_repo = SqlitePerformanceRepository(db)
        training_repo = SqliteTrainingRepository(db)
        scheduling_service = SchedulingService()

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
            training_service=TrainingService(
                training_repo=training_repo,
                team_repo=team_repo,
                player_repo=player_repo,
                user_repo=user_repo,
                scheduling_service=scheduling_service,
            ),
            analytics_service=AnalyticsService(
                perf_repo=perf_repo,
                match_repo=match_repo,
                player_repo=player_repo,
                team_repo=team_repo,
                training_repo=training_repo,
            ),
            scheduling_service=scheduling_service,
            match_repo=match_repo,
            training_repo=training_repo,
            conversation_id=conversation_id,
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
